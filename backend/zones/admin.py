from django.contrib import admin

from .models import Zone, ZoneBoardMember, ZoneTrophy


@admin.register(Zone)
class ZoneAdmin(admin.ModelAdmin):
    list_display = ('name', 'country')
    list_filter = ('country',)
    search_fields = ('name',)


@admin.register(ZoneBoardMember)
class ZoneBoardMemberAdmin(admin.ModelAdmin):
    list_display = ('name', 'zone', 'role', 'order')
    list_filter = ('zone',)


@admin.register(ZoneTrophy)
class ZoneTrophyAdmin(admin.ModelAdmin):
    list_display = ('name', 'zone', 'year')
    list_filter = ('zone',)
