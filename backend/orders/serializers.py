from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from lockers.models import LockerStation

from .models import Order, OrderItem

from .services import build_pickup_route, create_order, get_order_pickup_stops


class OrderItemCreateSerializer(serializers.Serializer):
    product_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1)


class OrderCreateSerializer(serializers.Serializer):
    items = OrderItemCreateSerializer(many=True, allow_empty=False)
    locker_station_id = serializers.IntegerField(min_value=1)

    def validate_items(self, items):
        product_ids = [item["product_id"] for item in items]

        if len(product_ids) != len(set(product_ids)):
            raise serializers.ValidationError(
                "A product can appear only once in an order."
            )

        return items

    def create(self, validated_data):
        try:
            return create_order(
                customer=validated_data["customer"],
                items=validated_data["items"],
                locker_station_id=validated_data.get("locker_station_id"),
            )
        except DjangoValidationError as error:
            detail = getattr(error, "message_dict", error.messages)
            raise serializers.ValidationError(detail) from error


class OrderItemReadSerializer(serializers.ModelSerializer):
    line_total = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = OrderItem
        fields = (
            "product",
            "product_name",
            "product_size",
            "unit_price",
            "quantity",
            "line_total",
        )

class LockerSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = LockerStation
        fields = (
            "id",
            "name",
            "code",
            "address",
            "latitude",
            "longitude",
        )


class OrderTrackingStepSerializer(serializers.Serializer):
    title = serializers.CharField()
    description = serializers.CharField(allow_null=True)
    timestamp = serializers.DateTimeField(allow_null=True)
    isCompleted = serializers.BooleanField()
    isCurrent = serializers.BooleanField()


class CourierAssignmentPlanItemSerializer(serializers.Serializer):
    order_public_id = serializers.UUIDField()
    courier_id = serializers.IntegerField(min_value=1)


class CourierAssignmentPlanApplySerializer(serializers.Serializer):
    assignments = CourierAssignmentPlanItemSerializer(many=True, allow_empty=False)

    def validate_assignments(self, assignments):
        order_ids = [item["order_public_id"] for item in assignments]
        courier_ids = [item["courier_id"] for item in assignments]
        if len(order_ids) != len(set(order_ids)):
            raise serializers.ValidationError("Each order can appear only once.")
        if len(courier_ids) != len(set(courier_ids)):
            raise serializers.ValidationError("Each courier can appear only once.")
        if len(assignments) > 100:
            raise serializers.ValidationError("A plan can contain at most 100 assignments.")
        return assignments


class CourierPickupStopSerializer(serializers.Serializer):
    name = serializers.CharField()
    address = serializers.CharField()
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6)


class CourierAssignmentPlanAssignmentSerializer(serializers.Serializer):
    order_public_id = serializers.UUIDField()
    customer_username = serializers.CharField()
    locker_code = serializers.CharField()
    courier_id = serializers.IntegerField()
    courier_username = serializers.CharField()
    distance_km = serializers.FloatField()
    location_updated_at = serializers.DateTimeField()
    pickup_stops = CourierPickupStopSerializer(many=True)


class CourierAssignmentPlanUnassignedSerializer(serializers.Serializer):
    order_public_id = serializers.UUIDField()
    reason = serializers.ChoiceField(choices=(
        "locker_not_assigned", "pickup_location_missing", "no_eligible_courier",
        "no_unique_courier_remaining"
    ))


class CourierAssignmentPlanSerializer(serializers.Serializer):
    orders_considered = serializers.IntegerField()
    orders_deferred = serializers.IntegerField()
    couriers_available = serializers.IntegerField()
    assignment_count = serializers.IntegerField()
    total_distance_km = serializers.FloatField()
    distance_method = serializers.ChoiceField(choices=("straight_line",))
    assignments = CourierAssignmentPlanAssignmentSerializer(many=True)
    unassigned_orders = CourierAssignmentPlanUnassignedSerializer(many=True)


