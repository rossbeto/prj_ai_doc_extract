"""Admin: progress at a glance, items inline, cancel and retry as actions (through the services)."""

from __future__ import annotations

from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest

from . import services
from .domain import JobError
from .models import Job, JobItem


class JobItemInline(admin.TabularInline[JobItem, Job]):
    model = JobItem
    extra = 0
    can_delete = False
    show_change_link = False
    fields = ("seq", "status", "attempts", "error", "next_attempt_at", "finished_at")
    readonly_fields = fields
    max_num = 0


@admin.register(Job)
class JobAdmin(admin.ModelAdmin[Job]):
    list_display = (
        "id",
        "kind",
        "status",
        "progress_display",
        "total",
        "failed",
        "created_at",
        "finished_at",
    )
    list_filter = ("status", "kind")
    readonly_fields = tuple(f.name for f in Job._meta.fields)
    inlines = (JobItemInline,)
    actions = ("cancel", "retry_failed")

    @admin.display(description="progress")
    def progress_display(self, job: Job) -> str:
        return f"{job.progress}%"

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    @admin.action(description="Cancel the selected jobs")
    def cancel(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._each(request, queryset, services.cancel_job)

    @admin.action(description="Retry the failed items of the selected jobs")
    def retry_failed(self, request: HttpRequest, queryset: QuerySet[Job]) -> None:
        self._each(request, queryset, services.retry_failed)

    def _each(self, request: HttpRequest, queryset: QuerySet[Job], action: object) -> None:
        done = 0
        for job in queryset:
            try:
                action(job.pk)  # type: ignore[operator]
                done += 1
            except JobError as exc:
                self.message_user(request, f"{job.pk}: {exc}", messages.WARNING)
        if done:
            self.message_user(request, f"{done} job(s) updated", messages.SUCCESS)
