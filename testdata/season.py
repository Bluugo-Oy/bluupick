# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Testiaineisto: marjakauden 2026 EPCIS-simulaatio (vain automaattitestien käyttöön): viljelijä -> pakkaamo -> tukku/logistiikka -> kauppa -> kuluttaja.

Jokainen vaihe tuottaa standardin mukaiset EPCIS 2.0 -tapahtumat, ja pakkaustaso vaihtuu ketjussa:
  tila:      irtomarja kg keräilylaatikoissa -> tilan lava (SSCC)
  pakkaamo:  lava puretaan -> TransformationEvent: kg -> kuluttajapakkaukset (GTIN + erä + parasta ennen)
             -> laatikot (ltk-GTIN, sama erä) -> pakkaamon lava (SSCC)
  tukku:     lava puretaan -> kauppakohtaiset sekarullakot (uusi SSCC, monta erää)
  kauppa:    rullakko puretaan -> hylly (kuluttajapakkaukset) -> myynti / hävikki
  kuluttaja: GS1 Digital Link -skannaus (ei EPCIS-tapahtuma, tallennetaan erikseen)
Tapahtumat syötetään samaan vastaanottoon kuin rajapinnasta tulevat sanomat.

Tarinaan on rakennettu kaksi poikkeamaa, jotka todentaminen löytää:
  * 14.8. tukun kuljetus Hervantaan: lämpötila kävi 11,8 °C:ssa (kylmäketju: huomio)
  * 19.8. metsämustikkaerä: pakattu enemmän kuin korjattu (massatase: ei todennettu)
