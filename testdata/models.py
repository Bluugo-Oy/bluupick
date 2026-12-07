# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Testiaineiston prosessimallit marjatuotteille: tuoreiden marjojen ja pakastemarjojen pääprosessit sekä
pakkaamon ja tukun sisäiset prosessit. Mallit ovat sovittuja: jokainen osallinen on hyväksynyt ne."""
from django.contrib.auth.models import Permission

from core.i18n import L
from core.models import Role

from chain import exchange
from chain.models import ProcessModel



def _steps(frozen: bool):
    pack_name = L("Packing and freezing", "Pakkaus ja pakastus", "Packning och frysning", "Verpacken und Tiefkühlen") if frozen \
        else L("Packing", "Pakkaus", "Packning", "Verpackung")
    return [
        {"key": "harvest", "kind": "origin", "icon": "fa-seedling", "color": "#199e70", "stages": ["producer"],
         "biz_steps": ["commissioning"], "name": L("Harvest", "Sadonkorjuu", "Skörd", "Ernte"), "consumer_visible": True,
         "consumer_label": L("Picked", "Poimittu", "Plockad", "Gepflückt")},
        {"key": "farm_dispatch", "kind": "logistics", "icon": "fa-pallet", "color": "#199e70", "stages": ["producer"],
         "biz_steps": ["packing", "storing", "shipping"],
         "name": L("Farm pallets and dispatch", "Tilan lavat ja lähetys", "Gårdens pallar och leverans", "Hofpaletten und Versand")},
        {"key": "packing", "kind": "transform", "icon": "fa-boxes-packing", "color": "#3987e5", "stages": ["packer"],
         "name": pack_name, "consumer_visible": True,
         "consumer_label": L("Packed and frozen", "Pakattu ja pakastettu", "Packad och fryst", "Verpackt und tiefgekühlt") if frozen
         else L("Packed", "Pakattu", "Packad", "Verpackt")},
        {"key": "wholesale", "kind": "logistics", "icon": "fa-truck-fast", "color": "#d55181", "stages": ["wholesale"],
         "name": L("Frozen logistics", "Pakastelogistiikka", "Fryslogistik", "Tiefkühllogistik") if frozen
         else L("Cold logistics", "Kylmälogistiikka", "Kyllogistik", "Kühllogistik"), "consumer_visible": True,
         "consumer_label": L("Frozen transport and wholesale", "Pakastekuljetus ja tukku", "Frystransport och grossist", "Tiefkühltransport und Großhandel") if frozen
         else L("Cold transport and wholesale", "Kylmäkuljetus ja tukku", "Kyltransport och grossist", "Kühltransport und Großhandel")},
        {"key": "store", "kind": "sale", "icon": "fa-store", "color": "#c98500", "stages": ["retail"],
         "name": L("Store", "Kauppa", "Butik", "Laden"), "consumer_visible": True,
         "consumer_label": L("In the store", "Kaupassa", "I butiken", "Im Laden")},
        {"key": "consumer", "kind": "consumer", "icon": "fa-mobile-screen", "color": "#9085e9", "required": False,
         "name": L("Consumer", "Kuluttaja", "Konsument", "Verbraucher")},
    ]


def _rules():
    return [
        {"key": "origin", "rule_type": "origin", "severity": "fail",
         "params": {"required_ilmd": ["cbvmda:harvestStartDate"], "producer_stage": "producer"}},
        {"key": "gln", "rule_type": "parties_identified", "severity": "warn"},
        {"key": "mass", "rule_type": "mass_balance", "severity": "fail", "params": {"max_ratio": 1.0}},
        {"key": "chain", "rule_type": "handover", "severity": "warn"},
        {"key": "cold", "rule_type": "temperature", "severity": "warn"},
        {"key": "hash", "rule_type": "integrity", "severity": "fail"},
        {"key": "cert", "rule_type": "certification", "severity": "warn"},
        {"key": "bestbefore", "rule_type": "required_ilmd", "severity": "warn", "public": False,
         "params": {"step": "packing", "fields": ["cbvmda:bestBeforeDate"]}},
    ]


MODELS = [
    ("fresh-berries", False, ["strawberry", "raspberry", "bilberry", "cloudberry"],
     L("Fresh berries", "Tuoreet marjat", "Färska bär", "Frische Beeren"),
     L("Shared main process of fresh berries from field or forest to the store shelf.",
       "Tuoreiden marjojen yhteinen pääprosessi pellolta tai metsästä kaupan hyllylle.",
       "Gemensam huvudprocess för färska bär från fält eller skog till butikshyllan.",
       "Gemeinsamer Hauptprozess für frische Beeren vom Feld oder Wald bis ins Ladenregal.")),
    ("frozen-berries", True, ["blackcurrant"],
     L("Frozen berries", "Pakastemarjat", "Frysta bär", "Tiefkühlbeeren"),
     L("Shared main process of frozen berries: freezing at the packing house and an unbroken frozen chain.",
       "Pakastemarjojen yhteinen pääprosessi: pakastus pakkaamolla ja katkeamaton pakasteketju.",
       "Gemensam huvudprocess för frysta bär: frysning på packeriet och obruten fryskedja.",
       "Gemeinsamer Hauptprozess für Tiefkühlbeeren: Einfrieren im Packbetrieb und lückenlose Tiefkühlkette.")),
]

def ensure_models(parties: dict, items: dict):
    admin = Role.objects.filter(code="admin").select_related("group").first()
    perm = Permission.objects.filter(content_type__app_label="chain", codename="edit_main_process").first()
    if admin and perm:
        admin.group.permissions.add(perm)
    if ProcessModel.objects.exists():
        return
    chain_parties = [parties[k] for k in ("pakkaamo", "tukku", "virta", "kauppa") if k in parties]
    for code, frozen, berries, name, desc in MODELS:
        farms = [items[b]["farm"] for b in berries]
        gtins = [items[b]["consumer"].gtin for b in berries]
        participants = sorted({p.gln for p in farms + chain_parties})
        defn = {"code": code, "version": 1, "name": name, "description": desc, "items": gtins, "participants": participants,
                "steps": _steps(frozen), "rules": _rules()}
        m = ProcessModel.objects.create(code=code, version=1, status="active")
        exchange.write(m, defn)
