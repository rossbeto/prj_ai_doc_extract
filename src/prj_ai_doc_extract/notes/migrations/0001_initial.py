# Initial schema (created by makemigrations; review every migration before committing it).

import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='NoteRecord',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('title', models.CharField(max_length=200)),
                ('body', models.TextField(blank=True, default='')),
                ('archived', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField()),
                ('updated_at', models.DateTimeField()),
            ],
            options={
                'verbose_name': 'note',
                'db_table': 'notes',
                'ordering': ('-created_at',),
                'indexes': [models.Index(fields=['archived', 'created_at'], name='notes_archived_created')],
            },
        ),
    ]
