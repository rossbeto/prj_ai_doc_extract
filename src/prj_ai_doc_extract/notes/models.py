"""Persistence for notes. The rules live in ``domain``; this model only stores what the domain decided."""

from __future__ import annotations

import uuid

from django.db import models

from .domain import TITLE_MAX, Note


class NoteRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=TITLE_MAX)
    body = models.TextField(blank=True, default="")
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "notes"
        ordering = ("-created_at",)
        indexes = (models.Index(fields=("archived", "created_at"), name="notes_archived_created"),)
        verbose_name = "note"

    def __str__(self) -> str:
        return self.title

    def to_domain(self) -> Note:
        return Note(self.id, self.title, self.body, self.archived, self.created_at, self.updated_at)

    @classmethod
    def from_domain(cls, note: Note) -> NoteRecord:
        return cls(
            id=note.id,
            title=note.title,
            body=note.body,
            archived=note.archived,
            created_at=note.created_at,
            updated_at=note.updated_at,
        )
