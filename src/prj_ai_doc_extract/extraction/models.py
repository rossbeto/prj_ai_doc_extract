"""Uploads and their extractions (the review queue is the extractions waiting for a person)."""

from __future__ import annotations

import uuid

from django.db import models


class Upload(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    filename = models.CharField(max_length=255)
    content = models.BinaryField()  # small documents; use object storage for real volumes
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.filename


class Extraction(models.Model):
    class Status(models.TextChoices):
        AUTO_APPROVED = "auto_approved"
        NEEDS_REVIEW = "needs_review"
        APPROVED = "approved"
        REJECTED = "rejected"
        FAILED = "failed"

    upload = models.OneToOneField(Upload, on_delete=models.CASCADE, related_name="extraction")
    status = models.CharField(max_length=20, choices=Status.choices)
    data = models.JSONField(null=True, blank=True)
    issues = models.JSONField(default=list, blank=True)
    confidence = models.FloatField(default=0)
    model = models.CharField(max_length=100, default="")
    cost_usd = models.FloatField(default=0)
    batch_id = models.CharField(max_length=100, blank=True, default="")
    reviewed_by = models.CharField(max_length=150, blank=True, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = (models.Index(fields=("status", "updated_at"), name="extraction_queue"),)

    def __str__(self) -> str:
        # The foreign key id via the field (pyright does not know Django's generated `upload_id`).
        return f"{self.serializable_value('upload')} ({self.status})"
