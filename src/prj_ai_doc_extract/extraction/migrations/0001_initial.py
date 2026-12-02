# Initial schema of the extraction app (review every migration before committing it).

import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Upload",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("filename", models.CharField(max_length=255)),
                ("content", models.BinaryField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name="Extraction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("status", models.CharField(choices=[("auto_approved", "Auto Approved"), ("needs_review", "Needs Review"), ("approved", "Approved"), ("rejected", "Rejected"), ("failed", "Failed")], max_length=20)),
                ("data", models.JSONField(blank=True, null=True)),
                ("issues", models.JSONField(blank=True, default=list)),
                ("confidence", models.FloatField(default=0)),
                ("model", models.CharField(default="", max_length=100)),
                ("cost_usd", models.FloatField(default=0)),
                ("batch_id", models.CharField(blank=True, default="", max_length=100)),
                ("reviewed_by", models.CharField(blank=True, default="", max_length=150)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("upload", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="extraction", to="extraction.upload")),
            ],
            options={"indexes": [models.Index(fields=["status", "updated_at"], name="extraction_queue")]},
        ),
    ]