class CourierAssignmentPlanAppliedItemSerializer(serializers.Serializer):
    order_public_id = serializers.UUIDField()
    courier_id = serializers.IntegerField()
    courier_username = serializers.CharField()
    courier_assigned_at = serializers.DateTimeField()
    distance_km = serializers.FloatField()
    distance_method = serializers.ChoiceField(choices=("straight_line",))
    location_updated_at = serializers.DateTimeField()
    pickup_stops = CourierPickupStopSerializer(many=True)


class CourierAssignmentPlanApplyResponseSerializer(serializers.Serializer):
    applied_count = serializers.IntegerField()
    assignments = CourierAssignmentPlanAppliedItemSerializer(many=True)


class OrderReadSerializer(serializers.ModelSerializer):
    items = OrderItemReadSerializer(many=True, read_only=True)
    steps = serializers.SerializerMethodField()
    locker = LockerSummarySerializer(
        source="locker_station",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = Order
        fields = (
            "public_id",
            "status",
            "total_amount",
            "locker",
            "courier_assigned_at",
            "courier_picked_up_at",
            "assigned_at",
            "ready_for_pickup_at",
            "delivery_deadline",
            "collected_at",
            "returned_at",
            "cancelled_at",
            "created_at",
            "updated_at",
            "items",
            "steps",
        )
        read_only_fields = fields

    @extend_schema_field(OrderTrackingStepSerializer(many=True))
    def get_steps(self, order) -> list[dict[str, object]]:
        return build_order_timeline(order)


def build_order_timeline(order) -> list[dict[str, object]]:
    """Return the common read-only milestone timeline for customers and admins."""
    steps = [
        ("Order placed", "Your order was created.", order.created_at),
        (
            "Locker assigned",
            "A station and drawer were reserved for your order.",
            order.assigned_at,
        ),
        (
            "Courier assigned",
            "A courier was assigned to deliver your order to the locker.",
            order.courier_assigned_at,
        ),
        (
            "Picked up by courier",
            "The courier picked up your order for delivery to the station.",
            order.courier_picked_up_at,
        ),
        (
            "Ready for pickup",
            "The locker confirmed the package is ready.",
            order.ready_for_pickup_at,
        ),
        ("Collected", "Your order was collected.", order.collected_at),
    ]
    if order.pickup_opened_at:
        steps.insert(
            4,
            (
                "Pickup opened",
                "A pickup attempt was started at the locker.",
                order.pickup_opened_at,
            ),
        )
    if order.return_opened_at:
        steps.append(
            (
                "Return started",
                "The order requires a return to the locker.",
                order.return_opened_at,
            )
        )
    if order.returned_at:
        steps.append(("Returned", "The order was returned to the locker.", order.returned_at))
    if order.cancelled_at:
        steps.append(("Cancelled", "This order was cancelled.", order.cancelled_at))
    if order.status == Order.Status.EXPIRED:
        steps.append(
            (
                "Pickup expired",
                "The pickup window ended before collection.",
                order.delivery_deadline or order.updated_at,
            )
        )

    terminal_statuses = {
        Order.Status.CANCELLED,
        Order.Status.EXPIRED,
        Order.Status.RETURNED,
    }
    if order.status in terminal_statuses:
        steps = [
            step
            for step in steps
            if step[2] is not None
            or step[0]
            in {"Cancelled", "Pickup expired", "Return started", "Returned"}
        ]

    current_title = {
        Order.Status.AWAITING_LOCKER: "Locker assigned",
        Order.Status.ASSIGNED: (
            "Courier assigned"
            if order.courier_assigned_at is None
            else "Picked up by courier"
            if order.courier_picked_up_at is None
            else "Ready for pickup"
        ),
        Order.Status.READY_FOR_PICKUP: "Collected",
        Order.Status.COLLECTED: "Collected",
        Order.Status.EXPIRED: "Pickup expired",
        Order.Status.RETURNED: "Returned",
        Order.Status.CANCELLED: "Cancelled",
    }.get(order.status)
    current_index = next(
        (i for i, (title, _, _) in enumerate(steps) if title == current_title),
        None,
    )

    return [
        {
            "title": title,
            "description": description,
            "timestamp": timestamp.isoformat() if timestamp is not None else None,
            "isCompleted": timestamp is not None,
            "isCurrent": index == current_index,
        }
        for index, (title, description, timestamp) in enumerate(steps)
    ]


class OrderTrackingSerializer(serializers.ModelSerializer):
    order_id = serializers.UUIDField(source="public_id", read_only=True)
    tracking_number = serializers.UUIDField(source="public_id", read_only=True)
    courier = serializers.SerializerMethodField()
    estimated_delivery = serializers.DateTimeField(
        source="delivery_deadline", read_only=True, allow_null=True
    )
    locker_name = serializers.CharField(
        source="locker_station.name", read_only=True, allow_null=True
    )
    locker_address = serializers.CharField(
        source="locker_station.address", read_only=True, allow_null=True
    )
    locker_code = serializers.CharField(
        source="locker_station.code", read_only=True, allow_null=True
    )
    drawer_number = serializers.IntegerField(
        source="assigned_drawer.number", read_only=True, allow_null=True
    )
    steps = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            "order_id",
            "tracking_number",
            "status",
            "courier_picked_up_at",
            "courier",
            "estimated_delivery",
            "locker_name",
            "locker_address",
            "locker_code",
            "drawer_number",
            "steps",
        )

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_courier(self, order) -> str | None:
        courier = order.assigned_courier
        if courier is None:
            return None
        return courier.get_full_name().strip() or courier.username

    @extend_schema_field(OrderTrackingStepSerializer(many=True))
    def get_steps(self, order) -> list[dict[str, object]]:
        return build_order_timeline(order)


