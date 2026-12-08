from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    class Type(models.TextChoices):
        ORDER_READY_FOR_PICKUP = (
            "order_ready_for_pickup",
            "Order Ready For Pickup",
        )
        ORDER_PICKUP_EXPIRED = (
            "order_pickup_expired",
            "Order Pickup Expired",
        )
        COURIER_ASSIGNED = (
            "courier_assigned",
            "Courier Assigned",
        )
        COURIER_ASSIGNMENT_CHANGED = (
            "courier_assignment_changed",
            "Courier Assignment Changed",
        )
        ORDER_COURIER_PICKED_UP = (
            "order_courier_picked_up",
            "Order Courier Picked Up",
        )
        COURIER_RETURN_REQUIRED = (
            "courier_return_required",
            "Courier Return Required",
        )

    class DeliveryStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    class SmsDeliveryStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Accepted by provider"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.CASCADE,
        related_name="notifications",
        null=True,
        blank=True,
    )
    notification_type = models.CharField(
        max_length=40,
        choices=Type.choices,
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    data = models.JSONField(default=dict, blank=True)
    is_read = models.BooleanField(default=False)
    delivery_status = models.CharField(
        max_length=20,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
    )
    delivery_attempts = models.PositiveSmallIntegerField(default=0)
    delivered_at = models.DateTimeField(null=True, blank=True)
    delivery_error = models.TextField(blank=True)
    sms_delivery_status = models.CharField(
        max_length=20,
        choices=SmsDeliveryStatus.choices,
        default=SmsDeliveryStatus.SKIPPED,
    )
    sms_delivery_attempts = models.PositiveSmallIntegerField(default=0)
    sms_sent_at = models.DateTimeField(null=True, blank=True)
    sms_delivery_error = models.TextField(blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_read", "created_at"]),
            models.Index(fields=["order", "created_at"]),
            models.Index(fields=["delivery_status", "created_at"]),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.notification_type}"


class PushDevice(models.Model):
    class Platform(models.TextChoices):
        ANDROID = "android", "Android"
        IOS = "ios", "iOS"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_devices",
    )
    token = models.CharField(max_length=512, unique=True)
    platform = models.CharField(max_length=10, choices=Platform.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["user", "platform"],
                name="notif_push_userplat_idx",
            )
        ]


class NotificationOutbox(models.Model):
    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        PUSH = "push", "Push"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped"

    notification = models.ForeignKey(
        Notification,
        on_delete=models.CASCADE,
        related_name="outbox_events",
    )
    channel = models.CharField(max_length=10, choices=Channel.choices)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now)
    queued_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=("notification", "channel"),
                name="notif_outbox_channel_uniq",
            )
        ]
        indexes = [
            models.Index(
                fields=("status", "available_at"),
                name="notif_outbox_ready_idx",
            )
        ]

    def __str__(self):
        return f"Notification {self.notification_id} ({self.channel}): {self.status}"
