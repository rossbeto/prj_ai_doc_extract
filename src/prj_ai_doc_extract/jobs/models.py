"""Job and JobItem rows. Only ``services`` changes them; the rules are in ``domain``."""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models import Q

from .domain import Counts, ItemStatus, JobStatus


class Job(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=100)
    status = models.CharField(
        max_length=20,
        choices=[(s.value, s.value) for s in JobStatus],
        default=JobStatus.PENDING.value,
    )
    params = models.JSONField(default=dict, blank=True)
    idempotency_key = models.CharField(max_length=200, null=True, blank=True)
    created_by = models.CharField(max_length=150, blank=True, default="")
    total = models.PositiveIntegerField(default=0)
    succeeded = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    cancelled = models.PositiveIntegerField(default=0)
    cancel_requested = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "jobs_job"
        ordering = ("-created_at",)
        constraints = (
            models.UniqueConstraint(
                fields=("kind", "idempotency_key"),
                condition=Q(idempotency_key__isnull=False),
                name="jobs_job_idempotency",
            ),
        )

    def __str__(self) -> str:
        return f"{self.kind} {self.id}"

    @property
    def counts(self) -> Counts:
        return Counts(self.total, self.succeeded, self.failed, self.cancelled)

    @property
    def progress(self) -> int:
        return self.counts.percent


class JobItem(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="items")
    job_id: uuid.UUID  # the FK column (declared for type checkers without the Django plugin)
    seq = models.PositiveIntegerField()
    status = models.CharField(
        max_length=20,
        choices=[(s.value, s.value) for s in ItemStatus],
        default=ItemStatus.PENDING.value,
    )
    payload = models.JSONField(default=dict, blank=True)
    result = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True, default="")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    locked_by = models.CharField(max_length=200, blank=True, default="")
    locked_until = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "jobs_item"
        ordering = ("job", "seq")
        constraints = (models.UniqueConstraint(fields=("job", "seq"), name="jobs_item_job_seq"),)
        indexes = (
            models.Index(fields=("status", "next_attempt_at"), name="jobs_item_due"),
            models.Index(fields=("status", "locked_until"), name="jobs_item_lease"),
        )

    def __str__(self) -> str:
        return f"{self.job_id}#{self.seq}"
