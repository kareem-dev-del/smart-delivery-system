import json
import logging
import os
import base64
import re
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

from .models import Notification
from .models import PushDevice

logger = logging.getLogger(__name__)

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
    lines = [
        notification.message,
        "",
        f"حالة الشحنة: {_email_status_text(notification)}",
    ]

    if notification.order_id:
        order = notification.order
        lines.extend(("", f"رقم الشحنة: SD{order.public_id.hex[:10].upper()}"))
        if order.locker_station_id:
            lines.append(f"محطة الاستلام: {order.locker_station.name}")
            lines.append(f"العنوان: {order.locker_station.address}")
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
    status_by_type = {
        Notification.Type.ORDER_READY_FOR_PICKUP: "طلبك جاهز للاستلام",
        Notification.Type.ORDER_COURIER_PICKED_UP: "المندوب استلم طلبك وهو في الطريق إلى الخزانة",
        Notification.Type.ORDER_PICKUP_EXPIRED: "انتهت مهلة استلام الطلب",
        Notification.Type.COURIER_ASSIGNED: "تم تعيين مندوب لطلبك",
        Notification.Type.COURIER_ASSIGNMENT_CHANGED: "تم تحديث المندوب المعيّن لطلبك",
        Notification.Type.COURIER_RETURN_REQUIRED: "الطلب يحتاج إلى متابعة إرجاع",
    }
    return status_by_type.get(notification.notification_type, notification.title)


def _email_tracking_url(order):
    base_url = settings.SMARTDROP_PUBLIC_BASE_URL
    if not base_url.startswith("https://"):
        return ""
    try:
        return build_public_tracking_url(order)
    except (TypeError, ValueError, RuntimeError):
        logger.exception("Could not create a tracking link for order %s", order.pk)
        return ""


def build_notification_email_html(notification):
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
            "message": notification.message,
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
                subject=notification.title,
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
        return False

    firebase = _firebase_messaging()
    if firebase is None:
        logger.info("Skipping FCM delivery; Firebase service account is not configured.")
        return False

    messaging, app = firebase
    tokens = list(
        PushDevice.objects.filter(user=notification.user).values_list("id", "token")
    )
    if not tokens:
        logger.info(
            "Skipping FCM delivery for notification %s: user %s has no registered devices.",
            notification_id,
            notification.user_id,
        )
        return False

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
    for device_id, token in tokens:
        try:
            messaging.send(
                messaging.Message(
                    token=token,
                    notification=messaging.Notification(
                        title=notification.title,
                        body=notification.message[:200],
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
        except Exception:
            logger.exception("FCM delivery failed for notification %s", notification_id)

    if stale_device_ids:
        PushDevice.objects.filter(id__in=stale_device_ids).delete()
    logger.info(
        "FCM delivery for notification %s accepted by %s of %s device(s).",
        notification_id,
        sent_count,
        len(tokens),
    )
    return sent_count > 0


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
