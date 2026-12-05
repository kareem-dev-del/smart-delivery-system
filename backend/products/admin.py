from django.contrib import admin

from .models import PickupLocation, Product


@admin.register(PickupLocation)
class PickupLocationAdmin(admin.ModelAdmin):
    list_display = ("name", "address", "latitude", "longitude", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "address")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "name", "pickup_location", "price", "stock", "size", "is_active", "created_at"
    )
    list_filter = ("size", "is_active")
    search_fields = ("name", "description")
    ordering = ("name",)
