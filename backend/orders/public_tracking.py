from django.conf import settings
from django.core import signing
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import Order


@never_cache
@require_GET
def public_order_tracking(request, token):
    try:
        payload = signing.loads(
            token,
            salt="smartdrop.public-order-tracking.v1",
            max_age=settings.PUBLIC_TRACKING_TOKEN_MAX_AGE_SECONDS,
        )
        public_id = payload["order_id"]
    except (signing.BadSignature, signing.SignatureExpired, KeyError, TypeError):
        return render(
            request,
            "orders/public_tracking_unavailable.html",
            status=410,
        )

    order = get_object_or_404(
        Order.objects.select_related("locker_station", "assigned_drawer"),
        public_id=public_id,
    )
    return render(
        request,
        "orders/public_tracking.html",
        {
            "order": order,
            "status_label": order.get_status_display(),
            "now": timezone.now(),
        },
    )
