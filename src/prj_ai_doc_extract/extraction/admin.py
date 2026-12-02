"""The review queue: extractions that need a person, with approve / reject actions."""

from __future__ import annotations

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest

from . import services
from .models import Extraction, Upload


@admin.register(Extraction)
class ExtractionAdmin(admin.ModelAdmin[Extraction]):
    list_display = ("upload", "status", "confidence", "model", "cost_usd", "updated_at")
    list_filter = ("status",)
    readonly_fields = (
        "upload",
        "data",
        "issues",
        "confidence",
        "model",
        "cost_usd",
        "batch_id",
        "reviewed_by",
    )
    actions = ("approve", "reject")

    @admin.action(description="Approve the selected extractions")
    def approve(self, request: HttpRequest, queryset: QuerySet[Extraction]) -> None:
        for extraction in queryset:
            services.review(extraction.pk, approve=True, reviewer=request.user.get_username())

    @admin.action(description="Reject the selected extractions")
    def reject(self, request: HttpRequest, queryset: QuerySet[Extraction]) -> None:
        for extraction in queryset:
            services.review(extraction.pk, approve=False, reviewer=request.user.get_username())


@admin.register(Upload)
class UploadAdmin(admin.ModelAdmin[Upload]):
    list_display = ("filename", "created_at")
    exclude = ("content",)
