# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Yhteyksien tokenit ja tilausten HMAC-salaisuudet salataan kantaan (core.crypto). Vanhat arvot salataan paikallaan."""
from django.db import migrations, models


def encrypt_existing(apps, schema_editor):
    from core import crypto
    Subscription = apps.get_model("epcis", "Subscription")
    Peer = apps.get_model("epcis", "Peer")
    for s in Subscription.objects.exclude(secret_enc=""):
        if not s.secret_enc.startswith(crypto.PREFIX):
            s.secret_enc = crypto.encrypt(s.secret_enc)
            s.save(update_fields=["secret_enc"])
    for p in Peer.objects.all():
        if p.token_enc and not p.token_enc.startswith(crypto.PREFIX):
            p.token_enc = crypto.encrypt(p.token_enc)
            p.save(update_fields=["token_enc"])


class Migration(migrations.Migration):

    dependencies = [
        ("epcis", "0002_peers"),
    ]

    operations = [
        migrations.RenameField(model_name="subscription", old_name="secret", new_name="secret_enc"),
        migrations.AlterField(model_name="subscription", name="secret_enc", field=models.CharField(blank=True, max_length=400)),
        migrations.RenameField(model_name="peer", old_name="token", new_name="token_enc"),
        migrations.AlterField(model_name="peer", name="token_enc", field=models.CharField(max_length=400)),
        migrations.RunPython(encrypt_existing, migrations.RunPython.noop),
    ]
