#!/usr/bin/env python3
# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Synteettiset esimerkkiaineistot docs/examples/-kansioon (EPCIS 2.0 JSON-LD ja XML).

Ajaa testiaineiston (testdata/) väliaikaiseen testikantaan, poimii kolmen kuluttajaerän koko ketjun ja kirjoittaa
sen EPCIS-dokumentteina. Sovelluksen omaan kantaan ei kosketa.

Käyttö: python3 tools/make_examples.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "examples"
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bepcis.settings")
os.environ.setdefault("BEPCIS_DATA", tempfile.mkdtemp(prefix="bepcis-examples-"))

# (tiedoston nimi, kuluttajatuotteen GTIN tai marja, erä, odotettu tila, kuvaus)
EXAMPLES = [
    ("01_mansikka_ketju", "strawberry", None, "ok",
     "Mansikkaerän koko ketju: sadonkorjuu, pakkaus, lavat, tukku, kauppa ja myynti. Kaikki tarkistukset läpi."),
    ("02_kylmaketju_poikkeama", "6430100001012", "260813MA", "warn",
     "Kuljetuksen anturi raportoi 11,8 °C (raja tuoreelle 8 °C): kylmäketju antaa tilan Huomio."),
    ("03_massatase_poikkeama", "6430100001036", "260820MU", "fail",
     "Sadonkorjuuerästä pakattiin 214 kg, vaikka korjattiin 182 kg: massatase antaa tilan Ei todennettu."),
]


def main():
    import django
    django.setup()
    from django.test.runner import DiscoverRunner
    from django.test.utils import setup_test_environment, teardown_test_environment

    setup_test_environment()
    runner = DiscoverRunner(verbosity=0)
    old = runner.setup_databases()
    try:
        import testdata
        from core import gs1
        from epcis import trace
        from epcis.capture import document
        from epcis.xmlio import document_xml

        testdata.load()
        OUT.mkdir(parents=True, exist_ok=True)
        index = []
        for name, gtin, lot, expected, text in EXAMPLES:
            if not gtin.isdigit():
                from core.models import TradeItem
                gtin = TradeItem.objects.get(berry=gtin, level="consumer").gtin
            g14 = gs1.gtin14(gtin)
            if lot is None:   # ensimmäinen kokonaan todennettu erä
                lot = next(trace.split_key(lk)[1] for lk in trace.consumer_lots()
                           if lk.startswith(g14 + "|") and trace.process(*trace.split_key(lk))["status"] == "ok")
            d = trace.process(g14, lot)
            if d["status"] != expected:
                raise SystemExit(f"{name}: tila {d['status']}, odotettiin {expected}")
            docs = [e.doc for e in sorted(d["events"], key=lambda e: (e.event_time, e.id))]
            jdoc = document(docs)
            (OUT / f"{name}.jsonld").write_text(json.dumps(jdoc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            (OUT / f"{name}.xml").write_text(document_xml(docs), encoding="utf-8")
            types = {}
            for e in docs:
                types[e["type"]] = types.get(e["type"], 0) + 1
            index.append({"file": name, "gtin": g14, "lot": lot, "status": d["status"], "events": len(docs),
                          "types": types, "description": text,
                          "checks": {c["rule_type"]: c["status"] for c in d["checks"]}})
            print(f"{name}: {g14} erä {lot}, {len(docs)} tapahtumaa, tila {d['status']}")
        (OUT / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    finally:
        runner.teardown_databases(old)
        teardown_test_environment()


if __name__ == "__main__":
    main()