class OrderAdminReadSerializer(OrderReadSerializer):
    pickup_stops = serializers.SerializerMethodField()
    customer = serializers.IntegerField(
        source="customer_id",
        read_only=True,
    )
    customer_username = serializers.CharField(
        source="customer.username",
        read_only=True,
    )

    assigned_courier = serializers.IntegerField(
        source="assigned_courier_id",
        read_only=True,
        allow_null=True,
    )
    assigned_courier_username = serializers.CharField(
        source="assigned_courier.username",
        read_only=True,
        allow_null=True,
    )

    locker_station = serializers.IntegerField(
        source="locker_station_id",
        read_only=True,
        allow_null=True,
    )
    assigned_drawer = serializers.IntegerField(
        source="assigned_drawer_id",
        read_only=True,
        allow_null=True,
    )
    assigned_drawer_number = serializers.IntegerField(
        source="assigned_drawer.number",
        read_only=True,
        allow_null=True,
    )

    class Meta(OrderReadSerializer.Meta):
        fields = OrderReadSerializer.Meta.fields + (
            "customer",
            "customer_username",
            "assigned_courier",
            "assigned_courier_username",
            "locker_station",
            "assigned_drawer",
            "assigned_drawer_number",
            "pickup_opened_at",
            "return_opened_at",
            "pickup_stops",

        )
        read_only_fields = fields

    @extend_schema_field(CourierPickupStopSerializer(many=True))
    def get_pickup_stops(self, order) -> list[dict[str, object]]:
        courier = order.assigned_courier
        profile = getattr(courier, "profile", None) if courier else None
        if (
            profile is None
            or profile.courier_latitude is None
            or profile.courier_longitude is None
        ):
            return get_order_pickup_stops(order) or []
        route = build_pickup_route(
            order, profile.courier_latitude, profile.courier_longitude
        )
        return route["pickup_stops"] if route else []

class CourierOrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = (
            "product_name",
            "product_size",
            "quantity",
            "pickup_location_name",
            "pickup_location_address",
        )


