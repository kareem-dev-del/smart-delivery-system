from django.urls import path

from .views import (
    OrderDepositAPIView,
    OrderDetailAPIView,
    OrderDrawerAssignmentAPIView,
    OrderListCreateAPIView,
    OrderPickupQRAPIView,
    OrderCourierDepositQRAPIView,
    OrderCourierAssignmentAPIView,
    OrderNearestCourierAssignmentAPIView,
    CourierReturnOrderListAPIView,
    OrderReturnQRAPIView,
    CourierAssignmentListAPIView,
    OrderCancellationAPIView,
    AdminOrderListAPIView,
    OrderTrackingAPIView,
    CourierProgressUpdateAPIView,
    CourierAssignmentPlanAPIView,
)


urlpatterns = [
    path("", OrderListCreateAPIView.as_view(), name="order-list-create"),
    path(
        "admin/courier-assignment-plan/",
        CourierAssignmentPlanAPIView.as_view(),
        name="admin-courier-assignment-plan",
    ),
    path(
    "<uuid:public_id>/cancel/",
    OrderCancellationAPIView.as_view(),
    name="order-cancel",
    ),

    path(
        "<uuid:public_id>/assign/",
        OrderDrawerAssignmentAPIView.as_view(),
        name="order-assign-drawer",
    ),
    path(
        "<uuid:public_id>/deposit/",
        OrderDepositAPIView.as_view(),
        name="order-deposit",
    ),
    path(
    "<uuid:public_id>/pickup-qr/",
    OrderPickupQRAPIView.as_view(),
    name="order-pickup-qr",
    ),
    path(
        "<uuid:public_id>/deposit-qr/",
        OrderCourierDepositQRAPIView.as_view(),
        name="order-courier-deposit-qr",
    ),
    path(
        "<uuid:public_id>/tracking/",
        OrderTrackingAPIView.as_view(),
        name="order-tracking",
    ),
    path(
        "<uuid:public_id>/",
        OrderDetailAPIView.as_view(),
        name="order-detail",
    ),

    path(
    "<uuid:public_id>/assign-courier/",
    OrderCourierAssignmentAPIView.as_view(),
    name="order-assign-courier",
    ),
    path(
        "<uuid:public_id>/assign-nearest-courier/",
        OrderNearestCourierAssignmentAPIView.as_view(),
        name="order-assign-nearest-courier",
    ),

    path(
    "courier/returns/",
    CourierReturnOrderListAPIView.as_view(),
    name="courier-return-order-list",
    ),
    path(
        "<uuid:public_id>/return-qr/",
        OrderReturnQRAPIView.as_view(),
        name="order-return-qr",
    ),

    path(
    "courier/assignments/",
    CourierAssignmentListAPIView.as_view(),
    name="courier-assignment-list",
    ),
    path(
        "<uuid:public_id>/courier-progress/",
        CourierProgressUpdateAPIView.as_view(),
        name="courier-progress-update",
    ),

    path(
    "admin/",
    AdminOrderListAPIView.as_view(),
    name="admin-order-list",
    ),

    
]
