from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from lockers.models import LockerStation
from orders.models import Order
from .models import Notification
from .models import NotificationOutbox
from .services import create_notification
from .tasks import deliver_notification_email_task


User = get_user_model()


class NotificationDeliveryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="customer",
            email="customer@example.com",
            password="test-password",
        )
        now = timezone.now()
        self.locker = LockerStation.objects.create(
            name="Nasr City Locker",
            code="TEST-EMAIL-LOCKER",
            address="Abbas El Akkad Street, Nasr City, Cairo, Egypt",
            latitude="30.061200",
            longitude="31.342100",
        )
        self.order = Order.objects.create(
            customer=self.user,
            status=Order.Status.READY_FOR_PICKUP,
            locker_station=self.locker,
            ready_for_pickup_at=now,
            delivery_deadline=now,
        )

    @patch("notifications.services.dispatch_notification_outbox_task")
    def test_create_notification_persists_outbox_and_dispatches_after_commit(
        self,
        mocked_dispatch_task,
    ):
        with self.captureOnCommitCallbacks(execute=True):
            notification = create_notification(
                user=self.user,
                notification_type=Notification.Type.ORDER_READY_FOR_PICKUP,
                title="Order ready",
                message="Your order is ready for pickup.",
                order=self.order,
            )

        self.assertEqual(notification.user, self.user)
        self.assertSetEqual(
            set(
                NotificationOutbox.objects.filter(
                    notification=notification,
                ).values_list("channel", flat=True)
            ),
            {
                NotificationOutbox.Channel.EMAIL,
                NotificationOutbox.Channel.PUSH,
            },
        )
        mocked_dispatch_task.delay.assert_called_once_with()
    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="Smart Delivery <no-reply@example.com>",
    )
    def test_email_delivery_task_sends_notification_email(self):
        notification = Notification.objects.create(
            user=self.user,
            notification_type=Notification.Type.ORDER_READY_FOR_PICKUP,
            title="Order ready",
            message="Your order is ready for pickup.",
            order=self.order,
        )

        result = deliver_notification_email_task(notification.id)

        self.assertTrue(result)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "طلبك جاهز للاستلام")
        self.assertEqual(mail.outbox[0].to, ["customer@example.com"])
        self.assertIn(
            "طلبك جاهز للاستلام من خزانة الاستلام.",
            mail.outbox[0].body,
        )
        maps_url = (
            "https://www.google.com/maps/dir/?api=1&destination="
            "30.061200%2C31.342100"
        )
        self.assertIn(maps_url, mail.outbox[0].body)
        html_alternative = mail.outbox[0].alternatives[0][0]
        self.assertIn(maps_url.replace("&", "&amp;"), html_alternative)

        notification.refresh_from_db()
        self.assertEqual(
            notification.delivery_status,
            Notification.DeliveryStatus.SENT,
        )
        self.assertEqual(notification.delivery_attempts, 1)
        self.assertIsNotNone(notification.delivered_at)
        self.assertEqual(notification.delivery_error, "")

    def test_email_delivery_task_skips_users_without_email(self):
        self.user.email = ""
        self.user.save(update_fields=("email",))

        notification = Notification.objects.create(
            user=self.user,
            notification_type=Notification.Type.ORDER_READY_FOR_PICKUP,
            title="Order ready",
            message="Your order is ready for pickup.",
            order=self.order,
        )

        result = deliver_notification_email_task(notification.id)

        self.assertFalse(result)

        notification.refresh_from_db()
        self.assertEqual(
            notification.delivery_status,
            Notification.DeliveryStatus.SKIPPED,
        )
        self.assertEqual(notification.delivery_attempts, 1)
        self.assertEqual(
            notification.delivery_error,
            "User has no email address.",
        )

    def test_email_delivery_task_ignores_missing_notification(self):
        result = deliver_notification_email_task(999999)

        self.assertFalse(result)


    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    @patch("notifications.tasks.send_mail")
    def test_email_delivery_task_marks_notification_as_failed(
        self,
        mocked_send_mail,
    ):
        mocked_send_mail.side_effect = RuntimeError("SMTP is down")

        notification = Notification.objects.create(
            user=self.user,
            notification_type=Notification.Type.ORDER_READY_FOR_PICKUP,
            title="Order ready",
            message="Your order is ready for pickup.",
            order=self.order,
        )

        result = deliver_notification_email_task(notification.id)

        self.assertFalse(result)
        notification.refresh_from_db()
        self.assertEqual(
            notification.delivery_status,
            Notification.DeliveryStatus.FAILED,
        )
        self.assertEqual(notification.delivery_attempts, 1)
        self.assertIn("SMTP is down", notification.delivery_error)
