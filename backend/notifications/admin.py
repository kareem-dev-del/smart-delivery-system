from django.contrib import admin

from .models import NotificationOutbox


@admin.register(NotificationOutbox)
class NotificationOutboxAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "notification_id",
        "channel",
        "status",
        "attempts",
        "available_at",
        "processed_at",
    )
    list_filter = ("channel", "status")
    search_fields = ("notification__user__username", "last_error")
    readonly_fields = tuple(field.name for field in NotificationOutbox._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
