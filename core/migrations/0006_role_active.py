# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Roolille tila aktiivinen / ei aktiivinen: roolit luodaan vapaasti, mutta roolia, jonka alla on tehty asioita,
ei poisteta vaan merkitään ei aktiiviseksi."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0005_party_item_active'),
    ]

    operations = [
        migrations.AddField(
            model_name='role',
            name='active',
            field=models.BooleanField(default=True, verbose_name='Active'),
        ),
        migrations.AlterModelOptions(
            name='role',
            options={'ordering': ['order', 'id']},
        ),
    ]
