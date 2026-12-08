from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.conf import settings

from .models import Notification, NotificationOutbox
from .tasks import dispatch_notification_outbox_task
from .tasks import deliver_notification_sms_task


def create_notification(
    *,
    user,
    notification_type,
    title,
    message,
    order=None,
    data=None,
):
    if not user or not user.pk:
        raise ValidationError(
            {"user": "A valid notification recipient is required."}
        )

    if order:
        allowed_recipient_ids = {
            order.customer_id,
            order.assigned_courier_id,
        }

        if user.id not in allowed_recipient_ids:
            raise ValidationError(
                {
                    "user": (
                        "Notification recipient is not related to this order."
                    )
                }
            )

    notification = Notification.objects.create(
        user=user,
        order=order,
        notification_type=notification_type,
        title=title,
        message=message,
        data=dict(data or {}),
    )

    should_email_customer_pickup_ready = bool(
        order
        and user.id == order.customer_id
        and notification_type == Notification.Type.ORDER_READY_FOR_PICKUP
    )
    if should_email_customer_pickup_ready:
        NotificationOutbox.objects.create(
            notification=notification,
            channel=NotificationOutbox.Channel.EMAIL,
        )
    else:
        notification.delivery_status = Notification.DeliveryStatus.SKIPPED
        notification.delivery_error = (
            "Email is only sent to the customer when the order is ready for pickup."
        )
        notification.save(
            update_fields=("delivery_status", "delivery_error")
        )
    NotificationOutbox.objects.create(
        notification=notification,
        channel=NotificationOutbox.Channel.PUSH,
    )
    transaction.on_commit(
        lambda: dispatch_notification_outbox_task.delay(),
        robust=True,
    )

    if notification_type == Notification.Type.ORDER_READY_FOR_PICKUP:
        if settings.SMS_ENABLED:
            notification.sms_delivery_status = Notification.SmsDeliveryStatus.PENDING
            notification.save(update_fields=("sms_delivery_status",))
            transaction.on_commit(
                lambda: deliver_notification_sms_task.delay(notification.id)
            )
        else:
            notification.sms_delivery_error = "SMS delivery is disabled."
            notification.save(update_fields=("sms_delivery_error",))

    return notification


@transaction.atomic
def mark_notification_as_read(*, notification_id, user):
    notification = (
        Notification.objects.select_for_update()
        .get(
            pk=notification_id,
            user=user,
        )
    )

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(
            update_fields=(
                "is_read",
                "read_at",
            )
        )

    return notification


@transaction.atomic
def mark_all_notifications_as_read(*, user):
    return Notification.objects.filter(
        user=user,
        is_read=False,
    ).update(
        is_read=True,
        read_at=timezone.now(),
    )
