# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Automaattitestien aineisto: keksitty marjaketju (toimijat, tuotteet, roolit, käyttäjät, näytöt, mallit, kauden tapahtumat).

Sovellus ei tuo tätä pakettia eikä luo aineistoa käynnistyksessä: järjestelmä alkaa aina tyhjänä (bepcis_init luo vain
pääkäyttäjäroolin ja -tunnuksen). Testit kutsuvat testdata.load().
"""


def load(events: bool = True):
    from core import setup
    from . import master, models, passports, season
    master.ensure_roles()
    setup.ensure_admin_role()
    parties, locs, items = master.build_master()
    master.ensure_users(parties, locs)
    master.ensure_screens()
    passports.ensure_passports(items)
    models.ensure_models(parties, items)
    if events:
        season.run()
