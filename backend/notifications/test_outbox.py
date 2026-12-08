from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from orders.models import Order

from .models import Notification, NotificationOutbox
from .services import create_notification
from .tasks import (
    OUTBOX_MAX_ATTEMPTS,
    dispatch_notification_outbox_task,
    process_notification_outbox_event_task,
)


User = get_user_model()


class NotificationOutboxTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="outbox-customer",
            email="outbox-customer@example.com",
            password="test-password",
        )
        self.order = Order.objects.create(
            customer=self.user,
            status=Order.Status.READY_FOR_PICKUP,
            ready_for_pickup_at=timezone.now(),
            delivery_deadline=timezone.now() + timedelta(days=1),
        )
        self.notification = Notification.objects.create(
            user=self.user,
            order=self.order,
            notification_type=Notification.Type.ORDER_READY_FOR_PICKUP,
            title="Order ready",
            message="Your order is ready for pickup.",
        )

    def make_event(self, channel, *, status=NotificationOutbox.Status.QUEUED):
        return NotificationOutbox.objects.create(
            notification=self.notification,
            channel=channel,
            status=status,
            queued_at=timezone.now() if status == NotificationOutbox.Status.QUEUED else None,
        )

    @patch("notifications.services.dispatch_notification_outbox_task")
    def test_notification_and_channel_events_are_persisted_together(self, dispatcher):
        with self.captureOnCommitCallbacks(execute=True):
            notification = create_notification(
                user=self.user,
                order=self.order,
                notification_type=Notification.Type.ORDER_READY_FOR_PICKUP,
                title="Ready for pickup",
                message="Your package is in the locker.",
            )

        self.assertEqual(
            set(
                notification.outbox_events.values_list("channel", flat=True)
            ),
            {
                NotificationOutbox.Channel.EMAIL,
                NotificationOutbox.Channel.PUSH,
            },
        )
        dispatcher.delay.assert_called_once_with()

    @patch("notifications.tasks.deliver_notification_email_task.run")
    def test_successful_email_marks_outbox_event_sent(self, deliver_email):
        deliver_email.return_value = True
        event = self.make_event(NotificationOutbox.Channel.EMAIL)

        result = process_notification_outbox_event_task(event.id)

        self.assertTrue(result)
        event.refresh_from_db()
        self.assertEqual(event.status, NotificationOutbox.Status.SENT)
        self.assertEqual(event.attempts, 1)
        self.assertIsNotNone(event.processed_at)

    @patch("notifications.tasks.deliver_notification_push_task.run")
    def test_transient_push_failure_is_scheduled_for_retry(self, deliver_push):
        deliver_push.return_value = False
        event = self.make_event(NotificationOutbox.Channel.PUSH)

        result = process_notification_outbox_event_task(event.id)

        self.assertFalse(result)
        event.refresh_from_db()
        self.assertEqual(event.status, NotificationOutbox.Status.PENDING)
        self.assertEqual(event.attempts, 1)
        self.assertGreater(event.available_at, timezone.now())
        self.assertIn("FCM did not accept", event.last_error)

    @patch("notifications.tasks.deliver_notification_push_task.run")
    def test_fcm_accepted_push_marks_outbox_event_sent(self, deliver_push):
        deliver_push.return_value = True
        event = self.make_event(NotificationOutbox.Channel.PUSH)

        result = process_notification_outbox_event_task(event.id)

        self.assertTrue(result)
        event.refresh_from_db()
        self.assertEqual(event.status, NotificationOutbox.Status.SENT)
        self.assertIsNotNone(event.processed_at)

    @patch("notifications.tasks.deliver_notification_email_task.run")
    def test_skipped_email_is_terminal_and_not_retried(self, deliver_email):
        deliver_email.return_value = False
        self.notification.delivery_status = Notification.DeliveryStatus.SKIPPED
        self.notification.delivery_error = "User has no email address."
        self.notification.save(update_fields=("delivery_status", "delivery_error"))
        event = self.make_event(NotificationOutbox.Channel.EMAIL)

        result = process_notification_outbox_event_task(event.id)

        self.assertFalse(result)
        event.refresh_from_db()
        self.assertEqual(event.status, NotificationOutbox.Status.SKIPPED)
        self.assertEqual(event.last_error, "User has no email address.")

    @patch("notifications.tasks.process_notification_outbox_event_task.delay")
    def test_dispatcher_queues_due_outbox_events(self, queue_event):
        event = self.make_event(
            NotificationOutbox.Channel.PUSH,
            status=NotificationOutbox.Status.PENDING,
        )

        dispatched = dispatch_notification_outbox_task()

        self.assertEqual(dispatched, 1)
        queue_event.assert_called_once_with(event.id)
        event.refresh_from_db()
        self.assertEqual(event.status, NotificationOutbox.Status.QUEUED)

    @patch("notifications.tasks.process_notification_outbox_event_task.delay")
    def test_dispatcher_recovers_stale_queued_event(self, queue_event):
        event = self.make_event(NotificationOutbox.Channel.PUSH)
        event.queued_at = timezone.now() - timedelta(minutes=10)
        event.save(update_fields=("queued_at", "updated_at"))

        dispatched = dispatch_notification_outbox_task()

        self.assertEqual(dispatched, 1)
        queue_event.assert_called_once_with(event.id)
        event.refresh_from_db()
        self.assertEqual(event.status, NotificationOutbox.Status.QUEUED)

    @patch("notifications.tasks.deliver_notification_push_task.run")
    def test_push_failure_becomes_failed_after_max_attempts(self, deliver_push):
        deliver_push.return_value = False
        event = self.make_event(NotificationOutbox.Channel.PUSH)

        for attempt in range(OUTBOX_MAX_ATTEMPTS):
            result = process_notification_outbox_event_task(event.id)
            event.refresh_from_db()
            if attempt < OUTBOX_MAX_ATTEMPTS - 1:
                self.assertFalse(result)
                self.assertEqual(event.status, NotificationOutbox.Status.PENDING)
                event.status = NotificationOutbox.Status.QUEUED
                event.queued_at = timezone.now()
                event.save(update_fields=("status", "queued_at", "updated_at"))

        self.assertFalse(result)
        self.assertEqual(event.status, NotificationOutbox.Status.FAILED)
        self.assertEqual(event.attempts, OUTBOX_MAX_ATTEMPTS)
