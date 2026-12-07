# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""GS1 Core Business Vocabulary (CBV 2.0): liiketoimintavaiheet, tilat ja tyypit.

EPCIS 2.0 JSON-LD käyttää lyhyitä sanoja ("shipping"), XML ja EPCIS 1.2 käyttävät
URN-muotoa (urn:epcglobal:cbv:bizstep:shipping) ja GS1-web-sanastot muotoa
https://ref.gs1.org/cbv/BizStep-shipping. Kaikki normalisoidaan lyhyeksi sanaksi.
"""
from django.utils.translation import gettext_lazy as _

EVENT_TYPES = {
    "ObjectEvent": _("Object event"),
    "AggregationEvent": _("Aggregation event"),
    "TransformationEvent": _("Transformation event"),
    "TransactionEvent": _("Transaction event"),
    "AssociationEvent": _("Association event"),
}

ACTIONS = {"ADD": _("Add"), "OBSERVE": _("Observe"), "DELETE": _("Delete")}

BIZ_STEPS = {
    "commissioning": _("Commissioning (harvest, creation)"),
    "inspecting": _("Inspecting"),
    "storing": _("Storing"),
    "packing": _("Packing"),
    "unpacking": _("Unpacking"),
    "loading": _("Loading"),
    "shipping": _("Shipping"),
    "transporting": _("Transporting"),
    "receiving": _("Receiving"),
    "accepting": _("Accepting"),
    "picking": _("Picking"),
    "repackaging": _("Repackaging"),
    "stocking": _("Stocking the shelf"),
    "retail_selling": _("Retail selling"),
    "destroying": _("Destroying"),
    "sampling": _("Sampling"),
    "sensor_reporting": _("Sensor reporting"),
    "creating_class_instance": _("Creating class instance"),
    "holding": _("Holding"),
    "arriving": _("Arriving"),
    "departing": _("Departing"),
    "other": _("Other"),
}

DISPOSITIONS = {
    "active": _("Active"),
    "in_progress": _("In progress"),
    "in_transit": _("In transit"),
    "conformant": _("Conformant"),
    "non_conformant": _("Non-conformant"),
    "sellable_not_accessible": _("Sellable, not accessible"),
    "sellable_accessible": _("Sellable, on the shelf"),
    "retail_sold": _("Sold to the consumer"),
    "destroyed": _("Destroyed"),
    "container_closed": _("Container closed"),
    "container_open": _("Container open"),
    "recalled": _("Recalled"),
    "expired": _("Expired"),
    "damaged": _("Damaged"),
    "unknown": _("Unknown"),
}

BIZ_TX_TYPES = {
    "po": _("Purchase order"),
    "desadv": _("Despatch advice"),
    "recadv": _("Receiving advice"),
    "inv": _("Invoice"),
    "bol": _("Bill of lading"),
    "prodorder": _("Production order"),
}


UOM = {"KGM": "kg", "GRM": "g", "H87": _("pcs"), "EA": _("pcs"), "CEL": "°C"}

# Ketjun vaiheet (kilpailun esimerkkiketju) ja niiden ulkoasu.
STAGES = [
    # värit validoitu (dataviz-validaattori, tumma pinta): vihreä, sininen, magenta, keltainen, violetti
    ("producer", _("Grower / producer"), "fa-seedling", "#199e70"),
    ("packer", _("Packing house"), "fa-boxes-packing", "#3987e5"),
    ("wholesale", _("Wholesale / logistics"), "fa-truck-fast", "#d55181"),
    ("retail", _("Retail store"), "fa-store", "#c98500"),
    ("consumer", _("Consumer"), "fa-mobile-screen", "#9085e9"),
]
STAGE_KEYS = [s[0] for s in STAGES]
STAGE_INFO = {k: {"key": k, "label": l, "icon": i, "color": c} for k, l, i, c in STAGES}

BIZSTEP_ICON = {
    "commissioning": "fa-seedling", "inspecting": "fa-magnifying-glass", "storing": "fa-warehouse",
    "packing": "fa-box", "unpacking": "fa-box-open", "shipping": "fa-truck-ramp-box",
    "receiving": "fa-dolly", "stocking": "fa-store", "retail_selling": "fa-cash-register",
    "destroying": "fa-trash-can", "transporting": "fa-truck", "sensor_reporting": "fa-temperature-half",
    "picking": "fa-hand-holding", "repackaging": "fa-rotate",
}

_PREFIXES = (
    "urn:epcglobal:cbv:bizstep:", "urn:epcglobal:cbv:disp:", "urn:epcglobal:cbv:btt:",
    "urn:epcglobal:cbv:sdt:", "https://ref.gs1.org/cbv/BizStep-", "https://ref.gs1.org/cbv/Disp-",
    "https://ref.gs1.org/cbv/BTT-", "https://ref.gs1.org/cbv/SDT-", "https://gs1.org/voc/BizStep-",
    "cbv:BizStep-", "cbv:Disp-", "cbv:BTT-", "cbv:SDT-", "gs1:BizStep-",
)


def short(term: str | None) -> str:
    if not term:
        return ""
    for p in _PREFIXES:
        if term.startswith(p):
            return term[len(p):]
    return term


def label(vocab: dict, term: str | None) -> str:
    s = short(term)
    return str(vocab.get(s, s.replace("_", " ")))


def is_standard(vocab: dict, term: str) -> bool:
    return short(term) in vocab
