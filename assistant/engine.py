# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""AI-apuri: Claude + työkalut, jotka lukevat EPCIS-tapahtumia käyttäjän oikeuksin.

Työkalut ajetaan aina kysyjän näkyvyydellä (epcis.query.visible), joten apuri ei paljasta
toisen toimijan tietoja, joita käyttäjä ei itse saisi nähdä. Kaupalliset viitteet peitetään.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging

from django.conf import settings
from django.db.models import Count, Sum
from django.utils import timezone
from django.utils.translation import get_language

from core import gs1
from core.access import parties_of, sees_all
from core.i18n import loc
from core.models import Party, TradeItem
from epcis import trace
from epcis.models import EventKey
from epcis.present import describe
from epcis.query import apply_params, mask, visible

from .models import AiSettings

log = logging.getLogger(__name__)
FALLBACK_BETA = "server-side-fallback-2026-07-01"
LANG_NAMES = {"fi": "Finnish", "en": "English", "sv": "Swedish", "de": "German"}


# ------------------------------------------------------------------ avain
def _fernet():
    from cryptography.fernet import Fernet
    k = base64.urlsafe_b64encode(hashlib.sha256(("bepcis-ai:" + settings.SECRET_KEY).encode()).digest())
    return Fernet(k)


def set_key(raw: str):
    s = AiSettings.get()
    s.key_enc = _fernet().encrypt(raw.encode()).decode() if raw else ""
    s.save()


def get_key() -> str:
    if settings.ANTHROPIC_API_KEY:
        return settings.ANTHROPIC_API_KEY
    s = AiSettings.get()
    if s.key_enc:
        try:
            return _fernet().decrypt(s.key_enc.encode()).decode()
        except Exception:  # noqa: BLE001 – SECRET_KEY vaihtunut
            return ""
    return ""


def configured() -> bool:
    return bool(get_key())