"""
from __future__ import annotations

import math
import random
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone as dtz

from core import gs1

from epcis.capture import CONTEXT, capture, clear_cache

TZ = dtz(timedelta(hours=3))
NOW = datetime(2026, 10, 9, 7, 0, tzinfo=TZ)
SEASONS = {
    "strawberry": (date(2026, 6, 29), date(2026, 8, 14), (2, 3), "MA"),
    "raspberry": (date(2026, 7, 20), date(2026, 9, 5), (3, 4), "VA"),
    "bilberry": (date(2026, 7, 27), date(2026, 9, 10), (3, 3), "MU"),
    "cloudberry": (date(2026, 7, 22), date(2026, 8, 8), (3, 4), "LA"),
    "blackcurrant": (date(2026, 7, 28), date(2026, 8, 19), (5, 6), "HE"),
}
HARVEST_KG = {"strawberry": (150, 260), "raspberry": (60, 110), "bilberry": (150, 260), "cloudberry": (30, 60),
              "blackcurrant": (620, 880)}
CASES_PER_PALLET = {"strawberry": 100, "raspberry": 140, "bilberry": 140, "cloudberry": 160, "blackcurrant": 80}
FARM_PALLET_KG = 420
# tilalta pakkaamolle: lähtö, matka-aika h, kuljettaako Virta (anturitieto)
FARM_TRIP = {"kivela": ((16, 30), 0.5, False), "hiekkaharju": ((18, 0), 4.0, False), "kainuu": ((19, 0), 3.8, False),
             "lappi": ((18, 0), 9.5, True), "mynamaki": ((16, 0), 6.0, True)}
STORE_TRIP = {"st-kallio": 1.0, "st-hervanta": 2.6, "st-puijo": 5.0}
ANOMALY_LOT = (date(2026, 8, 19), "bilberry")
EXCURSION = (date(2026, 8, 14), "st-hervanta")


def at(d: date, h: int, m: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)


def ts(dt: datetime) -> str:
    return dt.astimezone(TZ).isoformat(timespec="milliseconds")


class Sim:
    def __init__(self, parties, locs, items, seed=2026):
        self.r = random.Random(seed)
        self.P, self.LO, self.I = parties, locs, items
        self.events = []
        self.scans = []
        self.serial = defaultdict(lambda: 1000)
        self.doc_no = defaultdict(lambda: 100)

    # ---------------------------------------------------------- perusrakenteet
    def sscc(self, pk):
        self.serial[pk] += 1
        p = self.P[pk]
        return gs1.dl_sscc(gs1.sscc(p.gcp, self.serial[pk], "3"))

    def bt(self, pk, kind, prefix):
        self.doc_no[(pk, kind)] += 1
        return {"type": kind, "bizTransaction": f"urn:epcglobal:cbv:bt:{self.P[pk].gln}:{prefix}-26{self.doc_no[(pk, kind)]:04d}"}

    def uri(self, lk):
        return self.LO[lk].uri

    def emit(self, t: datetime, ev: dict, delay_min=(1, 12)):
        if t > NOW:
            return None
        ev = {"type": ev.pop("type"), "eventTime": ts(t), "eventTimeZoneOffset": "+03:00",
              "recordTime": ts(t + timedelta(minutes=self.r.randint(*delay_min))), **ev}
        self.events.append(ev)
        return ev

    def sensor(self, start, end, mean, spread, device, extra_max=None):
        mn = round(mean - spread * self.r.uniform(0.6, 1.0), 1)
        mx = round(extra_max if extra_max is not None else mean + spread * self.r.uniform(0.6, 1.0), 1)
        return [{"sensorMetadata": {"startTime": ts(start), "endTime": ts(end), "deviceID": device},
                 "sensorReport": [{"type": "gs1:Temperature", "minValue": mn, "maxValue": mx,
                                   "meanValue": round(mean, 1), "uom": "CEL"}]}]

    def point(self, t, value, device):
        return [{"sensorMetadata": {"time": ts(t), "deviceID": device},
                 "sensorReport": [{"type": "gs1:Temperature", "value": round(value, 1), "uom": "CEL"}]}]

    def sd(self, src_pk, src_lk, dst_pk, dst_lk):
        return {"sourceList": [{"type": "owning_party", "source": self.P[src_pk].pgln},
                               {"type": "location", "source": self.uri(src_lk)}],
                "destinationList": [{"type": "owning_party", "destination": self.P[dst_pk].pgln},
                                    {"type": "location", "destination": self.uri(dst_lk)}]}

    # ---------------------------------------------------------- sadonkorjuu
    def schedule(self):
        days = defaultdict(list)
        for berry, (start, end, (a, b), _code) in SEASONS.items():
            d = start
            while d <= end:
                days[d].append(berry)
                d += timedelta(days=self.r.randint(a, b))
        # tarinan poikkeamat tarvitsevat sadonkorjuun tiettyinä päivinä
        for d, berry in ((ANOMALY_LOT[0], ANOMALY_LOT[1]), (EXCURSION[0] - timedelta(days=1), "strawberry")):
            if berry not in days[d]:
                days[d].append(berry)
        return days

    def harvest(self, d: date, berry: str):
        it = self.I[berry]
        farm = it["farm"]
        fk = next(k for k, p in self.P.items() if p.id == farm.id)
        fields = [lo for k, lo in self.LO.items() if lo.party_id == farm.id and lo.kind in ("field", "forest")]
        wild = fields[0].kind == "forest"
        n_lots = 2 if berry == "strawberry" else 1
        chosen = self.r.sample(fields, k=min(n_lots, len(fields)))
        lots = []
        base = "farm" if not wild else "station"
        home = next(k for k, lo in self.LO.items() if lo.party_id == farm.id and lo.kind in ("farm", "buying"))
        for i, field in enumerate(chosen):
            kg = self.r.randint(*HARVEST_KG[berry])
            if (d, berry) == ANOMALY_LOT:
                kg = 182
            crates = math.ceil(kg / it["crate"])
            lot = f"{fk[:3].upper()}-{d:%y%m%d}-{field.ext or i + 1}"
            cls = gs1.dl_lgtin(it["bulk"].gtin, lot)
            t_end = at(d, 13 if not wild else 16, self.r.randint(0, 50))
            ilmd = {
                "cbvmda:harvestStartDate": d.isoformat(), "cbvmda:harvestEndDate": d.isoformat(),
                "cbvmda:countryOfOrigin": "FI",
                "cbvmda:farmList": [{"cbvmda:farmID": farm.gln, "cbvmda:farmIDType": "GLN"}],
                "bg:fieldName": field.name.get("fi"), "bg:fieldParcelID": field.attrs.get("parcel"),
                "bg:variety": field.attrs.get("variety"), "bg:crateCount": crates,
                "bg:cultivation": "wild" if wild else ("tunnel" if berry == "raspberry" else "open_field"),
                "bg:pickers": self.r.randint(6, 18) if not wild else self.r.randint(14, 40),
            }
            if wild:
                ilmd["bg:pickingArea"] = field.name.get("fi")
            self.emit(t_end, {"type": "ObjectEvent", "action": "ADD", "bizStep": "commissioning", "disposition": "active",
                              "readPoint": {"id": field.uri}, "bizLocation": {"id": self.uri(home)},
                              "quantityList": [{"epcClass": cls, "quantity": kg, "uom": "KGM"}], "ilmd": ilmd})
            # jäähdytys tilalla
            t_cool = t_end + timedelta(minutes=50)
            self.emit(t_cool, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "storing", "disposition": "active",
                               "readPoint": {"id": self.uri(home)}, "bizLocation": {"id": self.uri(home)},
                               "quantityList": [{"epcClass": cls, "quantity": kg, "uom": "KGM"}],
                               "sensorElementList": self.sensor(t_cool, t_cool + timedelta(hours=2), self.r.uniform(3.2, 4.8), 1.0,
                                                                f"urn:epc:id:giai:{farm.gcp}.COOL-1")})
            lots.append({"berry": berry, "lot": lot, "cls": cls, "kg": kg, "day": d, "farm": fk, "home": home, "t": t_end,
                         "field": field})
        # tilan lavat ja lähetys
        pallets = []
        for h in lots:
            left = h["kg"]
            while left > 0:
                q = min(left, FARM_PALLET_KG)
                left -= q
                s = self.sscc(fk)
                pallets.append(s)
                self.emit(h["t"] + timedelta(hours=2, minutes=self.r.randint(0, 20)),
                          {"type": "AggregationEvent", "parentID": s, "action": "ADD", "bizStep": "packing",
                           "disposition": "in_progress", "readPoint": {"id": self.uri(home)}, "bizLocation": {"id": self.uri(home)},
                           "childQuantityList": [{"epcClass": h["cls"], "quantity": q, "uom": "KGM"}]})
        (hh, mm), hours, carrier = FARM_TRIP[fk]
        t_ship = at(d, hh, mm)
        po = self.bt("pakkaamo", "po", "PO")
        da = self.bt(fk, "desadv", "DA")
        self.emit(t_ship, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "shipping", "disposition": "in_transit",
                           "epcList": pallets, "readPoint": {"id": self.uri(home)}, "bizLocation": {"id": self.uri(home)},
                           "bizTransactionList": [po, da], **self.sd(fk, home, "pakkaamo", "pak-dock")})
        t_arr = t_ship + timedelta(hours=hours)
        if carrier:
            self.emit(t_ship + timedelta(minutes=15), {
                "type": "ObjectEvent", "action": "OBSERVE", "bizStep": "transporting", "disposition": "in_transit",
                "epcList": pallets, "readPoint": {"id": self.uri("virta-t1")},
                "sensorElementList": self.sensor(t_ship, t_arr, self.r.uniform(3.0, 4.2), 0.9, f"urn:epc:id:giai:{self.P['virta'].gcp}.RKV512")})
        return lots, pallets, t_arr, [po, da], fk

    # ---------------------------------------------------------- pakkaamo
    def packer_receive(self, pallets, t_arr, bts, fk, home):
        self.emit(t_arr + timedelta(minutes=10), {
            "type": "ObjectEvent", "action": "OBSERVE", "bizStep": "receiving", "disposition": "in_progress",
            "epcList": pallets, "readPoint": {"id": self.uri("pak-dock")}, "bizLocation": {"id": self.uri("pak-dock")},
            "bizTransactionList": bts, **self.sd(fk, home, "pakkaamo", "pak-dock"),
            "sensorElementList": self.point(t_arr + timedelta(minutes=10), self.r.uniform(3.8, 6.4),
                                            f"urn:epc:id:giai:{self.P['pakkaamo'].gcp}.PROBE-2")})
        for s in pallets:
            self.emit(t_arr + timedelta(minutes=40 + self.r.randint(0, 15)), {
                "type": "AggregationEvent", "parentID": s, "action": "DELETE", "bizStep": "unpacking",
                "disposition": "in_progress", "readPoint": {"id": self.uri("pak-dock")}, "bizLocation": {"id": self.uri("pak-dock")}})

    def packer_inspect(self, h, t):
        brix = {"strawberry": (7.5, 10.5), "raspberry": (9.0, 12.0), "bilberry": (10.0, 13.5), "cloudberry": (8.0, 11.0),
                "blackcurrant": (13.0, 17.0)}[h["berry"]]
        self.emit(t, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "inspecting", "disposition": "conformant",
                      "readPoint": {"id": self.uri("pak-dock")}, "bizLocation": {"id": self.uri("pak-dock")},
                      "quantityList": [{"epcClass": h["cls"], "quantity": h["kg"], "uom": "KGM"}],
                      "bg:brix": round(self.r.uniform(*brix), 1), "bg:qualityClass": self.r.choice(["Extra", "I", "I"]),
                      "bg:sampleSizeKg": 2})

    def pack(self, d: date, berry: str, lots, t: datetime):
        it = self.I[berry]
        code = SEASONS[berry][3]
        lot = f"{d:%y%m%d}{code}"
        net, per_case = it["net"], it["per_case"]
        in_kg = sum(h["kg"] for h in lots)
        yld = self.r.uniform(0.94, 0.97) if berry != "blackcurrant" else self.r.uniform(0.965, 0.98)
        inputs = [{"epcClass": h["cls"], "quantity": h["kg"], "uom": "KGM"} for h in lots]
        if (lots[0]["day"], berry) == ANOMALY_LOT:
            # poikkeama: erään sekoitettu tuntematonta marjaa – pakattu määrä ylittää korjatun
            inputs = [{"epcClass": lots[0]["cls"], "quantity": 214, "uom": "KGM"}]
            in_kg = 236
        cases = int(in_kg * yld * 1000 / net / per_case)
        units = cases * per_case
        cons = gs1.dl_lgtin(it["consumer"].gtin, lot)
        bb = (t + timedelta(days=it["shelf"])).date()
        frozen = it["temp"] == "frozen"
        ilmd = {"cbvmda:countryOfOrigin": "FI",
                "cbvmda:farmList": [{"cbvmda:farmID": it["farm"].gln, "cbvmda:farmIDType": "GLN"}],
                "cbvmda:harvestStartDate": min(h["day"] for h in lots).isoformat(),
                "cbvmda:harvestEndDate": max(h["day"] for h in lots).isoformat(),
                "cbvmda:bestBeforeDate": bb.isoformat(), "bg:packingDate": t.date().isoformat(),
                "bg:originLots": [h["lot"] for h in lots], "bg:netContentGrams": net}
        if frozen:
            ilmd["bg:process"] = "IQF −30 °C"
        rp = "pak-iqf" if frozen else "pak-line"
        self.emit(t, {"type": "TransformationEvent", "bizStep": "commissioning", "disposition": "active",
                      "inputQuantityList": inputs, "outputQuantityList": [{"epcClass": cons, "quantity": units}],
                      "readPoint": {"id": self.uri(rp)}, "bizLocation": {"id": self.uri("pak-dock")},
                      "bizTransactionList": [self.bt("pakkaamo", "prodorder", "VT")], "ilmd": ilmd})
        # laatikot lavoille
        case_cls = gs1.dl_lgtin(it["case"].gtin, lot)
        pallets, left = [], cases
        tp = t + timedelta(minutes=self.r.randint(70, 110))
        while left > 0:
            q = min(left, CASES_PER_PALLET[berry])
            left -= q
            s = self.sscc("pakkaamo")
            pallets.append((s, case_cls, q))
            self.emit(tp, {"type": "AggregationEvent", "parentID": s, "action": "ADD", "bizStep": "packing",
                           "disposition": "container_closed", "readPoint": {"id": self.uri(rp)},
                           "bizLocation": {"id": self.uri("pak-dock")},
                           "childQuantityList": [{"epcClass": case_cls, "quantity": q}]})
            tp += timedelta(minutes=12)
        store = "pak-frz" if frozen else "pak-cold"
        self.emit(tp + timedelta(minutes=10), {
            "type": "ObjectEvent", "action": "OBSERVE", "bizStep": "storing", "disposition": "sellable_not_accessible",
            "epcList": [p[0] for p in pallets], "readPoint": {"id": self.uri(store)}, "bizLocation": {"id": self.uri("pak-dock")},
            "sensorElementList": self.sensor(tp, tp + timedelta(hours=3), -23.0 if frozen else 2.4, 1.2,
                                             f"urn:epc:id:giai:{self.P['pakkaamo'].gcp}.{'FRZ' if frozen else 'COLD'}-1")})
        return {"lot": lot, "berry": berry, "units": units, "cases": cases, "case_cls": case_cls, "cons": cons, "bb": bb,
                "pallets": pallets, "frozen": frozen, "t": t}

    def packer_ship(self, t, pallets, frozen=False):
        po = self.bt("tukku", "po", "PO")
        ls = self.bt("pakkaamo", "desadv", "LS")
        ssccs = [p[0] for p in pallets]
        self.emit(t, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "shipping", "disposition": "in_transit",
                      "epcList": ssccs, "readPoint": {"id": self.uri("pak-frz" if frozen else "pak-cold")},
                      "bizLocation": {"id": self.uri("pak-dock")}, "bizTransactionList": [po, ls],
                      **self.sd("pakkaamo", "pak-dock", "tukku", "dc")})
        hours = 12.5 if frozen else 5.8
        t_arr = t + timedelta(hours=hours)
        self.emit(t + timedelta(minutes=20), {
            "type": "ObjectEvent", "action": "OBSERVE", "bizStep": "transporting", "disposition": "in_transit",
            "epcList": ssccs, "readPoint": {"id": self.uri("virta-t1")},
            "sensorElementList": self.sensor(t, t_arr, -21.5 if frozen else self.r.uniform(2.6, 3.8), 1.1,
                                             f"urn:epc:id:giai:{self.P['virta'].gcp}.RKV512")})
        return t_arr, [po, ls]

    # ---------------------------------------------------------- tukku
    def dc_receive(self, t, pallets, bts, frozen=False):
        ssccs = [p[0] for p in pallets]
        self.emit(t, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "receiving", "disposition": "in_progress",
                      "epcList": ssccs, "readPoint": {"id": self.uri("dc")}, "bizLocation": {"id": self.uri("dc")},
                      "bizTransactionList": bts, **self.sd("pakkaamo", "pak-dock", "tukku", "dc"),
                      "sensorElementList": self.point(t, -20.4 if frozen else self.r.uniform(2.8, 4.6),
                                                      f"urn:epc:id:giai:{self.P['tukku'].gcp}.PROBE-7")})
        st = t + timedelta(minutes=25)
        self.emit(st, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "storing", "disposition": "sellable_not_accessible",
                       "epcList": ssccs, "readPoint": {"id": self.uri("dc-frz" if frozen else "dc-cold")},
                       "bizLocation": {"id": self.uri("dc")},
                       "sensorElementList": self.sensor(st, st + timedelta(hours=1, minutes=30), -22.0 if frozen else 2.1, 0.8,
                                                        f"urn:epc:id:giai:{self.P['tukku'].gcp}.{'FRZ' if frozen else 'COLD'}-3")})

    def dc_unpack(self, t, sscc):
        self.emit(t, {"type": "AggregationEvent", "parentID": sscc, "action": "DELETE", "bizStep": "unpacking",
                      "disposition": "in_progress", "readPoint": {"id": self.uri("dc-dock")}, "bizLocation": {"id": self.uri("dc")}})

    def dc_dispatch(self, d: date, store: str, cages: list[list[tuple]], frozen=False):
        """cages: [[(case_cls, n, lotinfo), ...], ...] -> rullakot, lähetys, kuljetus, vastaanotto kaupassa."""
        t = at(d, 5, 10) + timedelta(minutes=self.r.randint(0, 30))
        ssccs = []
        for cage in cages:
            s = self.sscc("tukku")
            ssccs.append(s)
            self.emit(t, {"type": "AggregationEvent", "parentID": s, "action": "ADD", "bizStep": "packing",
                          "disposition": "container_closed", "readPoint": {"id": self.uri("dc-dock")},
                          "bizLocation": {"id": self.uri("dc")}, "bg:carrierType": "roll_cage",
                          "childQuantityList": [{"epcClass": c, "quantity": n} for c, n, _x in cage]})
            t += timedelta(minutes=6)
        t_ship = at(d, 6, 30) + timedelta(minutes=self.r.randint(0, 15))
        po = self.bt("kauppa", "po", "TIL")
        ls = self.bt("tukku", "desadv", "LS")
        self.emit(t_ship, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "shipping", "disposition": "in_transit",
                           "epcList": ssccs, "readPoint": {"id": self.uri("dc-dock")}, "bizLocation": {"id": self.uri("dc")},
                           "bizTransactionList": [po, ls], **self.sd("tukku", "dc", "kauppa", store)})
        t_arr = t_ship + timedelta(hours=STORE_TRIP[store], minutes=self.r.randint(0, 20))
        exc = (d, store) == EXCURSION and not frozen
        self.emit(t_ship + timedelta(minutes=10), {
            "type": "ObjectEvent", "action": "OBSERVE", "bizStep": "transporting", "disposition": "in_transit",
            "epcList": ssccs, "readPoint": {"id": self.uri("virta-t2")},
            "sensorElementList": self.sensor(t_ship, t_arr, (-20.8 if frozen else (7.9 if exc else self.r.uniform(2.8, 4.2))),
                                             0.9, f"urn:epc:id:giai:{self.P['virta'].gcp}.RKV618",
                                             extra_max=11.8 if exc else None),
            **({"bg:note": "Trailer door alarm 08:12–08:52, unloading delayed in Hämeenlinna"} if exc else {})})
        tr = t_arr + timedelta(minutes=10)
        ok = self.emit(tr, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "receiving", "disposition": "in_progress",
                            "epcList": ssccs, "readPoint": {"id": self.uri(store)}, "bizLocation": {"id": self.uri(store)},
                            "bizTransactionList": [po, ls], **self.sd("tukku", "dc", "kauppa", store),
                            "sensorElementList": self.point(tr, -18.6 if frozen else (9.4 if exc else self.r.uniform(3.6, 6.2)),
                                                            f"urn:epc:id:giai:{self.P['kauppa'].gcp}.PROBE-{store[-2:].upper()}")})
        if not ok:
            return None
        for s in ssccs:
            self.emit(tr + timedelta(minutes=20), {"type": "AggregationEvent", "parentID": s, "action": "DELETE",
                                                   "bizStep": "unpacking", "disposition": "in_progress",
                                                   "readPoint": {"id": self.uri(store)}, "bizLocation": {"id": self.uri(store)}})
        stocked = defaultdict(int)
        for cage in cages:
            for c, n, info in cage:
                stocked[info["lot"]] += n * self.I[info["berry"]]["per_case"]
        ts_ = tr + timedelta(minutes=45)
        infos = {info["lot"]: info for cage in cages for _c, _n, info in cage}
        self.emit(ts_, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "stocking", "disposition": "sellable_accessible",
                        "readPoint": {"id": self.uri(store)}, "bizLocation": {"id": self.uri(store)},
                        "quantityList": [{"epcClass": infos[lot]["cons"], "quantity": u} for lot, u in stocked.items()]})
        return [(infos[lot], u, ts_) for lot, u in stocked.items()]

    # ---------------------------------------------------------- simulaatio
    def run(self):
        days = self.schedule()
        start, end = date(2026, 6, 29), NOW.date()
        arrivals = defaultdict(list)       # pakkaamon päivä -> [(lots, t_arr)]
        dc_in = defaultdict(list)          # tukun päivä -> [(pack, pallets, bts, frozen, t_arr)]
        packer_frozen = deque()            # pakkaamon pakastevarasto (pallet tuples, pack)
        dc_fresh = defaultdict(deque)      # marja -> deque[[pack, cases_left]]
        dc_frozen = deque()
        dc_pending = defaultdict(list)
        unpacked = set()
        store_stock = defaultdict(list)    # kauppa -> [[info, units, t_stock]]
        stores = ["st-kallio", "st-hervanta", "st-puijo"]
        weights = {s: self.LO[s].attrs["weight"] for s in stores}
        d = start
        while d <= end:
            # --- tilat
            for berry in days.get(d, []):
                lots, pallets, t_arr, bts, fk = self.harvest(d, berry)
                arrivals[t_arr.date()].append((lots, pallets, t_arr, bts, fk))
            # --- pakkaamo: saapuneet erät
            packed_today = []
            for lots, pallets, t_arr, bts, fk in arrivals.pop(d, []):
                self.packer_receive(pallets, t_arr, bts, fk, lots[0]["home"])
                for h in lots:
                    self.packer_inspect(h, t_arr + timedelta(minutes=25))
                t_pack = max(t_arr + timedelta(hours=1), at(d, 6, 30)) if t_arr.hour >= 4 else at(d, 6, 30)
                if t_arr.hour >= 21:   # myöhään saapuvat pakataan seuraavana aamuna
                    t_pack = at(d + timedelta(days=1), 6, 15)
                pk = self.pack(t_pack.date(), lots[0]["berry"], lots, t_pack + timedelta(minutes=self.r.randint(0, 40)))
                if pk["frozen"]:
                    packer_frozen.extend((pk, pal) for pal in pk["pallets"])
                elif t_pack.date() == d:
                    packed_today.append(pk)
                else:
                    arrivals.setdefault(("late", t_pack.date()), []).append(pk)
            packed_today += arrivals.pop(("late", d), [])
            if packed_today:
                pal = [p for pk in packed_today for p in pk["pallets"]]
                t_arr, bts = self.packer_ship(at(d, 22, 15), pal)
                dc_in[t_arr.date()].append((packed_today, pal, bts, False, t_arr))
            # pakasteet tukkuun torstaisin
            if d.weekday() == 3 and packer_frozen:
                pk, pal = packer_frozen.popleft()
                t_arr, bts = self.packer_ship(at(d, 20, 0), [pal], frozen=True)
                dc_in[t_arr.date()].append(([dict(pk, cases=pal[2], pallets=[pal])], [pal], bts, True, t_arr))
            # --- tukku: vastaanotto
            for packs, pal, bts, frozen, t_arr in dc_in.pop(d, []):
                if t_arr > NOW:
                    continue
                self.dc_receive(t_arr, pal, bts, frozen)
                avail = d if t_arr.hour < 5 else d + timedelta(days=1)
                dc_pending[avail].extend((pk, frozen) for pk in packs)
            for pk, frozen in dc_pending.pop(d, []):
                if frozen:
                    dc_frozen.append([pk, pk["cases"]])
                else:
                    dc_fresh[pk["berry"]].append([pk, pk["cases"]])
            # --- tukku: keräily ja toimitus kauppoihin
            alloc = defaultdict(list)
            t_unpack = at(d, 4, 40)
            for berry, q in dc_fresh.items():
                while q:
                    pk, left = q[0]
                    for s, _c, _n in pk["pallets"]:
                        if s not in unpacked:
                            unpacked.add(s)
                            self.dc_unpack(t_unpack, s)
                            t_unpack += timedelta(minutes=4)
                    shares = {s: int(left * weights[s]) for s in stores}
                    shares[stores[0]] += left - sum(shares.values())
                    for s, n in shares.items():
                        if n > 0:
                            alloc[s].append((pk["case_cls"], n, pk))
                    q.popleft()
            if d.weekday() in (1, 4) and dc_frozen:
                for s in stores:
                    need = {"st-kallio": 9, "st-hervanta": 7, "st-puijo": 5}[s] + self.r.randint(-2, 2)
                    while need > 0 and dc_frozen:
                        pk, left = dc_frozen[0]
                        for ss, _c, _n in pk["pallets"]:
                            if ss not in unpacked:
                                unpacked.add(ss)
                                self.dc_unpack(t_unpack, ss)
                                t_unpack += timedelta(minutes=4)
                        n = min(need, left)
                        alloc[(s, "frz")].append((pk["case_cls"], n, pk))
                        need -= n
                        dc_frozen[0][1] -= n
                        if dc_frozen[0][1] <= 0:
                            dc_frozen.popleft()
            for key, rows in alloc.items():
                s, frozen = (key[0], True) if isinstance(key, tuple) else (key, False)
                cages, cur, cnt = [], [], 0
                for c, n, pk in rows:
                    while n > 0:
                        room = 48 - cnt
                        take = min(n, room)
                        cur.append((c, take, pk))
                        cnt += take
                        n -= take
                        if cnt >= 48:
                            cages.append(cur)
                            cur, cnt = [], 0
                if cur:
                    cages.append(cur)
                res = self.dc_dispatch(d, s, cages, frozen)
                if res:
                    for info, units, t_st in res:
                        store_stock[s].append([info, units, t_st])
            # --- kaupat: myynti ja hävikki
            for s in stores:
                sold_rows, waste_rows = [], []
                demand_frozen = max(0, int(self.r.gauss(10 * weights[s] * 3, 2.5)))
                for row in store_stock[s]:
                    info, units, t_st = row
                    if units <= 0:
                        continue
                    if info["frozen"]:
                        n = min(units, demand_frozen)
                        demand_frozen -= n
                    else:
                        age = (d - t_st.date()).days
                        if d > info["bb"]:
                            waste_rows.append((info, units))
                            row[1] = 0
                            continue
                        rate = [0.52, 0.62, 0.74, 0.85, 0.9, 0.95, 1.0][min(age, 6)] * self.r.uniform(0.85, 1.05)
                        n = min(units, int(round(units * rate)))
                    if n > 0:
                        sold_rows.append((info, n))
                        row[1] -= n
                if waste_rows:
                    self.emit(at(d, 8, 5), {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "destroying",
                                            "disposition": "destroyed", "readPoint": {"id": self.uri(s)},
                                            "bizLocation": {"id": self.uri(s)}, "bg:reason": "best_before_passed",
                                            "quantityList": [{"epcClass": i["cons"], "quantity": u} for i, u in waste_rows]})
                if sold_rows:
                    t_sale = at(d, 21, 5)
                    ok = self.emit(t_sale, {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "retail_selling",
                                            "disposition": "retail_sold", "readPoint": {"id": self.uri(s)},
                                            "bizLocation": {"id": self.uri(s)}, "bg:salesPeriod": d.isoformat(),
                                            "quantityList": [{"epcClass": i["cons"], "quantity": n} for i, n in sold_rows]})
                    if ok:
                        self.consumer_scans(s, sold_rows, d)
                store_stock[s] = [r for r in store_stock[s] if r[1] > 0]
            d += timedelta(days=1)

    def consumer_scans(self, store, rows, d):
        city = {"st-kallio": "Helsinki", "st-hervanta": "Tampere", "st-puijo": "Kuopio"}[store]
        for info, n in rows:
            k = sum(1 for _ in range(n) if self.r.random() < 0.045)
            for _ in range(k):
                t = at(d, 8) + timedelta(hours=self.r.uniform(0, 60))
                if t > NOW:
                    continue
                lang = self.r.choices(["fi", "sv", "en", "de"], weights=[78, 8, 10, 4])[0]
                self.scans.append((t, info["berry"], info["lot"], lang, city))


def run(stdout=None):
    from django.db import transaction
    from passport.models import Scan
    from .master import build_master
    parties, locs, items = build_master()
    clear_cache()
    sim = Sim(parties, locs, items)
    sim.run()
    events = sorted(sim.events, key=lambda e: e["eventTime"])
    n = 0
    for i in range(0, len(events), 400):
        chunk = events[i:i + 400]
        job = capture({"@context": CONTEXT, "type": "EPCISDocument", "schemaVersion": "2.0",
                       "creationDate": chunk[-1]["recordTime"], "epcisBody": {"eventList": chunk}}, via="upload")
        n += job.n_events
        if job.errors and stdout:
            stdout.write(f"  errors: {job.errors[:3]}")
        if stdout:
            stdout.write(f"  {n}/{len(events)} events")
    gt = {b: it["consumer"].gtin for b, it in items.items()}
    with transaction.atomic():
        Scan.objects.bulk_create([Scan(created=t, gtin=gt[b], lot=lot, lang=lang, city=city, source="qr")
                                  for t, b, lot, lang, city in sim.scans])
    return n, len(sim.scans)
