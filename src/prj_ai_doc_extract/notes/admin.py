from django.contrib import admin

from .models import NoteRecord


@admin.register(NoteRecord)
class NoteAdmin(admin.ModelAdmin[NoteRecord]):
    list_display = ("title", "archived", "created_at", "updated_at")
    list_filter = ("archived",)
    search_fields = ("title",)
    readonly_fields = ("id", "created_at", "updated_at")
