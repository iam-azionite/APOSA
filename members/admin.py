from django.contrib import admin
from .models import (
    Zone,
    Member,
    UserProfile,
    TransferRequest,
    ShepherdingGroup
)


@admin.register(Zone)
class ZoneAdmin(admin.ModelAdmin):
    list_display = ('name', 'representative')
    search_fields = ('name',)


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = (
        'full_name',
        'user',
        'phone_number',
        'course',
        'level',
        'residential_area',
        'zone',
        'zone_confirmed',
        'registered_by',
        'created_at',
    )

    list_filter = (
        'zone',
        'zone_confirmed',
        'level',
        'course',
    )

    search_fields = (
        'full_name',
        'phone_number',
        'residential_area',
        'course',
        'user__username',
        'user__email',
        'zone__name',
        'registered_by__username',
    )

    list_editable = ('zone_confirmed',)
    list_per_page = 25
    ordering = ('full_name',)
    readonly_fields = ('created_at',)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'role', 'zone')
    list_filter = ('role', 'zone')
    search_fields = ('user__username', 'user__email')


@admin.register(TransferRequest)
class TransferRequestAdmin(admin.ModelAdmin):
    list_display = (
        'member',
        'from_zone',
        'to_zone',
        'status',
        'requested_by',
        'created_at',
    )

    list_filter = ('status', 'from_zone', 'to_zone')
    search_fields = ('member__full_name', 'requested_by__username')
    readonly_fields = ('created_at', 'reviewed_at')


@admin.register(ShepherdingGroup)
class ShepherdingGroupAdmin(admin.ModelAdmin):
    list_display = ('shepherd', 'created_at')
    search_fields = ('shepherd__full_name',)
    readonly_fields = ('created_at',)