# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Haarautuva prosessi: vaiheen seuraavat vaiheet (tyhjä = järjestyksessä seuraava, kuten ennen)."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("chain", "0004_remove_internal_process"),
    ]

    operations = [
        migrations.AddField(
            model_name="step",
            name="next",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
