from django.contrib import admin

from crowdraise.startups.models import Startup


@admin.register(Startup)
class StartupAdmin(admin.ModelAdmin[Startup]):
    list_display = ("name", "owner", "status", "moderation_state", "created_at")
    list_filter = ("status", "moderation_state")
    search_fields = ("name", "slug")
    exclude = ("ein",)

    def has_add_permission(self, request: object) -> bool:
        return False

    def has_change_permission(self, request: object, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: object, obj: object = None) -> bool:
        return False
