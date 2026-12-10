import json
import logging
import os
import base64
import re
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen

from celery import shared_task
from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from .models import Notification, NotificationOutbox, PushDevice

logger = logging.getLogger(__name__)

OUTBOX_BATCH_SIZE = 100
OUTBOX_MAX_ATTEMPTS = 5
OUTBOX_STALE_AFTER = timedelta(minutes=5)


def _outbox_retry_delay(attempts):
    return timedelta(seconds=min(15 * (2 ** max(attempts - 1, 0)), 900))

PUBLIC_TRACKING_SALT = "smartdrop.public-order-tracking.v1"


def build_public_tracking_url(order):
    if not settings.SMARTDROP_PUBLIC_BASE_URL:
        raise RuntimeError("Public tracking base URL is not configured.")
    token = signing.dumps(
        {"order_id": str(order.public_id)},
        salt=PUBLIC_TRACKING_SALT,
        compress=True,
    )
    return (
        f"{settings.SMARTDROP_PUBLIC_BASE_URL}/track/"
        f"{quote(token, safe='')}/"
    )


def _normalize_sms_number(phone):
    digits = re.sub(r"\D", "", phone or "")
    if not digits:
        return ""
    if (phone or "").strip().startswith("+"):
        normalized = f"+{digits}"
    elif digits.startswith("00"):
        normalized = f"+{digits[2:]}"
    elif digits.startswith(settings.SMS_DEFAULT_COUNTRY_CODE):
        normalized = f"+{digits}"
    elif digits.startswith("0"):
        normalized = f"+{settings.SMS_DEFAULT_COUNTRY_CODE}{digits[1:]}"
    else:
        normalized = f"+{settings.SMS_DEFAULT_COUNTRY_CODE}{digits}"
    return normalized if 8 <= len(digits) <= 15 else ""


def build_order_ready_sms(notification):
    order = notification.order
    tracking_url = build_public_tracking_url(order)
    deadline = timezone.localtime(order.delivery_deadline).strftime("%d/%m %H:%M")
    order_reference = f"SD{order.public_id.hex[:10].upper()}"
    return (
        f"عميل SmartDrop، طلبك {order_reference} جاهز للاستلام من "
        f"{order.locker_station.name}، {order.locker_station.address}. "
        f"الاستلام قبل {deadline}. تتبع الطلب: {tracking_url} "
        "اعرض QR الاستلام من التطبيق ولا تشاركه."
    )


