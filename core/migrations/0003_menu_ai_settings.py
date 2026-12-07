# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Ylläpito > AI-asetukset omaksi valikko-oikeudekseen; olemassa oleva pääkäyttäjärooli saa sen heti."""
from django.db import migrations


def grant(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    Role = apps.get_model("core", "Role")
    ct, _c = ContentType.objects.get_or_create(app_label="core", model="menuaccess")
    p, _c = Permission.objects.get_or_create(content_type=ct, codename="menu_ai_settings", defaults={"name": "Menu: AI settings"})
    for role in Role.objects.filter(code="admin").select_related("group"):
        role.group.permissions.add(p)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0002_berry_passport_label'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='menuaccess',
            options={'default_permissions': (), 'managed': False, 'permissions': [('menu_dashboard', 'Menu: Dashboard'), ('menu_monitor', 'Menu: EPCIS monitor'), ('menu_process', 'Menu: Processes'), ('menu_capture', 'Menu: Capture events'), ('menu_passports', 'Menu: Berry passports'), ('menu_mobile', 'Menu: Mobile capture'), ('menu_builder', 'Menu: Mobile screen builder'), ('menu_assistant', 'Menu: AI assistant'), ('menu_parties', 'Menu: Parties and locations'), ('menu_products', 'Menu: Products'), ('menu_connections', 'Menu: Connections and API'), ('menu_ai_settings', 'Menu: AI settings'), ('menu_roles', 'Menu: Roles and menus'), ('menu_users', 'Menu: Users')]},
        ),
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
