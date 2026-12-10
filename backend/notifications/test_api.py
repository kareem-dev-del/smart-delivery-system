from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Notification, PushDevice


User = get_user_model()


class NotificationAPIViewTests(APITestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="customer",
            password="test-password",
        )
        self.other_customer = User.objects.create_user(
            username="other-customer",
            password="test-password",
        )

        self.own_notification = Notification.objects.create(
            user=self.customer,
            notification_type=Notification.Type.ORDER_READY_FOR_PICKUP,
            title="Order ready",
            message="Your order is ready.",
        )
        self.other_notification = Notification.objects.create(
            user=self.other_customer,
            notification_type=Notification.Type.ORDER_PICKUP_EXPIRED,
            title="Order expired",
            message="Your pickup window expired.",
        )

    def test_unauthenticated_user_cannot_list_notifications(self):
        response = self.client.get(reverse("notification-list"))

        self.assertEqual(
            response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_user_sees_all_own_notifications_without_unread_filter(self):
        read_notification = Notification.objects.create(
            user=self.customer,
            notification_type=Notification.Type.ORDER_PICKUP_EXPIRED,
            title="Order expired",
            message="Your pickup window expired.",
            is_read=True,
            read_at=timezone.now(),
        )

        self.client.force_authenticate(user=self.customer)

        response = self.client.get(reverse("notification-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 2)
        self.assertSetEqual(
            {
                notification["id"]
                for notification in response.data["results"]
            },
            {
                self.own_notification.id,
                read_notification.id,
            },
        )

    def test_notification_list_includes_delivery_tracking_fields(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.get(reverse("notification-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        notification = response.data["results"][0]

        self.assertIn("delivery_status", notification)
        self.assertIn("delivery_attempts", notification)
        self.assertIn("delivered_at", notification)
        self.assertIn("delivery_error", notification)
        self.assertEqual(
            notification["delivery_status"],
            Notification.DeliveryStatus.PENDING,
        )
        self.assertEqual(notification["delivery_attempts"], 0)
        self.assertIsNone(notification["delivered_at"])
        self.assertEqual(notification["delivery_error"], "")

    def test_user_sees_only_own_unread_notifications(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.get(
            reverse("notification-list"),
            {"unread": "true"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(
            response.data["results"][0]["id"],
            self.own_notification.id,
        )

    def test_user_can_mark_own_notification_as_read(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.post(
            reverse(
                "notification-mark-read",
                kwargs={"pk": self.own_notification.id},
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["is_read"])

        self.own_notification.refresh_from_db()
        self.assertIsNotNone(self.own_notification.read_at)

    def test_user_cannot_mark_another_users_notification_as_read(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.post(
            reverse(
                "notification-mark-read",
                kwargs={"pk": self.other_notification.id},
            )
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_user_can_mark_all_notifications_as_read(self):
        Notification.objects.create(
            user=self.customer,
            notification_type=Notification.Type.ORDER_PICKUP_EXPIRED,
            title="Another notification",
            message="Another message.",
        )

        self.client.force_authenticate(user=self.customer)

        response = self.client.post(
            reverse("notification-mark-all-read")
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["updated_count"], 2)

    def test_authenticated_user_can_register_android_push_device(self):
        self.client.force_authenticate(user=self.customer)

        response = self.client.post(
            reverse("push-device"),
            {"token": "test-fcm-device-token", "platform": "android"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["platform"], "android")
        self.assertEqual(response.data["language_code"], "ar")
        self.assertTrue(
            PushDevice.objects.filter(
                user=self.customer,
                token="test-fcm-device-token",
                platform=PushDevice.Platform.ANDROID,
            ).exists()
        )

    def test_existing_push_token_can_be_registered_for_current_user(self):
        token = "existing-fcm-device-token"
        PushDevice.objects.create(
            user=self.other_customer,
            token=token,
            platform=PushDevice.Platform.ANDROID,
        )
        self.client.force_authenticate(user=self.customer)

        response = self.client.post(
            reverse("push-device"),
            {"token": token, "platform": "android", "language_code": "en"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(PushDevice.objects.get(token=token).user_id, self.customer.id)
        self.assertEqual(PushDevice.objects.get(token=token).language_code, "en")

    def test_invalid_push_device_platform_returns_400_and_logs_safe_reason(self):
        self.client.force_authenticate(user=self.customer)
        device_token = "do-not-log-this-device-token"

        with self.assertLogs("notifications.views", level="WARNING") as captured:
            response = self.client.post(
                reverse("push-device"),
                {"token": device_token, "platform": "unknown"},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn(device_token, " ".join(captured.output))
        self.assertIn("Push-device registration rejected", captured.output[0])
