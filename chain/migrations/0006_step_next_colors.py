# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Reitin korostus: viivan väri vaiheesta seuraavaan vaiheeseen (prosessikuvat)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("chain", "0005_step_next"),
    ]

    operations = [
        migrations.AddField(
            model_name="step",
            name="next_colors",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