class CourierAssignmentOrderSerializer(serializers.ModelSerializer):
    items = CourierOrderItemSerializer(many=True, read_only=True)
    steps = serializers.SerializerMethodField()
    pickup_stops = serializers.SerializerMethodField()

    locker_name = serializers.CharField(
        source="locker_station.name",
        read_only=True,
        allow_null=True,
    )
    locker_code = serializers.CharField(
        source="locker_station.code",
        read_only=True,
        allow_null=True,
    )
    locker_address = serializers.CharField(
        source="locker_station.address",
        read_only=True,
        allow_null=True,
    )
    locker_latitude = serializers.DecimalField(
        source="locker_station.latitude",
        max_digits=9,
        decimal_places=6,
        read_only=True,
        allow_null=True,
    )
    locker_longitude = serializers.DecimalField(
        source="locker_station.longitude",
        max_digits=9,
        decimal_places=6,
        read_only=True,
        allow_null=True,
    )
    drawer_number = serializers.IntegerField(
        source="assigned_drawer.number",
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = Order
        fields = (
            "public_id",
            "status",
            "locker_name",
            "locker_code",
            "locker_address",
            "locker_latitude",
            "locker_longitude",
            "drawer_number",
            "courier_assigned_at",
            "courier_picked_up_at",
            "assigned_at",
            "ready_for_pickup_at",
            "created_at",
            "items",
            "steps",
            "pickup_stops",
        )

    @extend_schema_field(OrderTrackingStepSerializer(many=True))
    def get_steps(self, order) -> list[dict[str, object]]:
        return build_order_timeline(order)

    @extend_schema_field(CourierPickupStopSerializer(many=True))
    def get_pickup_stops(self, order) -> list[dict[str, object]]:
        request = self.context.get("request")
        profile = getattr(getattr(request, "user", None), "profile", None)
        if (
            profile is None
            or profile.courier_latitude is None
            or profile.courier_longitude is None
        ):
            return get_order_pickup_stops(order) or []
        route = build_pickup_route(
            order, profile.courier_latitude, profile.courier_longitude
        )
        return route["pickup_stops"] if route else []


class OrderDrawerAssignmentSerializer(serializers.Serializer):
    locker_station_id = serializers.IntegerField(min_value=1)
    drawer_id = serializers.IntegerField(min_value=1)  


class PickupQRResponseSerializer(serializers.Serializer):
    token = serializers.CharField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    order_public_id = serializers.UUIDField(read_only=True)
    locker_name = serializers.CharField(read_only=True)
    locker_code = serializers.CharField(read_only=True)
    locker_address = serializers.CharField(read_only=True)


class CourierDepositQRResponseSerializer(serializers.Serializer):
    token = serializers.CharField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    order_public_id = serializers.UUIDField(read_only=True)
    locker_name = serializers.CharField(read_only=True)
    locker_code = serializers.CharField(read_only=True)
    drawer_number = serializers.IntegerField(read_only=True)

class CourierReturnQRResponseSerializer(serializers.Serializer):
    token = serializers.CharField(read_only=True)
    expires_at = serializers.DateTimeField(read_only=True)
    order_public_id = serializers.UUIDField(read_only=True)
    locker_name = serializers.CharField(read_only=True)
    locker_code = serializers.CharField(read_only=True)
    locker_address = serializers.CharField(read_only=True)    



class OrderCourierAssignmentSerializer(serializers.Serializer):
    courier_id = serializers.IntegerField(min_value=1)


class CourierProgressUpdateSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=("picked_up",))


class OrderCourierAssignmentResponseSerializer(serializers.Serializer):
    order_public_id = serializers.UUIDField(read_only=True)
    courier_id = serializers.IntegerField(read_only=True)
    courier_username = serializers.CharField(read_only=True)
    courier_assigned_at = serializers.DateTimeField(read_only=True)  
    distance_km = serializers.FloatField(read_only=True, required=False)
    distance_method = serializers.CharField(read_only=True, required=False)
    location_updated_at = serializers.DateTimeField(read_only=True, required=False)
    pickup_stops = CourierPickupStopSerializer(many=True, read_only=True, required=False)


class AdminOrderListFilterSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=Order.Status.choices,
        required=False,
    )
    locker_station_id = serializers.IntegerField(
        min_value=1,
        required=False,
    )
    courier_id = serializers.IntegerField(
        min_value=1,
        required=False,
    )
    customer_id = serializers.IntegerField(
        min_value=1,
        required=False,
    )
    search = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
        max_length=100,
    )    

