# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Mobiilinäytön sidonta prosessimallin vaiheeseen.

Sidotun näytön tapahtuman pohja (tapahtumatyyppi, action, bizStep, disposition) tulee aina vaiheesta, joten
mallin muutos näkyy näytössä heti. Vaiheesta tulevat myös kirjaava toimija (näyttö näkyy vain sen käyttäjille),
prosessin tuotteet ja vastaanottaja (mallin seuraavan vaiheen toimija). Vaiheen tarkistusten vaatimat
erätiedot (ILMD) näkyvät rakentajassa, ja puuttuville ehdotetaan kenttiä.
"""
from __future__ import annotations

from chain.models import ProcessModel
from epcis import examples

# mitkä erätiedot (tai tapahtuman bg:-kentät) kukin kenttätyyppi kirjoittaa
WRITES = {
    "harvest": {"cbvmda:harvestStartDate", "cbvmda:harvestEndDate", "cbvmda:countryOfOrigin", "cbvmda:farmList",
                "bg:fieldName", "bg:fieldParcelID", "bg:variety"},
    "best_before": {"cbvmda:bestBeforeDate"},
    "quality": {"bg:brix", "bg:qualityClass"},
    "crates": {"bg:crateCount"},
}
# muunnos kopioi alkuperätiedot syöte-eristä ja lisää parasta ennen- ja pakkauspäivän
TRANSFORM_WRITES = {"cbvmda:countryOfOrigin", "cbvmda:farmList", "cbvmda:harvestStartDate", "cbvmda:harvestEndDate",
                    "cbvmda:bestBeforeDate", "bg:packingDate", "bg:originLots"}


def linked(screen):
    """(malli, vaihe) käytössä olevasta mallista; (None, None), jos näyttöä ei ole sidottu tai vaihe on poistunut."""
    if not screen.model_code or not screen.step_key:
        return None, None
    m = ProcessModel.objects.filter(code=screen.model_code, status="active").prefetch_related("steps", "items").first()
    st = m.steps.filter(key=screen.step_key).first() if m else None
    return (m, st) if st else (None, None)


def shape(screen) -> dict:
    """Tapahtuman pohja: sidotulla näytöllä vaiheesta, muuten näytön omista asetuksista."""
    m, st = linked(screen)
    if st:
        return examples.step_shape(st)
    return {"event_type": screen.event_type, "action": screen.action, "biz_step": screen.biz_step, "disposition": screen.disposition}


def required_ilmd(model, step) -> list[str]:
    """Vaiheen tarkistusten vaatimat erätietokentät (Pakollinen erätieto -tarkistus vaiheelle, alkuperävaiheessa
    Alkuperätapahtuma-tarkistuksen kentät)."""
    from chain import rules as R
    out = []
    for r in model.rules.all():
        rt = R.RULES.get(r.rule_type)
        if not rt:
            continue
        params = {p.name: p.default for p in rt.params}
        params.update({k: v for k, v in (r.params or {}).items() if v not in (None, "")})
        if r.rule_type == "required_ilmd" and params.get("step") in ("", None, step.key):
            out += params.get("fields") or []
        elif r.rule_type == "origin" and step.kind == "origin":
            out += params.get("required_ilmd") or []
    return list(dict.fromkeys(out))


def covered(fields: list, shp: dict) -> set:
    """Erätiedot, jotka näytön kentät kirjoittavat."""
    out = set(TRANSFORM_WRITES) if shp.get("event_type") == "TransformationEvent" else set()
    for f in fields:
        out |= WRITES.get(f.get("type"), set())
        if f.get("type") == "lot_data" and f.get("key"):
            out.add(f["key"])
    return out


def suggested(model, step) -> list[dict]:
    """Vaiheen tapahtumaan sopivat kentät (tyyppi + asetukset); rakentaja lisää puuttuvat."""
    shp = examples.step_shape(step)
    biz, et = shp["biz_step"], shp["event_type"]
    out = []
    if et == "TransformationEvent":
        out += [{"type": "input_lots"}, {"type": "product_qty", "target": "outputQuantityList", "lot_mode": "auto"},
                {"type": "best_before"}]
    elif et == "AggregationEvent":
        out += [{"type": "new_sscc"}, {"type": "product_qty", "target": "childQuantityList", "lot_mode": "stock"}]
    elif biz in ("shipping", "loading"):
        out += [{"type": "scan_sscc", "source": "mine"}, {"type": "destination"}]
    elif biz in ("receiving", "unloading", "arriving"):
        out += [{"type": "scan_sscc", "source": "incoming"}]
    elif biz == "commissioning":
        out += [{"type": "product_qty", "lot_mode": "auto"}]
        if step.kind == "origin":
            out += [{"type": "harvest"}, {"type": "pack_into", "required": False}]   # sato voidaan pakata heti kuluttajapakkauksiin (valinnainen)
    else:
        out += [{"type": "product_qty", "lot_mode": "stock"}]
    if et == "TransactionEvent":
        out += [{"type": "biz_tx", "tx_type": "po"}]
    have = covered(out, shp)
    out += [{"type": "lot_data", "key": k} for k in required_ilmd(model, step) if k not in have]
    return out


def choices() -> list[dict]:
    """Rakentajan vaihevalinta: käytössä olevien mallien vaiheet (ei kuluttajavaihetta)."""
    from core.models import Party
    names = dict(Party.objects.values_list("gln", "name"))
    out = []
    for m in ProcessModel.objects.filter(status="active").prefetch_related("steps", "rules").order_by("code"):
        for st in m.steps.all():
            if st.kind == "consumer":
                continue
            shp = examples.step_shape(st)
            out.append({"value": f"{m.code}/{st.key}", "model": m.label, "step": st.label, "icon": st.icon, "color": st.color,
                        "party": names.get(st.party, ""), **shp, "required": required_ilmd(m, st),
                        "suggested": suggested(m, st)})
    return out


def visible_to(screen, parties) -> bool:
    """Sidottu näyttö näkyy käyttäjälle, jonka toimijoihin vaiheen toimija kuuluu (vaihe ilman toimijaa: prosessin
    osallisille). parties = käyttäjän toimijat (tai yksi toimija)."""
    m, st = linked(screen)
    if not screen.model_code:
        return True
    if parties is None:
        return False
    glns = {p.gln for p in (parties if isinstance(parties, (list, tuple, set)) else [parties]) if p is not None}
    if not st or not glns:
        return False
    return st.party in glns if st.party else bool(glns & set(m.participants or []))


def party_for(screen, user):
    """Kirjaava toimija: sidotulla näytöllä vaiheen toimija, jos käyttäjä kuuluu siihen (yhdellä roolilla voi olla
    eri toimijoiden vaiheita, esim. tukku ja terminaali), muuten käyttäjän nykyinen toimija."""
    m, st = linked(screen)
    if st and st.party:
        p = next((x for x in mobile_parties(user) if x.gln == st.party), None)
        if p is not None:
            return p
    return getattr(getattr(user, "profile", None), "party", None)


def mobile_parties(user) -> list:
    """Toimijat, joiden nimissä käyttäjä saa kirjata mobiilissa: pääkäyttäjä kaikki aktiiviset, muut omat toimijansa."""
    from core.access import parties_of
    from core.models import Party
    if getattr(user, "is_superuser", False):
        cached = getattr(user, "_m_parties", None)
        if cached is None:
            cached = list(Party.objects.filter(active=True).exclude(stage__in=["authority", "network", "consumer"]))
            user._m_parties = cached
        return cached
    return parties_of(user)