def send_sms_via_twilio(*, phone, message):
    account_sid = settings.TWILIO_ACCOUNT_SID
    auth_token = settings.TWILIO_AUTH_TOKEN
    service_sid = settings.TWILIO_MESSAGING_SERVICE_SID
    from_number = settings.TWILIO_FROM_NUMBER
    if not account_sid or not auth_token or not (service_sid or from_number):
        raise RuntimeError("SMS provider credentials are not configured.")

    payload = {"To": phone, "Body": message}
    if service_sid:
        payload["MessagingServiceSid"] = service_sid
    else:
        payload["From"] = from_number
    authorization = base64.b64encode(
        f"{account_sid}:{auth_token}".encode("utf-8")
    ).decode("ascii")
    request = Request(
        f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json",
        data=urlencode(payload).encode("utf-8"),
        headers={
            "Authorization": f"Basic {authorization}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            response_body = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"SMS provider rejected the message ({error.code}): {detail}") from error
    except URLError as error:
        raise RuntimeError("Could not reach the SMS provider.") from error
    if not response_body.get("sid"):
        raise RuntimeError("SMS provider returned no message reference.")
    return response_body["sid"]


def _firebase_messaging():
    service_account_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if not service_account_json:
        return None

    import firebase_admin
    from firebase_admin import credentials, messaging

    try:
        app = firebase_admin.get_app("smartdrop-push")
    except ValueError:
        credential = credentials.Certificate(json.loads(service_account_json))
        app = firebase_admin.initialize_app(credential, name="smartdrop-push")
    return messaging, app


def build_notification_email_message(notification):
    _, notification_message = localized_notification_content(notification)
    lines = [
        notification_message,
        "",
        f"حالة الشحنة: {_email_status_text(notification)}",
    ]

    if notification.order_id:
        order = notification.order
        lines.extend(("", f"رقم الشحنة: SD{order.public_id.hex[:10].upper()}"))
        if order.locker_station_id:
            lines.append(f"محطة الاستلام: {order.locker_station.name}")
            lines.append(f"العنوان: {order.locker_station.address}")
            directions_url = _email_locker_directions_url(order)
            if directions_url:
                lines.append(f"الاتجاهات إلى الخزانة على الخريطة: {directions_url}")
        if order.delivery_deadline:
            deadline = timezone.localtime(order.delivery_deadline).strftime(
                "%d/%m/%Y %H:%M"
            )
            lines.append(f"آخر موعد للاستلام: {deadline}")

        tracking_url = _email_tracking_url(order)
        if tracking_url:
            lines.append(f"تتبع الشحنة: {tracking_url}")
        else:
            lines.append("لفتح تفاصيل التتبع، ادخل إلى تطبيق SmartDrop ثم طلباتي.")

        if getattr(getattr(notification.user, "profile", None), "role", "") == "customer":
            lines.append("رمز QR للاستلام موجود داخل التطبيق. لا تشاركه مع أي شخص.")

    return "\n".join(lines)


def _email_status_text(notification):
    title, _ = localized_notification_content(notification)
    return title


def localized_notification_content(notification, language_code="ar"):
    """Return localized title and body for current and queued notifications."""
    is_courier = (
        getattr(getattr(notification.user, "profile", None), "role", "")
        == "courier"
    )
    content_by_type = {
        Notification.Type.ORDER_READY_FOR_PICKUP: (
            "طلبك جاهز للاستلام",
            "طلبك جاهز للاستلام من خزانة الاستلام. افتح التطبيق لعرض موقعها ورمز QR.",
        ),
        Notification.Type.ORDER_COURIER_PICKED_UP: (
            "المندوب استلم طلبك",
            "استلم المندوب طلبك، وهو في طريقه إلى خزانة الاستلام.",
        ),
        Notification.Type.ORDER_PICKUP_EXPIRED: (
            "انتهت مهلة استلام الطلب",
            "انتهت مهلة استلام طلبك من الخزانة. افتح التطبيق لمعرفة الخطوة التالية.",
        ),
        Notification.Type.COURIER_ASSIGNED: (
            "تم تعيين طلب جديد لك" if is_courier else "تم تعيين مندوب لطلبك",
            (
                "تم إسناد طلب توصيل جديد إليك. افتح التطبيق لمراجعة التفاصيل."
                if is_courier
                else "يجري تجهيز طلبك للتوصيل إلى خزانة الاستلام."
            ),
        ),
        Notification.Type.COURIER_ASSIGNMENT_CHANGED: (
            "تم نقل الطلب إلى مندوب آخر",
            "لم يعد هذا الطلب ضمن مهام التوصيل المسندة إليك.",
        ),
        Notification.Type.COURIER_RETURN_REQUIRED: (
            "مطلوب إرجاع الطلب",
            (
                "يرجى مراجعة تفاصيل الطلب وإعادته إلى الخزانة."
                if is_courier
                else "يحتاج طلبك إلى الإرجاع للخزانة. افتح التطبيق لمعرفة التفاصيل."
            ),
        ),
    }
    if language_code == "en":
        content_by_type = {
            Notification.Type.ORDER_READY_FOR_PICKUP: (
                "Your order is ready for pickup",
                "Your order is ready at the pickup locker. Open the app to view its location and QR code.",
            ),
            Notification.Type.ORDER_COURIER_PICKED_UP: (
                "The courier picked up your order",
                "The courier picked up your order and is taking it to the pickup locker.",
            ),
            Notification.Type.ORDER_PICKUP_EXPIRED: (
                "The pickup window has expired",
                "The pickup window for your order has expired. Open the app for next steps.",
            ),
            Notification.Type.COURIER_ASSIGNED: (
                "New order assigned to you" if is_courier else "A courier has been assigned",
                (
                    "A new delivery has been assigned to you. Open the app to review the details."
                    if is_courier
                    else "Your order is being prepared for delivery to the pickup locker."
                ),
            ),
            Notification.Type.COURIER_ASSIGNMENT_CHANGED: (
                "Order reassigned",
                "This order is no longer assigned to you.",
            ),
            Notification.Type.COURIER_RETURN_REQUIRED: (
                "Return required",
                (
                    "Review the order details and return it to the locker."
                    if is_courier
                    else "Your order must be returned to the locker. Open the app for details."
                ),
            ),
        }
    content = content_by_type.get(notification.notification_type)
    if content:
        return content

    if language_code == "en":
        return (
            notification.title or "SmartDrop update",
            notification.message or "You have a new update. Open the app to view details.",
        )

    has_arabic_title = any("\u0600" <= char <= "\u06ff" for char in notification.title)
    has_arabic_message = any(
        "\u0600" <= char <= "\u06ff" for char in notification.message
    )
    return (
        notification.title if has_arabic_title else "تحديث من SmartDrop",
        notification.message
        if has_arabic_message
        else "لديك تحديث جديد. افتح التطبيق لمعرفة التفاصيل.",
    )


def _email_tracking_url(order):
    base_url = settings.SMARTDROP_PUBLIC_BASE_URL
    if not base_url.startswith("https://"):
        return ""
    try:
        return build_public_tracking_url(order)
    except (TypeError, ValueError, RuntimeError):
        logger.exception("Could not create a tracking link for order %s", order.pk)
        return ""


def _email_locker_directions_url(order):
    station = getattr(order, "locker_station", None)
    if station is None:
        return ""

    destination = ""
    if station.latitude is not None and station.longitude is not None:
        destination = f"{station.latitude},{station.longitude}"
    elif station.address:
        destination = station.address
    if not destination:
        return ""

    query = urlencode({"api": "1", "destination": destination})
    return f"https://www.google.com/maps/dir/?{query}"


def build_notification_email_html(notification):
    _, notification_message = localized_notification_content(notification)
    order = notification.order
    deadline = (
        timezone.localtime(order.delivery_deadline).strftime("%d/%m/%Y %H:%M")
        if order and order.delivery_deadline
        else ""
    )
    return render_to_string(
        "notifications/email/shipping_update.html",
        {
            "status_text": _email_status_text(notification),
            "message": notification_message,
            "order_reference": (
                f"SD{order.public_id.hex[:10].upper()}" if order else ""
            ),
            "locker_name": (
                order.locker_station.name
                if order and order.locker_station_id
                else ""
            ),
            "locker_address": (
                order.locker_station.address
                if order and order.locker_station_id
                else ""
            ),
            "locker_directions_url": (
                _email_locker_directions_url(order) if order else ""
            ),
            "drawer_number": (
                order.assigned_drawer.number
                if order and order.assigned_drawer_id
                else None
            ),
            "deadline": deadline,
            "tracking_url": _email_tracking_url(order) if order else "",
            "show_pickup_qr_note": bool(
                order
                and getattr(
                    getattr(notification.user, "profile", None), "role", ""
                ) == "customer"
                and notification.notification_type
                == Notification.Type.ORDER_READY_FOR_PICKUP
            ),
        },
    )


@shared_task(bind=True)
def deliver_notification_email_task(self, notification_id):
    with transaction.atomic():
        try:
            notification = (
                Notification.objects.select_for_update(of=("self",))
                .get(id=notification_id)
            )
        except Notification.DoesNotExist:
            return False

        notification = (
            Notification.objects.select_related(
                "user__profile",
                "order__locker_station",
                "order__assigned_drawer",
            )
            .get(id=notification.id)
        )

        is_customer_pickup_ready_email = bool(
            notification.order_id
            and notification.user_id == notification.order.customer_id
            and notification.notification_type
            == Notification.Type.ORDER_READY_FOR_PICKUP
        )
        if not is_customer_pickup_ready_email:
            notification.delivery_status = Notification.DeliveryStatus.SKIPPED
            notification.delivery_error = (
                "Email is only sent to the customer when the order is ready for pickup."
            )
            notification.save(update_fields=("delivery_status", "delivery_error"))
            return False

        if notification.delivery_status == Notification.DeliveryStatus.SENT:
            return True

        notification.delivery_attempts += 1

        recipient_email = notification.user.email

        if not recipient_email:
            notification.delivery_status = (
                Notification.DeliveryStatus.SKIPPED
            )
            notification.delivery_error = "User has no email address."
            notification.save(
                update_fields=(
                    "delivery_status",
                    "delivery_attempts",
                    "delivery_error",
                )
            )
            return False

        if settings.EMAIL_BACKEND == "django.core.mail.backends.console.EmailBackend":
            notification.delivery_status = Notification.DeliveryStatus.SKIPPED
            notification.delivery_error = "Email is console-only; configure an SMTP backend."
            notification.save(update_fields=(
                "delivery_status", "delivery_attempts", "delivery_error"
            ))
            return False

        try:
            send_mail(
                subject=localized_notification_content(notification)[0],
                message=build_notification_email_message(notification),
                html_message=build_notification_email_html(notification),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[recipient_email],
                fail_silently=False,
            )
        except Exception as error:
            notification.delivery_status = (
                Notification.DeliveryStatus.FAILED
            )
            notification.delivery_error = str(error)
            notification.save(
                update_fields=(
                    "delivery_status",
                    "delivery_attempts",
                    "delivery_error",
                )
            )
            return False

        notification.delivery_status = Notification.DeliveryStatus.SENT
        notification.delivered_at = timezone.now()
        notification.delivery_error = ""
        notification.save(
            update_fields=(
                "delivery_status",
                "delivery_attempts",
                "delivered_at",
                "delivery_error",
            )
        )

    return True


@shared_task(bind=True)
def deliver_notification_push_task(self, notification_id):
    try:
        notification = Notification.objects.select_related("user", "order").get(
            id=notification_id
        )
    except Notification.DoesNotExist:
        return {"delivered": False, "error": "Notification does not exist."}

    firebase = _firebase_messaging()
    if firebase is None:
        logger.info("Skipping FCM delivery; Firebase service account is not configured.")
        return {
            "delivered": False,
            "error": "FIREBASE_SERVICE_ACCOUNT_JSON is not configured on the worker.",
        }

    messaging, app = firebase
    tokens = list(
        PushDevice.objects.filter(user=notification.user).values_list(
            "id", "token", "language_code"
        )
    )
    if not tokens:
        logger.info(
            "Skipping FCM delivery for notification %s: user %s has no registered devices.",
            notification_id,
            notification.user_id,
        )
        return {"delivered": False, "error": "No push device is registered for the recipient."}

    data = {str(key): str(value) for key, value in notification.data.items()}
    data.update(
        {
            "notification_id": str(notification.id),
            "notification_type": notification.notification_type,
            "role": notification.user.profile.role,
        }
    )
    if notification.order_id:
        data["order_public_id"] = str(notification.order.public_id)

    stale_device_ids = []
    sent_count = 0
    failure_reasons = []
    for device_id, token, language_code in tokens:
        notification_title, notification_body = localized_notification_content(
            notification, language_code
        )
        try:
            messaging.send(
                messaging.Message(
                    token=token,
                    notification=messaging.Notification(
                        title=notification_title,
                        body=notification_body[:200],
                    ),
                    data=data,
                    android=messaging.AndroidConfig(
                        priority="high",
                        notification=messaging.AndroidNotification(
                            channel_id="smartdrop_order_updates"
                        ),
                    ),
                ),
                app=app,
            )
            sent_count += 1
        except messaging.UnregisteredError:
            stale_device_ids.append(device_id)
        except Exception as error:
            failure_reasons.append(str(error)[:300])
            logger.exception("FCM delivery failed for notification %s", notification_id)

    if stale_device_ids:
        PushDevice.objects.filter(id__in=stale_device_ids).delete()
    logger.info(
        "FCM delivery for notification %s accepted by %s of %s device(s).",
        notification_id,
        sent_count,
        len(tokens),
    )
    return {
        "delivered": sent_count > 0,
        "error": "; ".join(failure_reasons[:3]),
    }


@shared_task(bind=True)
def deliver_notification_sms_task(self, notification_id):
    try:
        notification = Notification.objects.select_related(
            "user__profile", "order__locker_station"
        ).get(id=notification_id)
    except Notification.DoesNotExist:
        return False

    if notification.notification_type != Notification.Type.ORDER_READY_FOR_PICKUP:
        notification.sms_delivery_status = Notification.SmsDeliveryStatus.SKIPPED
        notification.sms_delivery_error = "SMS is only enabled for pickup-ready orders."
        notification.save(update_fields=("sms_delivery_status", "sms_delivery_error"))
        return False

    raw_phone = getattr(getattr(notification.user, "profile", None), "phone", "")
    phone = _normalize_sms_number(raw_phone)
    if not phone:
        notification.sms_delivery_status = Notification.SmsDeliveryStatus.SKIPPED
        notification.sms_delivery_error = "User has no valid phone number."
        notification.save(update_fields=("sms_delivery_status", "sms_delivery_error"))
        return False

    if not settings.SMARTDROP_PUBLIC_BASE_URL.startswith("https://"):
        notification.sms_delivery_status = Notification.SmsDeliveryStatus.SKIPPED
        notification.sms_delivery_error = "A public HTTPS tracking URL is not configured."
        notification.save(update_fields=("sms_delivery_status", "sms_delivery_error"))
        return False

    if not settings.TWILIO_ACCOUNT_SID or not settings.TWILIO_AUTH_TOKEN or not (
        settings.TWILIO_MESSAGING_SERVICE_SID or settings.TWILIO_FROM_NUMBER
    ):
        notification.sms_delivery_status = Notification.SmsDeliveryStatus.SKIPPED
        notification.sms_delivery_error = "SMS provider credentials are not configured."
        notification.save(update_fields=("sms_delivery_status", "sms_delivery_error"))
        return False

    notification.sms_delivery_attempts += 1
    try:
        send_sms_via_twilio(
            phone=phone,
            message=build_order_ready_sms(notification),
        )
    except Exception as error:
        logger.exception("SMS delivery failed for notification %s", notification_id)
        notification.sms_delivery_status = Notification.SmsDeliveryStatus.FAILED
        notification.sms_delivery_error = str(error)[:1000]
        notification.save(update_fields=(
            "sms_delivery_status", "sms_delivery_attempts", "sms_delivery_error"
        ))
        return False

    notification.sms_delivery_status = Notification.SmsDeliveryStatus.SENT
    notification.sms_sent_at = timezone.now()
    notification.sms_delivery_error = ""
    notification.save(update_fields=(
        "sms_delivery_status", "sms_delivery_attempts", "sms_sent_at", "sms_delivery_error"
    ))
    return True


@shared_task(bind=True)
def dispatch_notification_outbox_task(self):
    """Queue due outbox entries and recover entries abandoned by a worker."""
    now = timezone.now()
    stale_before = now - OUTBOX_STALE_AFTER
    NotificationOutbox.objects.filter(
        status=NotificationOutbox.Status.QUEUED,
        queued_at__lt=stale_before,
    ).update(
        status=NotificationOutbox.Status.PENDING,
        queued_at=None,
        available_at=now,
        last_error="Recovered an outbox entry that was queued but not processed.",
    )
    NotificationOutbox.objects.filter(
        status=NotificationOutbox.Status.PROCESSING,
        started_at__lt=stale_before,
    ).update(
        status=NotificationOutbox.Status.PENDING,
        started_at=None,
        available_at=now,
        last_error="Recovered an outbox entry left processing by a stopped worker.",
    )

    with transaction.atomic():
        events = list(
            NotificationOutbox.objects.select_for_update(skip_locked=True)
            .filter(
                status=NotificationOutbox.Status.PENDING,
                available_at__lte=now,
            )
            .order_by("available_at", "id")[:OUTBOX_BATCH_SIZE]
        )
        for event in events:
            event.status = NotificationOutbox.Status.QUEUED
            event.queued_at = now
            event.save(update_fields=("status", "queued_at", "updated_at"))

    for event in events:
        try:
            process_notification_outbox_event_task.delay(event.id)
        except Exception as error:
            logger.exception("Could not queue notification outbox event %s", event.id)
            NotificationOutbox.objects.filter(
                pk=event.id,
                status=NotificationOutbox.Status.QUEUED,
            ).update(
                status=NotificationOutbox.Status.PENDING,
                queued_at=None,
                available_at=now + timedelta(seconds=15),
                last_error=str(error)[:2000],
            )

    if events:
        logger.info("Queued %s notification outbox event(s).", len(events))
    return len(events)


@shared_task(bind=True)
def process_notification_outbox_event_task(self, event_id):
    """Deliver one notification channel and persist its retry/terminal state."""
    with transaction.atomic():
        try:
            event = (
                NotificationOutbox.objects.select_for_update()
                .select_related("notification")
                .get(pk=event_id)
            )
        except NotificationOutbox.DoesNotExist:
            return False

        if event.status != NotificationOutbox.Status.QUEUED:
            return event.status == NotificationOutbox.Status.SENT

        event.status = NotificationOutbox.Status.PROCESSING
        event.attempts += 1
        event.started_at = timezone.now()
        event.save(update_fields=("status", "attempts", "started_at", "updated_at"))
        notification_id = event.notification_id
        channel = event.channel

    try:
        if channel == NotificationOutbox.Channel.EMAIL:
            delivered = deliver_notification_email_task.run(notification_id)
            notification = Notification.objects.get(pk=notification_id)
            if not delivered:
                if notification.delivery_status == Notification.DeliveryStatus.SKIPPED:
                    _finish_notification_outbox_event(
                        event_id=event_id,
                        status=NotificationOutbox.Status.SKIPPED,
                        error=notification.delivery_error,
                    )
                    return False
                raise RuntimeError(
                    notification.delivery_error or "Email delivery was not accepted."
                )
        elif channel == NotificationOutbox.Channel.PUSH:
            push_result = deliver_notification_push_task.run(notification_id)
            delivered = (
                push_result.get("delivered", False)
                if isinstance(push_result, dict)
                else bool(push_result)
            )
            if not delivered:
                raise RuntimeError(
                    (
                        push_result.get("error")
                        if isinstance(push_result, dict)
                        else "FCM did not accept delivery for any registered device."
                    )
                    or "FCM did not accept delivery for any registered device."
                )
        else:
            raise RuntimeError(f"Unsupported notification channel: {channel}")
    except Exception as error:
        logger.exception(
            "Notification outbox event %s failed on attempt %s.",
            event_id,
            event.attempts,
        )
        _retry_or_fail_notification_outbox_event(event_id, error)
        return False

    _finish_notification_outbox_event(
        event_id=event_id,
        status=NotificationOutbox.Status.SENT,
    )
    return True


def _finish_notification_outbox_event(*, event_id, status, error=""):
    NotificationOutbox.objects.filter(pk=event_id).update(
        status=status,
        processed_at=timezone.now(),
        started_at=None,
        queued_at=None,
        last_error=error[:2000],
        updated_at=timezone.now(),
    )
    logger.info(
        "Notification outbox event %s finished with status %s.",
        event_id,
        status,
    )


def _retry_or_fail_notification_outbox_event(event_id, error):
    now = timezone.now()
    try:
        event = NotificationOutbox.objects.get(pk=event_id)
    except NotificationOutbox.DoesNotExist:
        return

    if event.attempts >= OUTBOX_MAX_ATTEMPTS:
        status = NotificationOutbox.Status.FAILED
        available_at = now
        processed_at = now
    else:
        status = NotificationOutbox.Status.PENDING
        available_at = now + _outbox_retry_delay(event.attempts)
        processed_at = None

    NotificationOutbox.objects.filter(pk=event_id).update(
        status=status,
        available_at=available_at,
        queued_at=None,
        started_at=None,
        processed_at=processed_at,
        last_error=str(error)[:2000],
        updated_at=now,
    )
    logger.warning(
        "Notification outbox event %s set to %s after attempt %s: %s",
        event_id,
        status,
        event.attempts,
        error,
    )