# ------------------------------------------------------------------ työkalut
TOOLS = [
    {"name": "chain_overview", "description": "Totals for the whole visible chain: events per stage and business step, harvested kg, packs produced, sold and wasted, cold chain alerts, consumer lots by verification status, recalled lots with reasons. Use first for broad questions.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "list_lots", "description": "List consumer lots (GTIN + lot) with product, producer, packing date, quantities and origin verification status (ok / warn / fail). Each lot also has a recall field (reason and date) when it has been recalled. Filter by product name, status or recalled.",
     "input_schema": {"type": "object", "properties": {
         "product": {"type": "string", "description": "Part of a product name, e.g. 'mansikka' or 'bilberry'"},
         "status": {"type": "string", "enum": ["ok", "warn", "fail"]},
         "recalled": {"type": "boolean", "description": "true = only recalled lots"},
         "limit": {"type": "integer"}}, "additionalProperties": False}},
    {"name": "trace_lot", "description": "Full process of one consumer lot: harvest lots with field, variety and producer GLN, packing (TransformationEvent), pallets and roll cages (SSCC), stores, sales, waste, consumer scans every origin verification check with its evidence, and the recall (reason, date) if the lot has been recalled.",
     "input_schema": {"type": "object", "properties": {
         "lot": {"type": "string", "description": "Consumer lot, e.g. 260711MA, or a harvest lot such as KIV-260711-3"},
         "gtin": {"type": "string", "description": "Optional GTIN; not needed when the lot is unique"}},
         "required": ["lot"], "additionalProperties": False}},
    {"name": "search_events", "description": "Search EPCIS events with EPCIS 2.0 query semantics. Returns at most 'limit' events (default 20) with time, type, business step, party, location, objects and sensor temperature.",
     "input_schema": {"type": "object", "properties": {
         "eventType": {"type": "string"}, "bizStep": {"type": "string", "description": "CBV business step, e.g. shipping, receiving, commissioning"},
         "party": {"type": "string", "description": "Part of a party name"}, "lot": {"type": "string"}, "code": {"type": "string", "description": "SSCC, GTIN, Digital Link or EPC URN"},
         "from": {"type": "string", "description": "ISO date"}, "to": {"type": "string", "description": "ISO date"},
         "disposition": {"type": "string", "description": "CBV disposition, e.g. recalled, in_transit, retail_sold"},
         "cold_alert": {"type": "boolean"}, "limit": {"type": "integer"}}, "additionalProperties": False}},
    {"name": "get_event", "description": "The full EPCIS 2.0 JSON-LD of one event by its monitor id (number), commercial references of other parties masked.",
     "input_schema": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"], "additionalProperties": False}},
    {"name": "gs1_code", "description": "Interpret a GS1 code: GTIN, GLN, SSCC, element string, EPC URN or Digital Link. Checks the check digit, converts between URN and Digital Link, and finds the product, party or location in the registry.",
     "input_schema": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"], "additionalProperties": False}},
]


def _fmt_ev(e):
    d = describe(e)
    return {"id": e.id, "time": timezone.localtime(e.event_time).strftime("%Y-%m-%d %H:%M"), "type": e.event_type,
            "action": e.action, "bizStep": e.biz_step, "disposition": e.disposition,
            "party": e.party.name if e.party else None, "stage": e.stage, "location": d["location"],
            "objects": d["objects"], "lots": d["lots"], "temp_max_c": e.summary.get("temp_max") if e.has_sensor else None,
            "cold_alert": e.temp_alert}


def _recall(lk):
    from epcis.stock import recall_of
    r = recall_of(lk)
    return {"reason": r.reason, "recalled_at": timezone.localtime(r.created).strftime("%Y-%m-%d %H:%M")} if r else None


def _lots(user):
    lots = trace.consumer_lots()
    if sees_all(user):
        return lots
    mine = set(EventKey.objects.filter(event__in=visible(user)).exclude(lot_key="").values_list("lot_key", flat=True))
    return [lk for lk in lots if lk in mine]


def run_tool(name: str, args: dict, user) -> dict:
    qs = visible(user)
    if name == "chain_overview":
        keys = EventKey.objects.filter(event__in=qs)
        st = {"ok": 0, "warn": 0, "fail": 0}
        for lk in _lots(user):
            st[trace.process(*trace.split_key(lk))["status"]] += 1
        return {
            "events": qs.count(),
            "events_by_stage": dict(qs.values_list("stage").annotate(n=Count("id"))),
            "events_by_bizstep": dict(qs.values_list("biz_step").annotate(n=Count("id"))),
            "harvested_kg": keys.filter(event__biz_step="commissioning", event__stage="producer").aggregate(s=Sum("qty"))["s"],
            "packs_produced": keys.filter(role="output", event__event_type="TransformationEvent").aggregate(s=Sum("qty"))["s"],
            "packs_sold": keys.filter(event__biz_step="retail_selling").aggregate(s=Sum("qty"))["s"],
            "packs_wasted": keys.filter(event__biz_step="destroying").aggregate(s=Sum("qty"))["s"],
            "cold_chain_alert_events": qs.filter(temp_alert=True).count(),
            "consumer_lots_by_status": st,
            "recalled_lots": [{"gtin": lk.split("|")[0], "lot": lk.split("|")[1], **_recall(lk)} for lk in _lots(user) if _recall(lk)],
            "first_event": str(qs.order_by("event_time").values_list("event_time", flat=True).first()),
            "last_event": str(qs.order_by("-event_time").values_list("event_time", flat=True).first()),
            "viewer_scope": "whole chain" if sees_all(user) else "parties " + (", ".join(p.name for p in parties_of(user)) or "-"),
        }
    if name == "list_lots":
        out = []
        prod = (args.get("product") or "").lower()
        for lk in _lots(user):
            d = trace.process(*trace.split_key(lk))
            names = " ".join(d["item"].name.values()).lower() if d["item"] else ""
            if prod and prod not in names and prod not in (d["item"].berry if d["item"] else ""):
                continue
            if args.get("status") and d["status"] != args["status"]:
                continue
            if args.get("recalled") and not _recall(lk):
                continue
            out.append({"gtin": d["gtin"], "lot": d["lot"], "product": d["item"].label if d["item"] else None,
                        "producers": [p.name for p in d["producers"]], "packed": str(d["packed_at"])[:16],
                        "packs": d["flow"]["packer"]["units"], "sold": d["flow"]["retail"]["sold"], "status": d["status"], "recall": _recall(lk),
                        "issues": [f"{c['label']}: {c['detail']}" for c in d["checks"] if c["status"] in ("warn", "fail")]})
        return {"count": len(out), "lots": out[: int(args.get("limit") or 40)]}
    if name == "trace_lot":
        lot = (args.get("lot") or "").strip()
        lots = _lots(user)
        cand = [lk for lk in lots if lk.split("|")[1] == lot and (not args.get("gtin") or lk.startswith(gs1.gtin14(args["gtin"])))]
        if not cand:  # sadonkorjuuerä -> kuluttajaerät
            hk = EventKey.objects.filter(lot_key__endswith="|" + lot).values_list("lot_key", flat=True).first()
            if hk:
                outs = EventKey.objects.filter(event__in=EventKey.objects.filter(lot_key=hk, role="input").values("event_id"), role="output")
                cand = [o.lot_key for o in outs if o.lot_key in lots]
        if not cand:
            return {"error": f"lot {lot} not found or not visible to this user"}
        d = trace.process(*trace.split_key(cand[0]))
        return {
            "gtin": d["gtin"], "lot": d["lot"], "product": d["item"].label if d["item"] else None, "status": d["status"],
            "recall": _recall(cand[0]),
            "best_before": d["best_before"], "packed_at": str(d["packed_at"]), "also_packed_from_same_harvest": cand[1:],
            "harvests": [{"harvest_lot": h["lot"], "producer": h["party"].name if h["party"] else None,
                          "producer_gln": h["party"].gln if h["party"] else None, "field": h["field"],
                          "variety": h["ilmd"].get("bg:variety"), "parcel": h["ilmd"].get("bg:fieldParcelID"),
                          "harvested": str(h["event"].event_time)[:16], "harvested_kg": h["kg"], "used_kg": h["used"]} for h in d["harvests"]],
            "packaging_flow": d["flow"], "pallets_and_roll_cages": [{"sscc": c["sscc"], "stage": c["stage"], "cases": c["cases"],
                                                                      "mixed_with_other_lots": c["mixed"]} for c in d["containers"]],
            "stores": [{"store": s["name"], "stocked": s["stocked"], "sold": s["sold"], "waste": s["waste"]} for s in d["stores"]],
            "verification": [{"check": c["label"], "status": c["status"], "evidence": c["detail"]} for c in d["checks"]],
            "process_model": {"name": loc(d["model"]["name"]), "version": d["model"]["version"], "status": d["model"]["status"],
                              "steps": [{"step": st["label"], "events": st["n"], "state": st["state"]} for st in d["steps"]]},
            "events": len(d["events"]), "process_url": f"/epcis/process/{d['gtin']}/{d['lot']}/",
            "consumer_url": f"{settings.PUBLIC_URL}/01/{d['gtin']}/10/{d['lot']}",
        }
    if name == "search_events":
        params = {}
        if args.get("eventType"):
            params["eventType"] = args["eventType"]
        if args.get("bizStep"):
            params["EQ_bizStep"] = args["bizStep"]
        if args.get("lot"):
            params["lot"] = args["lot"]
        if args.get("code"):
            params["q"] = args["code"]
        if args.get("disposition"):
            params["EQ_disposition"] = args["disposition"]
        if args.get("cold_alert"):
            params["alert"] = "1"
        for a, p in (("from", "GE_eventTime"), ("to", "LT_eventTime")):
            if args.get(a):
                params[p] = args[a]
        if args.get("party"):
            p = Party.objects.filter(name__icontains=args["party"]).first()
            if p:
                params["party"] = str(p.id)
        res, errors = apply_params(qs, params)
        res = res.select_related("party").order_by("-event_time")
        n = res.count()
        return {"count": n, "errors": errors, "events": [_fmt_ev(e) for e in res[: min(int(args.get("limit") or 20), 60)]]}
    if name == "get_event":
        e = qs.filter(id=args.get("id")).first()
        return {"event": mask(e, user)} if e else {"error": "not found or not visible"}
    if name == "gs1_code":
        code = (args.get("code") or "").strip()
        uri = gs1.normalize(code) if code.startswith(("http", "urn")) else None
        ai = gs1.parse_dl(uri) if uri else gs1.parse_scan(code)
        out = {"application_identifiers": ai, "check": {}}
        for k, ln in (("00", 18), ("01", 14), ("414", 13), ("417", 13)):
            if k in ai:
                out["check"][k] = gs1.valid(gs1.gtin14(ai[k]) if k == "01" else ai[k], ln)
        if "01" in ai:
            it = TradeItem.objects.filter(gtin=gs1.gtin14(ai["01"])).first()
            out["product"] = {"name": it.label, "level": it.level, "owner": it.owner.name, "contains": it.contains_qty} if it else None
            out["digital_link"] = gs1.dl_lgtin(ai["01"], ai["10"]) if "10" in ai else gs1.dl_gtin(ai["01"])
            out["epc_urn"] = gs1.dl_to_urn(out["digital_link"])
        if "00" in ai:
            out["digital_link"] = gs1.dl_sscc(ai["00"])
            out["epc_urn"] = gs1.dl_to_urn(out["digital_link"])
            out["events"] = [_fmt_ev(e) for e in qs.filter(keys__key=out["digital_link"]).order_by("event_time")[:12]]
        g = ai.get("414") or ai.get("417")
        if g:
            p = Party.objects.filter(gln=g).first()
            out["party"] = p.name if p else None
        return out
    return {"error": f"unknown tool {name}"}


SYSTEM = """You are the AI assistant of Bluupick, a portal where every party of a Finnish berry supply chain
(grower/producer -> packing house -> wholesale/logistics -> retail store -> consumer) records its steps as GS1 EPCIS 2.0 events.
You are an expert in GS1 standards: GLN (parties AI 417 and locations AI 414 + extension 254), GTIN, lot (AI 10), SSCC (AI 00),
GS1 Digital Link, EPCIS 2.0 event types (ObjectEvent, AggregationEvent, TransformationEvent), CBV 2.0 business steps and dispositions,
ILMD lot master data and sensor data. You help growers, packers, logistics, stores, authorities and technology providers.

Rules:
- Answer in {lang}. Be concise and concrete; use short paragraphs, bullet lists or a small markdown table when it helps.
- Use the tools for every fact about the data. Never invent lots, quantities, parties or codes.
- Name identifiers (lot, GTIN, SSCC, GLN) exactly as the tools return them, and link a lot as [lot](process_url) when you have the url.
- The tools only return what this user is allowed to see. If something is not visible, say so; do not guess.
- Packaging changes along the chain: bulk kg in harvest crates -> farm pallet SSCC -> consumer packs (GTIN + lot) -> cases (case GTIN, same lot)
  -> pallet SSCC -> mixed roll cages per store (new SSCC) -> shelf -> sold or wasted. Explain it in plain language when relevant.
- Each product follows a process model (its parties and products, the steps, their order and the checks); state "pending" means the step
  has no records yet, which is not a deviation. Internal processes of a party are private and not shown to you.
- Event times are the moment a party recorded the step, not when it physically happened, and parties may record later than
  the next party in the chain. Never draw conclusions about durations, delays or order from event times; the chain is built from the identifiers.
- A recall is an ObjectEvent OBSERVE with bizStep holding and disposition recalled; the reason is in bg:recallReason. A recalled lot
  (and any pallet that contains it) can no longer be recorded anywhere in the chain, and its berry passport shows the reason as a warning.
  For questions about recalls use chain_overview (recalled_lots), list_lots (recalled=true) or search_events (disposition=recalled).
The user is {who}. Current page: {page}."""


def ask(user, question: str, history: list[dict], page: str = "") -> dict:
    import anthropic
    key = get_key()
    if not key:
        return {"ok": False, "error": "no_key"}
    s = AiSettings.get()
    lang = LANG_NAMES.get((get_language() or "fi")[:2], "Finnish")
    ps = parties_of(user)
    who = f"{user.get_full_name() or user.username}" + (", working for " + "; ".join(f"{p.name} ({p.stage}, GLN {p.gln})" for p in ps)
                                                         if ps else ", administrator who sees the whole chain")
    system = SYSTEM.replace("{lang}", lang).replace("{who}", who).replace("{page}", page or "-")
    messages = []
    for h in history[-8:]:
        if h.get("role") in ("user", "assistant") and h.get("text"):
            messages.append({"role": h["role"], "content": h["text"][:6000]})
    messages.append({"role": "user", "content": question[:4000]})
    client = anthropic.Anthropic(api_key=key, timeout=120.0, max_retries=2)
    used = []
    for _i in range(8):
        try:
            resp = client.beta.messages.create(
                model=s.model or settings.AI_MODEL, max_tokens=16000, system=system, tools=TOOLS, messages=messages,
                output_config={"effort": s.effort or "medium"}, betas=[FALLBACK_BETA], fallbacks="default")
        except anthropic.AuthenticationError:
            return {"ok": False, "error": "auth"}
        except anthropic.RateLimitError:
            return {"ok": False, "error": "rate"}
        except anthropic.APIStatusError as e:
            log.warning("AI error %s", e)
            return {"ok": False, "error": f"api {e.status_code}"}
        except anthropic.APIConnectionError:
            return {"ok": False, "error": "connection"}
        if resp.stop_reason == "refusal":
            return {"ok": False, "error": "refusal"}
        if resp.stop_reason != "tool_use":
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            return {"ok": True, "answer": text, "tools": used}
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for b in resp.content:
            if b.type != "tool_use":
                continue
            used.append(b.name)
            try:
                out = run_tool(b.name, dict(b.input or {}), user)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, ensure_ascii=False, default=str)[:60000]})
            except Exception as ex:  # noqa: BLE001 – työkaluvirhe palautetaan mallille
                log.exception("tool %s", b.name)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": f"error: {ex}", "is_error": True})
        messages.append({"role": "user", "content": results})
    return {"ok": True, "answer": "…", "tools": used}
