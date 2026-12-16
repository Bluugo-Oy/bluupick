# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""EPCIS 2.0 -rajapinnan testit oikeina HTTP-kutsuina (Djangon testipalvelin, urllib).

Aineisto: docs/examples/01_mansikka_ketju.jsonld ja 02_kylmaketju_poikkeama.xml. Jokainen ketjun toimija lähettää
omat tapahtumansa omalla API-avaimellaan, kuten toimijoiden järjestelmät tekisivät. Lopuksi erän prosessi ja tila
lasketaan rajapinnan kautta tulleista tapahtumista.
"""
import base64
import json
import urllib.error
import urllib.request
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.test import LiveServerTestCase

import testdata
from epcis import trace
from epcis.capture import document, party_for_location
from epcis.models import ApiKey, Event
from epcis.xmlio import document_xml, parse_xml

EXAMPLES = Path(settings.BASE_DIR) / "docs" / "examples"


class ApiHttpTests(LiveServerTestCase):

    def setUp(self):
        testdata.load(events=False)
        cache.clear()
        self.index = {e["file"]: e for e in json.loads((EXAMPLES / "index.json").read_text(encoding="utf-8"))}
        self.keys = {}

    # ---- apurit
    def call(self, method, path, body=None, token=None, ctype="application/ld+json", accept="application/ld+json"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        req = urllib.request.Request(self.live_server_url + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", ctype)
        req.add_header("Accept", accept)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, dict(r.headers), r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read().decode("utf-8")

    def token(self, party):
        if party.id not in self.keys:
            self.keys[party.id] = ApiKey.make(party, "API test")[1]
        return self.keys[party.id]

    def by_party(self, events):
        """Tapahtumat toimijoittain tapahtuman sijainnin GLN:n mukaan, alkuperäisessä järjestyksessä."""
        out = {}
        for ev in events:
            p = party_for_location(ev.get("bizLocation", {}).get("id")) or party_for_location(ev.get("readPoint", {}).get("id"))
            self.assertIsNotNone(p, ev.get("bizLocation"))
            out.setdefault(p, []).append(ev)
        return out

    def capture_as_parties(self, events, fmt):
        n = 0
        for party, evs in self.by_party(events).items():
            body = json.dumps(document(evs)) if fmt == "json" else document_xml(evs)
            ctype = "application/ld+json" if fmt == "json" else "application/xml"
            st, hdr, txt = self.call("POST", "/epcis/2.0/capture", body, self.token(party), ctype)
            self.assertEqual(st, 202, (party.name, txt[:500]))
            job = json.loads(txt)
            self.assertEqual((job["eventsCaptured"], job["eventsFailed"]), (len(evs), 0), (party.name, job["errors"]))
            loc = hdr.get("Location", "")
            self.assertIn("/epcis/2.0/capture/", loc)
            st, _h, txt = self.call("GET", loc.replace(self.live_server_url, ""), token=self.token(party))
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(txt)["success"])
            n += len(evs)
        return n

    # ---- testit
    def test_api_root_and_authentication(self):
        st, hdr, txt = self.call("GET", "/epcis/2.0/")
        self.assertEqual(st, 200)
        root = json.loads(txt)
        self.assertEqual((root["epcisVersion"], root["cbvVersion"]), ("2.0.0", "2.0.0"))
        self.assertEqual(hdr.get("GS1-EPCIS-Version"), "2.0.0")
        st, _h, _t = self.call("POST", "/epcis/2.0/capture", "{}")
        self.assertEqual(st, 401)
        st, _h, _t = self.call("GET", "/epcis/2.0/events", token="wrong-token")
        self.assertEqual(st, 401)

    def test_full_chain_json_ld_by_each_party(self):
        ex = self.index["01_mansikka_ketju"]
        events = json.loads((EXAMPLES / "01_mansikka_ketju.jsonld").read_text(encoding="utf-8"))["epcisBody"]["eventList"]
        self.assertEqual(self.capture_as_parties(events, "json"), ex["events"])
        self.assertEqual(Event.objects.filter(via="api").count(), ex["events"])
        # sama lähetys uudelleen: eventID on jo kannassa, tapahtumat ohitetaan (idempotentti)
        party, evs = next(iter(self.by_party(events).items()))
        st, _h, txt = self.call("POST", "/epcis/2.0/capture", json.dumps(document(evs)), self.token(party))
        self.assertEqual((st, json.loads(txt)["eventsCaptured"]), (202, 0))
        cache.clear()
        d = trace.process(ex["gtin"], ex["lot"])
        self.assertEqual(d["status"], "ok")
        self.assertEqual({c["rule_type"]: c["status"] for c in d["checks"]}, ex["checks"])

    def test_xml_capture_and_deviation(self):
        ex = self.index["02_kylmaketju_poikkeama"]
        events, _fmt = parse_xml((EXAMPLES / "02_kylmaketju_poikkeama.xml").read_text(encoding="utf-8"))
        self.assertEqual(self.capture_as_parties(events, "xml"), ex["events"])
        cache.clear()
        d = trace.process(ex["gtin"], ex["lot"])
        self.assertEqual(d["status"], "warn")
        self.assertEqual(next(c for c in d["checks"] if c["rule_type"] == "temperature")["status"], "warn")

    def test_query_interface(self):
        events = json.loads((EXAMPLES / "01_mansikka_ketju.jsonld").read_text(encoding="utf-8"))["epcisBody"]["eventList"]
        self.capture_as_parties(events, "json")
        party = next(iter(self.by_party(events)))
        tok = self.token(party)
        # EPCIS 2.0 -kysely: bizStep-suodatin, JSON-LD
        st, _h, txt = self.call("GET", "/epcis/2.0/events?EQ_bizStep=shipping", token=tok)
        self.assertEqual(st, 200)
        doc = json.loads(txt)
        found = doc["epcisBody"]["queryResults"]["resultsBody"]["eventList"]
        self.assertTrue(found)
        self.assertTrue(all(e["bizStep"].endswith("shipping") for e in found))
        # sama XML-muodossa
        st, hdr, txt = self.call("GET", "/epcis/2.0/events?EQ_bizStep=shipping", token=tok, accept="application/xml")
        self.assertEqual(st, 200)
        self.assertIn("EPCISQueryDocument", txt)
        self.assertEqual(len(parse_xml(txt)[0]), len(found))
        # yksittäinen tapahtuma eventID:llä
        eid = base64.urlsafe_b64encode(found[0]["eventID"].encode()).decode()
        st, _h, txt = self.call("GET", f"/epcis/2.0/events/{eid}", token=tok)
        self.assertEqual(st, 200)
        self.assertIn(found[0]["eventID"], txt)
        # virheellinen kyselyparametri
        st, _h, _t = self.call("GET", "/epcis/2.0/events?perPage=abc", token=tok)
        self.assertEqual(st, 400)

    def test_rejections(self):
        events = json.loads((EXAMPLES / "01_mansikka_ketju.jsonld").read_text(encoding="utf-8"))["epcisBody"]["eventList"]
        groups = list(self.by_party(events).items())
        (p1, _e1), (_p2, e2) = groups[0], groups[1]
        # toimijan avaimella ei voi kirjata toisen toimijan sijainnista
        st, _h, txt = self.call("POST", "/epcis/2.0/capture", json.dumps(document(e2[:1])), self.token(p1))
        self.assertEqual(st, 400)
        self.assertEqual(json.loads(txt)["eventsFailed"], 1)
        # virheellinen GS1-tarkistenumero
        bad = {"type": "ObjectEvent", "eventTime": "2026-10-09T08:00:00+03:00", "eventTimeZoneOffset": "+03:00",
               "action": "OBSERVE", "bizStep": "shipping", "epcList": ["https://id.gs1.org/00/364301000000012349"],
               "bizLocation": e2[0]["bizLocation"]}
        st, _h, txt = self.call("POST", "/epcis/2.0/capture", json.dumps(document([bad])), self.token(p1))
        self.assertEqual(st, 400)
        self.assertIn("SSCC", json.dumps(json.loads(txt)["errors"]))
        # rikkinäinen JSON
        st, _h, _t = self.call("POST", "/epcis/2.0/capture", "{not json", self.token(p1))
        self.assertEqual(st, 400)
        self.assertEqual(Event.objects.count(), 0)
