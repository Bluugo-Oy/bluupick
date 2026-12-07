# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Sopiminen poistettu: mallin tila on käytössä / ei käytössä, ei versioita, tiivisteitä eikä hyväksyntöjä.
Saman koodin versioista käyttöön jää sovittu (tai muuten uusin ei korvattu), muut merkitään ei käytössä."""
from django.db import migrations, models


def forwards(apps, schema_editor):
    PM = apps.get_model("chain", "ProcessModel")
    codes = set(PM.objects.values_list("code", flat=True))
    for code in codes:
        ms = list(PM.objects.filter(code=code).order_by("-version"))
        keep = next((m for m in ms if m.status == "agreed"), None) or next((m for m in ms if m.status != "retired"), None)
        for m in ms:
            m.status = "active" if m == keep else "retired"
            m.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("chain", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RemoveField(model_name="processmodel", name="approvals"),
        migrations.RemoveField(model_name="processmodel", name="content_hash"),
        migrations.AlterField(
            model_name="processmodel", name="status",
            field=models.CharField(choices=[("active", "active"), ("retired", "inactive")], default="active", max_length=10)),
        migrations.AlterField(
            model_name="processmodel", name="items",
            field=models.ManyToManyField(blank=True, help_text="Products (GTIN) of the participating parties that belong to this process",
                                         related_name="process_models", to="core.tradeitem")),
        migrations.AlterModelOptions(
            name="processmodel",
            options={"ordering": ["code", "-version"], "permissions": [("edit_main_process", "Edit process models")]}),
    ]
