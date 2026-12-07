# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Roolin prosessivaiheet: rooliin voi kuulua monta prosessin ketjun vaihetta ("malli/vaihe")."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_profile_many_parties"),
    ]

    operations = [
        migrations.AddField(
            model_name="role",
            name="steps",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
