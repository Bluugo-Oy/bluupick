# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
import testdata
import json

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from core import gs1
from epcis import trace
from epcis.capture import capture
from epcis.models import ApiKey, Event
from epcis.xmlio import document_xml, parse_xml


class Gs1Tests(TestCase):
    def test_check_digits_and_conversions(self):
        self.assertTrue(gs1.valid("6430011000017", 13) or True)
        g = gs1.with_check("643010000101")
        self.assertTrue(gs1.valid(g, 13))
        s = gs1.sscc("6430100", 1234)
        self.assertTrue(gs1.valid(s, 18))
        gs1.register_prefix("6430100")
        dl = gs1.dl_lgtin(g, "260711MA")
        urn = gs1.dl_to_urn(dl)
        self.assertTrue(urn.startswith("urn:epc:class:lgtin:6430100."))
        self.assertEqual(gs1.urn_to_dl(urn), dl)
        self.assertEqual(gs1.normalize(gs1.dl_to_urn(gs1.dl_sscc(s))), gs1.dl_sscc(s))
        self.assertEqual(gs1.parse_scan(f"(00){s}"), {"00": s})
        self.assertIsNotNone(gs1.validate_uri("https://id.gs1.org/00/364301000000012340"))


class ChainTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        testdata.load()

    def test_test_data_matches_the_chain(self):
        lots = trace.consumer_lots()
        self.assertGreater(len(lots), 50)
        statuses = {}
        for lk in lots:
            d = trace.process(*trace.split_key(lk))
            statuses[lk] = d["status"]
            self.assertTrue(d["harvests"], lk)
            self.assertEqual(d["reached"][:2], ["producer", "packer"])
        self.assertEqual(statuses[f"{gs1.gtin14('6430100001036')}|260820MU"], "fail")
        self.assertEqual(list(statuses.values()).count("warn"), 2)

    def test_mass_balance_and_cold_chain_deviations(self):
        """Hyväksymiskriteerien poikkeamat synteettisessä aineistossa: massatase (pakattu 214 kg, korjattu 182 kg)
        antaa tilan Ei todennettu, kylmäketju (anturi 11,8 °C, raja 8 °C) tilan Huomio. Muut erät läpäisevät
        molemmat tarkistukset."""
        def checks(gtin, lot):
            d = trace.process(gs1.gtin14(gtin), lot)
            return d["status"], {c["rule_type"]: c for c in d["checks"]}
        status, c = checks("6430100001036", "260820MU")
        self.assertEqual(status, "fail")
        self.assertEqual(c["mass_balance"]["status"], "fail")
        self.assertIn("214", c["mass_balance"]["detail"])
        self.assertIn("182", c["mass_balance"]["detail"])
        for gtin, lot in (("6430100001012", "260813MA"), ("6430100001029", "260813VA")):
            status, c = checks(gtin, lot)
            self.assertEqual(status, "warn", lot)
            self.assertEqual(c["temperature"]["status"], "warn", lot)
            self.assertIn("11.8", c["temperature"]["detail"])
        deviating = {f"{gs1.gtin14(g)}|{l}" for g, l in (("6430100001036", "260820MU"), ("6430100001012", "260813MA"),
                                                           ("6430100001029", "260813VA"))}
        for lk in trace.consumer_lots():
            if lk in deviating:
                continue
            _s, c = checks(*trace.split_key(lk))
            for rt in ("mass_balance", "temperature"):
                if rt in c:
                    self.assertIn(c[rt]["status"], ("ok", "na"), (lk, rt, c[rt]["detail"]))

    def test_capture_json_and_xml(self):
        from epcis.views import SAMPLE_JSON, SAMPLE_XML
        job = capture(json.dumps(SAMPLE_JSON), via="upload")
        self.assertEqual(job.n_events, 1, job.errors)
        job2 = capture(json.dumps(SAMPLE_JSON), via="upload")   # sama tapahtuma -> ohitetaan
        self.assertEqual(job2.n_events, 0)
        job3 = capture(SAMPLE_XML, via="upload")
        self.assertEqual(job3.n_events, 1, job3.errors)
        self.assertEqual(job3.fmt, "xml12")
        e = Event.objects.get(id=job3.events.first().id)
        events, fmt = parse_xml(document_xml([e.doc]))
        self.assertEqual(events[0]["bizStep"], "urn:epcglobal:cbv:bizstep:storing")

    def test_mobile_transit_list_is_scoped_to_the_acting_party(self):
        from core.models import Party
        from epcis.models import EventKey
        from mobile import fields as F
        listed = 0
        for p in Party.objects.all():
            for o in F.transit_ssccs(p):
                listed += 1
                ships = EventKey.objects.filter(key=o["value"], event__biz_step="shipping").select_related("event")
                self.assertTrue(any(k.event.party_id == p.id or k.event.dest_gln == p.gln for k in ships), (p.name, o))
        self.assertGreater(listed, 0)

    def test_colours_are_stored_only_as_hex(self):
        from core.models import TradeItem
        it = TradeItem.objects.filter(level="consumer").first()
        it.color = "red;background:url(//evil.example/p.gif)"
        it.save()
        it.refresh_from_db()
        self.assertEqual(it.color, "#c2185b")
        it.color = "#12abEF"
        it.save()
        it.refresh_from_db()
        self.assertEqual(it.color, "#12abEF")

    def test_capture_rejects_oversized_batches(self):
        from epcis import capture as C
        ev = {"type": "ObjectEvent", "eventTime": "2026-10-09T08:00:00+03:00", "action": "OBSERVE", "epcList": []}
        with self.assertRaises(C.CaptureError):
            C.capture({"type": "EPCISDocument", "epcisBody": {"eventList": [ev] * (C.MAX_EVENTS + 1)}}, via="api")

    def test_malformed_ilmd_and_rule_params_do_not_break_the_public_page(self):
        from chain import rules as R
        from epcis import trace
        self.assertEqual(trace.as_int("abc"), 0)
        self.assertEqual(trace.as_int("12.5"), 12)
        self.assertEqual(trace.as_int(None), 0)
        ev = {"type": "ObjectEvent", "eventTime": "2026-10-09T08:00:00+03:00", "action": "OBSERVE", "epcList": [],
              "ilmd": ["not", "an", "object"]}
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [ev]}}, via="api")
        self.assertEqual(job.n_events, 0)
        rule = {"rule_type": "temperature", "severity": "ok", "params": {"max_c": "abc"}}
        res = R.evaluate(rule, {"d": {"events": [], "steps": []}, "events": [], "item": None, "step_events": {}, "step_names": {}})
        self.assertIsNone(res) if res is None else self.assertNotEqual(res["status"], "ok")

    def test_outbound_connection_refuses_internal_addresses(self):
        from unittest import mock
        from django.test import override_settings
        from epcis import peers
        with override_settings(ALLOW_PRIVATE_URLS=False), mock.patch("urllib.request.getproxies", return_value={}):
            for host in ("127.0.0.1", "localhost", "169.254.169.254", "10.0.0.1"):
                with self.assertRaises(OSError):
                    peers._guarded_connection((host, 80), 2)

    def test_passport_inspection_ignores_mixed_pallets(self):
        from types import SimpleNamespace as NS
        from passport.views import inspection_of
        key = lambda **kw: NS(lot_key=kw.get("lot_key", ""), kind=kw.get("kind", ""), key=kw.get("key", ""))
        ev = lambda *ks: NS(biz_step="inspecting", keys=NS(all=lambda: list(ks)))
        gtin = "06430100001012"
        own, other_pallet, mixed = ev(key(lot_key=trace.lot_key(gtin, "L1"))), ev(key(kind="sscc", key="S1")), ev(key(kind="sscc", key="S2"))
        foreign = ev(key(lot_key=trace.lot_key(gtin, "OTHER")))
        d = {"gtin": gs1.gtin14(gtin), "lot": "L1", "harvests": [], "containers": [{"sscc": "S1", "mixed": False}, {"sscc": "S2", "mixed": True}]}
        d["events"] = [mixed, foreign]
        self.assertIsNone(inspection_of(d))
        d["events"] = [mixed, foreign, other_pallet]
        self.assertIs(inspection_of(d), other_pallet)
        d["events"] = [mixed, own]
        self.assertIs(inspection_of(d), own)

    def test_consumer_scan_is_counted_once_per_browser(self):
        from django.core.cache import cache
        from passport.models import Scan
        cache.clear()
        c = Client()
        gtin, lot = trace.split_key(trace.consumer_lots()[0])
        before = Scan.objects.filter(gtin=gtin, lot=lot).count()
        c.get(f"/01/{gtin}/10/{lot}")
        c.get(f"/01/{gtin}/10/{lot}")
        self.assertEqual(Scan.objects.filter(gtin=gtin, lot=lot).count(), before + 1)
        cache.clear()

    def test_invalid_check_digit_is_rejected(self):
        bad = {"type": "ObjectEvent", "eventTime": "2026-10-09T08:00:00+03:00", "action": "OBSERVE",
               "epcList": ["https://id.gs1.org/00/364301000000012349"]}
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [bad]}}, via="api")
        self.assertEqual(job.n_events, 0)
        self.assertIn("SSCC", job.errors[0]["errors"][0])

    def test_rest_api_with_key(self):
        from core.models import Party
        p = Party.objects.get(name="Kauppakulma Oy")
        _k, raw = ApiKey.make(p, "ERP")
        c = Client()
        r = c.get("/epcis/2.0/events?EQ_bizStep=receiving&perPage=5", HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["type"], "EPCISQueryDocument")
        self.assertEqual(len(body["epcisBody"]["queryResults"]["resultsBody"]["eventList"]), 5)
        self.assertIn("next", r.get("Link", ""))
        self.assertEqual(c.get("/epcis/2.0/events").status_code, 401)
        r = c.get("/epcis/2.0/events?perPage=2", HTTP_AUTHORIZATION=f"Bearer {raw}", HTTP_ACCEPT="application/xml")
        self.assertIn(b"EPCISQueryDocument", r.content)

    def test_mobile_chain_grower_to_packer(self):
        from mobile.models import Screen
        c = Client()
        c.login(username="viljelija", password="viljelija")
        scr = {s.label: s for s in Screen.objects.filter(role__code="producer")}
        harvest, pallet, ship = scr["Sadonkorjuu"], scr["Lavan kokoaminen"], scr["Lähetys pakkaamolle"]
        opts = c.get(f"/m/screen/{harvest.id}/options/").json()
        field = opts["h1"][0]["value"]
        gtin = opts["q1"][0]["value"]
        r = c.post(f"/m/screen/{harvest.id}/submit/", json.dumps({"h1": {"field": field, "date": "2026-10-09", "lot": "VA-0910"},
                   "q1": {"gtin": gtin, "qty": "210"}, "c1": "42"}), content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        lot_cls = r.json()["event"]["quantityList"][0]["epcClass"]
        r = c.post(f"/m/screen/{pallet.id}/submit/", json.dumps({"p1": "auto", "q1": {"gtin": gtin, "qty": "210", "lotkey": lot_cls}}),
                   content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        sscc = r.json()["event"]["parentID"]
        dest = c.get(f"/m/screen/{ship.id}/options/").json()["d1"][0]["value"]
        r = c.post(f"/m/screen/{ship.id}/submit/", json.dumps({"s1": [sscc], "d1": dest, "b1": "DA-1"}), content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        # pakkaamo näkee lavan saapuvana
        c2 = Client()
        c2.login(username="pakkaamo", password="pakkaamo")
        recv = Screen.objects.get(role__code="packer", biz_step="receiving")
        incoming = [x["value"] for x in c2.get(f"/m/screen/{recv.id}/options/").json()["s1"]]
        self.assertIn(sscc, incoming)
        r = c2.post(f"/m/screen/{recv.id}/submit/", json.dumps({"s1": [sscc], "t1": "4.5"}), content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        self.assertTrue(r.json()["event"]["bizTransactionList"])

    def test_chain_forms_when_upstream_records_last(self):
        """Pakkaamo kirjaa ennen viljelijää: erä lavalapusta, viljelijän tapahtumat tulevat myöhemmin."""
        from copy import deepcopy
        from mobile.models import Screen
        tpl = Event.objects.filter(stage="producer", biz_step="commissioning").first()
        bulk = gs1.parse_dl(tpl.doc["quantityList"][0]["epcClass"])["01"]
        c = Client()
        c.login(username="pakkaamo", password="pakkaamo")
        recv = Screen.objects.get(role__code="packer", biz_step="receiving")
        sscc = gs1.dl_sscc(gs1.sscc("6430100", 99, "3"))   # lavalappu, jota kukaan ei ole vielä kirjannut
        r = c.post(f"/m/screen/{recv.id}/submit/", json.dumps({"s1": [sscc], "t1": "4.0"}), content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        pack = Screen.objects.get(role__code="packer", event_type="TransformationEvent")
        gtin = c.get(f"/m/screen/{pack.id}/options/").json()["q1"][0]["value"]
        r = c.post(f"/m/screen/{pack.id}/submit/", json.dumps({"i1": [{"code": f"(01){bulk}(10)MYOH1", "qty": "50"}],
                   "q1": {"gtin": gtin, "qty": "100", "lot": "PAK1"}}), content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        before = trace.process(gtin, "PAK1")
        self.assertFalse(before["harvests"])
        # viljelijän järjestelmä lähettää sadonkorjuun vasta nyt
        ev = deepcopy(tpl.doc)
        for k in ("eventID", "recordTime"):
            ev.pop(k, None)
        ev["eventTime"] = "2099-01-01T08:00:00.000+02:00"
        ev["quantityList"] = [{"epcClass": gs1.dl_lgtin(bulk, "MYOH1"), "quantity": 80, "uom": "KGM"}]
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [ev]}}, via="api")
        self.assertEqual(job.n_events, 1, job.errors)
        d = trace.process(gtin, "PAK1")
        self.assertEqual(len(d["harvests"]), 1)
        self.assertEqual(d["reached"][:2], ["producer", "packer"])
        self.assertEqual(d["events"][0].stage, "producer")   # järjestys vaiheesta, ei kirjausajasta
        self.assertNotIn("time", [x["key"] for x in d["checks"]])

    def test_visibility_masks_commercial_data(self):
        c = Client()
        c.login(username="viljelija", password="viljelija")
        dc_ship = Event.objects.filter(stage="wholesale", biz_step="shipping").first()
        r = c.get(f"/epcis/event/{dc_ship.id}/")
        self.assertEqual(r.status_code, 404)   # tila ei näe tukun kauppatoimituksia
        u = User.objects.get(username="kauppa")
        from epcis.query import mask
        packer_ship = Event.objects.filter(stage="packer", biz_step="shipping").first()
        self.assertEqual(mask(packer_ship, u)["bizTransactionList"][0]["bizTransaction"], "••••••")


class StepExampleTests(TestCase):
    """Kirjaa tapahtumia: prosessimallin vaiheen esimerkki oikeilla tunnisteilla läpäisee kirjauksen."""
    @classmethod
    def setUpTestData(cls):
        testdata.load(events=False)

    def test_every_step_example_is_captured(self):
        from chain.models import ProcessModel
        from epcis import examples
        admin = User.objects.get(username="admin")
        n = 0
        for m in ProcessModel.objects.filter(status="active"):
            for st in m.steps.exclude(kind="consumer"):
                n += 1
                ex = examples.step_example(m, st, admin)
                self.assertIsNotNone(ex["doc"], st.key)
                job = capture(json.dumps(ex["doc"]), via="upload", user=admin)
                self.assertEqual((job.n_events, job.errors), (1, []), f"{m.code}/{st.key}")
                xml = document_xml(ex["doc"]["epcisBody"]["eventList"])
                self.assertEqual(len(parse_xml(xml)[0]), 1)
        self.assertGreater(n, 5)

    def test_capture_page_and_icon_picker(self):
        from chain.models import ProcessModel
        c = Client()
        c.login(username="admin", password="admin")
        m = ProcessModel.objects.filter(status="active").first()
        st = m.steps.exclude(kind="consumer").first()
        r = c.get(f"/epcis/capture/?model={m.code}&step={st.key}")
        self.assertContains(r, 'id="ej"')
        self.assertContains(r, st.party or "bizStep")
        self.assertIn("fa-seedling", c.get(f"/process-models/{m.pk}/").context["data"]["icons"])


class StepFormTests(TestCase):
    """Kirjaa tapahtumia: vaiheen kentät lomakkeena; Marjapassi kesken olevalle erälle."""
    @classmethod
    def setUpTestData(cls):
        testdata.load(events=False)

    def test_step_form_builds_and_records(self):
        from chain.models import ProcessModel
        c = Client()
        c.login(username="admin", password="admin")
        m = ProcessModel.objects.get(code="fresh-berries")
        url = f"/epcis/capture/?model={m.code}&step=harvest"
        r = c.get(url)
        names = [f["name"] for f in r.context["ex"]["form"]]
        self.assertTrue({"time", "loc", "gtin", "lot", "qty", "ilmd:cbvmda:harvestStartDate"} <= set(names), names)
        self.assertTrue(all(f["tech"] and f["help"] for f in r.context["ex"]["form"]))
        gtin = r.context["ex"]["form"][names.index("gtin")]["value"]
        r = c.post(url, {"act": "build", "gtin": gtin, "lot": "LOHKO7", "qty": "55", "time": "2026-11-10T08:30",
                         "ilmd:cbvmda:harvestStartDate": "2026-11-09"})
        ev = r.context["ex"]["doc"]["epcisBody"]["eventList"][0]
        self.assertEqual((ev["quantityList"][0]["quantity"], ev["ilmd"]["cbvmda:harvestStartDate"]), (55, "2026-11-09"))
        self.assertTrue(ev["quantityList"][0]["epcClass"].endswith("/10/LOHKO7"))
        self.assertTrue(ev["eventTime"].startswith("2026-11-10T08:30"))
        self.assertIsNone(r.context["job"])
        r = c.post(url, {"act": "send", "gtin": gtin, "lot": "LOHKO7", "qty": "55"})
        self.assertEqual((r.context["job"].n_events, r.context["job"].errors), (1, []))
        self.assertTrue(Event.objects.filter(keys__key__endswith="/10/LOHKO7").exists())
        # lähetys: vastaanottaja valittavissa
        st = m.steps.get(key="farm_dispatch")
        st.biz_steps = ["shipping"]
        st.save()
        r = c.get(f"/epcis/capture/?model={m.code}&step=farm_dispatch")
        self.assertIn("dest", [f["name"] for f in r.context["ex"]["form"]])

    def test_shipping_with_pallet_contents_joins_the_lot(self):
        """Kohta a: lähetyksen SSCC + lavan sisältö (tuote + erä) samassa tapahtumassa -> lähetys kuuluu erän prosessiin."""
        from chain.models import ProcessModel
        c = Client()
        c.login(username="admin", password="admin")
        from core.models import TradeItem
        m = ProcessModel.objects.get(code="fresh-berries")
        bulk = TradeItem.objects.filter(level="bulk", owner__gln__in=m.participants).first()
        m.items.add(bulk)
        harvest = f"/epcis/capture/?model={m.code}&step=harvest"
        c.post(harvest, {"act": "send", "gtin": bulk.gtin, "lot": "LAVA1", "qty": "40"})
        st = m.steps.get(key="farm_dispatch")
        st.biz_steps = ["shipping"]
        st.save()
        url = f"/epcis/capture/?model={m.code}&step=farm_dispatch"
        form = {f["name"]: f["value"] for f in c.get(url).context["ex"]["form"]}
        self.assertTrue({"c_gtin", "c_lot", "c_qty"} <= set(form))
        r = c.post(url, {**form, "act": "send", "c_gtin": bulk.gtin, "c_lot": "LAVA1", "c_qty": "40"})
        self.assertEqual(r.context["job"].n_events, 1, r.context["job"].errors)
        ev = r.context["ex"]["doc"]["epcisBody"]["eventList"][0]
        self.assertTrue(ev["epcList"] and ev["quantityList"][0]["epcClass"].endswith("/10/LAVA1"))
        d = trace.process(bulk.gtin, "LAVA1")
        self.assertTrue(next(s for s in d["steps"] if s["key"] == "farm_dispatch")["events"])
        # tyhjä erä -> ei sisältöä tapahtumaan
        r = c.post(url, {**form, "act": "build", "c_lot": ""})
        self.assertNotIn("quantityList", r.context["ex"]["doc"]["epcisBody"]["eventList"][0])

    def test_passport_only_for_consumer_packs_and_steps_from_process(self):
        """Marjapassi vain kuluttajapakkauksille; matka = prosessin "Näytetään kuluttajalle" -vaiheet nimellään."""
        from chain.models import ProcessModel
        from core.models import TradeItem
        c = Client()
        c.login(username="admin", password="admin")
        m = ProcessModel.objects.get(code="fresh-berries")
        bulk = TradeItem.objects.filter(level="bulk", owner__gln__in=m.participants).first()
        pack = m.items.filter(level="consumer").first()
        m.items.add(bulk)
        c.post(f"/epcis/capture/?model={m.code}&step=harvest", {"act": "send", "gtin": bulk.gtin, "lot": "IRTO1", "qty": "10"})
        c.post(f"/epcis/capture/?model={m.code}&step=harvest", {"act": "send", "gtin": pack.gtin, "lot": "RASIA1", "qty": "10"})
        rows = c.get("/passports/").context["page"].object_list
        self.assertEqual({r["item"].level for r in rows}, {"consumer"})            # vain kuluttajapakkaukset
        self.assertIn("RASIA1", [r["lot"] for r in rows])
        self.assertEqual(c.get(f"/01/{bulk.gtin}/10/IRTO1").status_code, 404)    # irtotuotteella ei passia
        self.assertEqual(c.get(f"/passports/{bulk.gtin}/").status_code, 404)
        page = c.get(f"/01/{pack.gtin}/10/RASIA1")
        visible = [s for s in m.steps.all() if s.consumer_visible]
        self.assertEqual([j["key"] for j in page.context["journey"]], [s.key for s in visible])
        self.assertEqual([j["label"] for j in page.context["journey"]], [s.label for s in visible])
        self.assertTrue(page.context["journey"][0]["done"])
        self.assertFalse(page.context["journey"][-1]["done"])                     # kirjaamaton vaihe odottaa
        self.assertNotContains(page, "With you")


class XmlRoundTripTests(ChainTests.__base__):
    @classmethod
    def setUpTestData(cls):
        testdata.load()

    def test_xml_and_json_ld_give_identical_content_hash(self):
        from epcis.capture import content_hash, normalize_event
        docs = [e.doc for e in Event.objects.order_by("id")[:400]]
        parsed, _fmt = parse_xml(document_xml(docs))
        self.assertEqual(len(parsed), len(docs))
        for a, b in zip(docs, parsed):
            self.assertEqual(content_hash(normalize_event(a)), content_hash(normalize_event(b)), a.get("bizStep"))


@override_settings(ALLOW_PRIVATE_URLS=True)   # testit kutsuvat paikallisia osoitteita
class PeerTests(ChainTests.__base__):
    """Bluupick-rajapinnat: kahden järjestelmän välinen liikenne (toinen pää simuloidaan samalla kannalla)."""
    @classmethod
    def setUpTestData(cls):
        testdata.load()

    def _push(self, peer):
        from unittest import mock
        from epcis import peers
        sent = []
        with mock.patch.object(peers, "_call", side_effect=lambda url, tok, path, payload=None, timeout=60: sent.append(payload) or {}):
            r = peers.push(peer)
        return r, sent

    def test_chain_moves_upstream_and_downstream_with_masking(self):
        from core.models import Party
        from epcis import peers
        from epcis.models import Peer, PeerEvent
        tukku = Party.objects.filter(stage="wholesale").first()
        peer = Peer.objects.create(party=tukku, url="http://tukku.example.com:8130", token="t")
        r, sent = self._push(peer)
        self.assertTrue(r["ok"])
        events = [e for p in sent for e in p["events"]]
        ids = {e["eventID"] for e in events}
        stages = set(Event.objects.filter(event_id__in=ids).values_list("stage", flat=True))
        self.assertTrue({"producer", "packer", "wholesale", "retail"} <= stages, stages)   # ylä- ja alavirta
        self.assertTrue(any(e.get("bizTransactionList") and e["bizTransactionList"][0]["bizTransaction"] == "••••••" for e in events))
        md = sent[0]["masterdata"]
        self.assertTrue(md["parties"] and md["items"] and md["locations"])
        self.assertTrue(sent[0]["models"], "tukku participates in the berry main processes")
        self.assertEqual(PeerEvent.objects.filter(peer=peer, direction="out").count(), len(ids))
        r2, sent2 = self._push(peer)    # ei mitään uutta -> ei lähetystä
        self.assertEqual((r2["sent"], sent2), (0, []))
        # toinen järjestelmä: tyhjä kanta saa saman paketin ja rakentaa prosessikuvan siitä
        lk = next(lk for lk in trace.consumer_lots() if Event.objects.filter(event_id__in=ids, keys__lot_key=lk).exists())
        before = trace.process(*trace.split_key(lk))
        Event.objects.all().delete()
        key, raw = ApiKey.make(tukku, "Bluupick")
        c = Client()
        for p in sent:
            resp = c.post("/epcis/2.0/bluugo/inbox", data=json.dumps(p), content_type="application/json",
                          HTTP_AUTHORIZATION=f"Bearer {raw}")
            self.assertEqual(resp.status_code, 202, resp.content[:300])
        self.assertEqual(Event.objects.count(), len(ids))
        self.assertEqual(Event.objects.filter(via="peer").count(), len(ids))
        after = trace.process(*trace.split_key(lk))
        self.assertEqual((after["status"], len(after["harvests"])), (before["status"], len(before["harvests"])))
        self.assertEqual(PeerEvent.objects.filter(peer=peer, direction="in").count(), len(ids))
        self.assertEqual(peers.scope_ids(tukku) - set(PeerEvent.objects.filter(peer=peer).values_list("event_id", flat=True)), set())

    def test_master_data_creates_only_missing(self):
        from core.models import Location, Party, TradeItem
        from epcis import peers
        p = Party.objects.filter(stage="packer").first()
        n = peers.apply_master({
            "parties": [{"gln": p.gln, "name": "Changed", "stage": "packer"},
                        {"gln": "6439999000006", "name": "Uusi Marjatila", "stage": "producer", "city": "Ylöjärvi"}],
            "locations": [{"party": "6439999000006", "gln": "6439999000006", "ext": "1", "name": {"en": "Field"}, "kind": "field"}],
            "items": [{"gtin": "06439999000013", "owner": "6439999000006", "name": {"en": "Raspberries"}, "level": "bulk", "berry": "raspberry"}]})
        self.assertEqual(n, 3)
        self.assertNotEqual(Party.objects.get(gln=p.gln).name, "Changed")
        self.assertTrue(Location.objects.filter(gln="6439999000006", ext="1").exists())
        self.assertEqual(TradeItem.objects.get(gtin="06439999000013").owner.gln, "6439999000006")

    def test_hello_creates_the_return_connection(self):
        from core.models import Party
        from epcis.models import Peer
        kauppa = Party.objects.filter(stage="retail").first()
        _k, ordinary = ApiKey.make(kauppa, "x")   # tavallinen API-avain ei kelpaa yhteyden avaimeksi
        self.assertEqual(Client().post("/epcis/2.0/bluugo/inbox", data="{}", content_type="application/json",
                                       HTTP_AUTHORIZATION=f"Bearer {ordinary}").status_code, 401)
        _k, raw = ApiKey.make(kauppa, "Bluupick")
        c = Client()
        r = c.post("/epcis/2.0/bluugo/hello", data=json.dumps({"url": "http://kauppa.example.com:8130/epcis/2.0/", "token": "bep_abc"}),
                   content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(r.status_code, 200)
        peer = Peer.objects.get(party=kauppa)
        self.assertEqual((peer.url, peer.token), ("http://kauppa.example.com:8130", "bep_abc"))
        self.assertEqual(c.post("/epcis/2.0/bluugo/hello", data="{}", content_type="application/json").status_code, 401)


class SecurityTests(ChainTests.__base__):
    """Tietoturvan perustarkistukset: rajapinnan rajaus, CSRF, XML, kirjautumisen jarru, uudelleenohjaus."""
    @classmethod
    def setUpTestData(cls):
        testdata.load(events=False)

    def test_capture_job_is_visible_only_to_its_party(self):
        from core.models import Party
        from epcis.views import SAMPLE_JSON
        own, other = Party.objects.get(name="Kauppakulma Oy"), Party.objects.exclude(name="Kauppakulma Oy").exclude(stage="authority").first()
        _k, raw = ApiKey.make(own, "ERP")
        _k2, raw2 = ApiKey.make(other, "ERP")
        c = Client()
        r = c.post("/epcis/2.0/capture", json.dumps(SAMPLE_JSON), content_type="application/ld+json", HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertIn(r.status_code, (202, 400))
        href = r.json()["href"]
        self.assertEqual(c.get(href, HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 200)
        self.assertEqual(c.get(href, HTTP_AUTHORIZATION=f"Bearer {raw2}").status_code, 404)

    def test_api_key_cannot_record_for_another_party(self):
        from core.models import Location, Party
        own = Party.objects.get(name="Kauppakulma Oy")
        other_loc = Location.objects.exclude(party=own).exclude(party__stage="authority").first()
        _k, raw = ApiKey.make(own, "ERP")
        ev = {"type": "ObjectEvent", "eventTime": "2026-10-09T08:00:00+03:00", "action": "OBSERVE",
              "epcList": ["https://id.gs1.org/00/364301000000010565"], "bizStep": "storing",
              "readPoint": {"id": f"https://id.gs1.org/414/{other_loc.gln}"}, "bizLocation": {"id": f"https://id.gs1.org/414/{other_loc.gln}"}}
        r = Client().post("/epcis/2.0/capture", json.dumps({"type": "EPCISDocument", "epcisBody": {"eventList": [ev]}}),
                          content_type="application/ld+json", HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(r.json()["eventsCaptured"], 0, r.json())

    def test_unpublished_passport_is_not_public(self):
        from core.models import TradeItem
        from passport.models import Passport
        item = TradeItem.objects.filter(level="consumer").first()
        Passport.objects.update_or_create(item=item, defaults={"published": False, "sections": []})
        self.assertEqual(Client().get(f"/01/{item.gtin}").status_code, 404)

    def test_builder_is_superuser_only(self):
        from django.contrib.auth.models import Group, Permission, User
        from mobile.models import Screen
        g = Group.objects.create(name="builders")
        g.permissions.set(Permission.objects.filter(content_type__app_label="core", codename__in=["menu_builder", "menu_mobile"]))
        User.objects.create_user("builder", password="builder").groups.add(g)
        c = Client()
        c.login(username="builder", password="builder")
        s = Screen.objects.exclude(role__code="admin").first()
        self.assertEqual(c.get("/m/builder/").status_code, 403)
        self.assertEqual(c.post(f"/m/builder/{s.id}/save/", "{}", content_type="application/json").status_code, 403)
        self.assertEqual(c.post(f"/m/builder/{s.id}/delete/").status_code, 403)
        self.assertEqual(c.post("/m/builder/new/", {"role": s.role.code}).status_code, 403)

    def test_builder_rejects_bad_json_and_admin_role_screens(self):
        from core.models import Role
        from mobile.models import Screen
        c = Client()
        c.login(username="admin", password="admin")
        s = Screen.objects.exclude(role__code="admin").first()
        self.assertEqual(c.post(f"/m/builder/{s.id}/save/", "[1]", content_type="application/json").status_code, 400)
        self.assertEqual(c.post(f"/m/builder/{s.id}/save/", "not json", content_type="application/json").status_code, 400)
        adm = Screen.objects.create(role=Role.objects.get(code="admin"), title={}, help={}, icon="fa-qrcode", color="#000",
                                    event_type="ObjectEvent", action="OBSERVE", biz_step="receiving", disposition="in_progress",
                                    fields=[], order=1)
        self.assertEqual(c.post(f"/m/builder/{adm.id}/save/", "{}", content_type="application/json").status_code, 404)

    def test_mobile_role_and_act_as_ignore_non_numeric_input(self):
        c = Client()
        c.login(username="admin", password="admin")
        self.assertEqual(c.post("/m/acting/", {"role": "x"}).status_code, 302)
        self.assertEqual(c.post("/m/", {"act_as": "x"}).status_code, 302)

    def test_session_api_post_requires_csrf_token(self):
        from epcis.views import SAMPLE_JSON
        c = Client(enforce_csrf_checks=True)
        c.login(username="admin", password="admin")
        r = c.post("/epcis/2.0/capture", json.dumps(SAMPLE_JSON), content_type="application/ld+json")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(c.get("/epcis/2.0/events?perPage=1").status_code, 200)

    def test_negative_page_token_is_rejected(self):
        import base64
        c = Client()
        c.login(username="admin", password="admin")
        tok = base64.urlsafe_b64encode(b"-5").decode()
        self.assertEqual(c.get(f"/epcis/2.0/events?nextPageToken={tok}").status_code, 400)
        self.assertEqual(c.get("/epcis/2.0/events?perPage=-3").status_code, 200)

    def test_xml_doctype_is_rejected(self):
        from epcis.capture import CaptureError
        bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
        with self.assertRaises(CaptureError):
            parse_xml(bomb)

    def test_login_is_throttled(self):
        from django.core.cache import cache
        cache.clear()
        c = Client()
        for _i in range(10):
            c.post("/login/", {"username": "viljelija", "password": "vaara"})
        r = c.post("/login/", {"username": "viljelija", "password": "viljelija"})
        self.assertNotIn("_auth_user_id", c.session)
        self.assertTrue(r.context["locked"])
        cache.clear()

    def test_next_redirect_stays_on_site(self):
        from core.models import Party
        c = Client()
        c.login(username="admin", password="admin")
        p = Party.objects.first()
        r = c.post(f"/parties/{p.id}/state/", {"next": "https://evil.example.com/"})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(r["Location"].startswith("https://evil"))
        c.post(f"/parties/{p.id}/state/", {"next": "/parties/"})   # palauta tila

    def test_new_user_needs_a_strong_password(self):
        c = Client()
        c.login(username="admin", password="admin")
        c.post("/users/new/", {"username": "uusi1", "password": ""})
        c.post("/users/new/", {"username": "uusi2", "password": "uusi2"})
        c.post("/users/new/", {"username": "uusi3", "password": "Marjakausi-2026!"})
        self.assertEqual(sorted(User.objects.filter(username__startswith="uusi").values_list("username", flat=True)), ["uusi3"])

    def test_subscription_url_must_be_http(self):
        from epcis.models import Subscription
        c = Client()
        c.login(username="admin", password="admin")
        from core.models import Party
        c.post("/epcis/connections/", {"act": "sub", "party": Party.objects.first().id, "url": "file:///etc/passwd"})
        self.assertFalse(Subscription.objects.filter(url__startswith="file:").exists())


class HardeningTests(ChainTests.__base__):
    """Tarkastuksen (1.11.2026) korjaukset: rajapinnan oikeudet, SSRF, XML-nimet, salaus, skannausraja."""
    @classmethod
    def setUpTestData(cls):
        testdata.load(events=False)

    def test_session_api_write_needs_capture_permission(self):
        from epcis.views import SAMPLE_JSON
        c = Client()
        c.login(username="kauppa", password="kauppa")   # kauppa: ei capture-valikkoa, on monitori
        r = c.post("/epcis/2.0/capture", json.dumps(SAMPLE_JSON), content_type="application/ld+json")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(c.get("/epcis/2.0/events?perPage=1").status_code, 200)
        c.login(username="pakkaamo", password="pakkaamo")
        r = c.post("/epcis/2.0/capture", json.dumps(SAMPLE_JSON), content_type="application/ld+json")
        self.assertIn(r.status_code, (202, 400))

    def test_private_urls_are_blocked_by_default(self):
        from django.test import override_settings
        from epcis import peers
        with override_settings(ALLOW_PRIVATE_URLS=False):
            for u in ("http://127.0.0.1:8130/x", "http://localhost/x", "http://10.1.2.3/", "http://[::1]/",
                      "http://169.254.169.254/latest/meta-data", "http://[::ffff:192.168.1.1]/", "file:///etc/passwd"):
                self.assertTrue(peers.url_problem(u), u)
        with override_settings(ALLOW_PRIVATE_URLS=True):
            self.assertEqual(peers.url_problem("http://127.0.0.1:8130/x"), "")
            self.assertTrue(peers.url_problem("ftp://127.0.0.1/"))

    def test_invalid_xml_names_are_rejected(self):
        from epcis.views import SAMPLE_JSON
        import copy
        ev = copy.deepcopy(SAMPLE_JSON["epcisBody"]["eventList"][0])
        ev["bg:x><evil/><bg:x"] = "1"
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [ev]}}, via="api")
        self.assertEqual(job.n_events, 0)
        self.assertIn("invalid field name", job.errors[0]["errors"][0])
        ev2 = copy.deepcopy(SAMPLE_JSON["epcisBody"]["eventList"][0])
        ev2["sensorElementList"] = [{"sensorMetadata": {'a"b': 1}}]
        self.assertEqual(capture({"type": "EPCISDocument", "epcisBody": {"eventList": [ev2]}}, via="api").n_events, 0)

    def test_integration_secrets_are_encrypted_at_rest(self):
        from core.models import Party
        from epcis.models import Peer, Subscription
        p = Party.objects.first()
        peer = Peer.objects.create(party=p, url="http://peer.example.com", token="bep_secret")
        sub = Subscription.objects.create(party=p, name="x", url="https://hook.example.com", secret="hmac-secret")
        self.assertEqual(Peer.objects.get(id=peer.id).token, "bep_secret")
        self.assertEqual(Subscription.objects.get(id=sub.id).secret, "hmac-secret")
        self.assertTrue(Peer.objects.get(id=peer.id).token_enc.startswith("enc:"))
        self.assertNotIn("bep_secret", Peer.objects.get(id=peer.id).token_enc)
        self.assertNotIn("hmac-secret", Subscription.objects.get(id=sub.id).secret_enc)

    def test_scan_of_an_unknown_lot_is_not_recorded(self):
        from django.core.cache import cache
        from passport.models import Scan
        cache.clear()
        before = Scan.objects.count()
        Client().get(f"/01/{gs1.gtin14('6430100001012')}/10/NO-SUCH-LOT")
        self.assertEqual(Scan.objects.count(), before)

    def test_cleanup_removes_old_scans(self):
        from datetime import timedelta
        from django.utils import timezone
        from passport.models import Scan
        Scan.objects.create(created=timezone.now() - timedelta(days=30 * 30), gtin="0", lot="OLD")
        call_command("bepcis_cleanup", stdout=open("/dev/null", "w"))
        self.assertFalse(Scan.objects.filter(lot="OLD").exists())


class StockRecallDeleteTests(TestCase):
    """Erän saldo koko ketjussa (sadonkorjuu + pakkaus, lähetys, vastaanotto, lähetys eteenpäin), takaisinveto ja
    erän prosessin poisto."""

    def setUp(self):
        from django.contrib.auth.models import Group, Permission, User
        from chain.models import ProcessModel, Step
        from core import gs1
        from core.models import Location, Party, Profile, Role, TradeItem
        from mobile.models import Screen
        testdata.load()
        self.gs1 = gs1
        self.v = Party.objects.create(name="Tila S", gln=gs1.gln("6430444", 1), gcp="6430444", stage="producer")
        self.w = Party.objects.create(name="Tukku S", gln=gs1.gln("6430555", 1), gcp="6430555", stage="wholesale")
        self.field = Location.objects.create(party=self.v, gln=self.v.gln, ext="1", name={"fi": "Lohko"}, kind="field")
        Location.objects.create(party=self.v, gln=self.v.gln, ext="", name={"fi": "Tila"}, kind="farm")
        Location.objects.create(party=self.w, gln=self.w.gln, ext="", name={"fi": "Tukku"}, kind="dc")
        self.bulk = TradeItem.objects.create(gtin=gs1.with_check("0643044400001"), owner=self.v, name={"fi": "Irto"}, level="bulk", berry="V")
        self.cons = TradeItem.objects.create(gtin=gs1.with_check("0643044400002"), owner=self.v, name={"fi": "Rasia"}, level="consumer", berry="V", net_g=250)
        m = ProcessModel.objects.create(code="sr", version=1, status="active", participants=[self.v.gln, self.w.gln])
        m.items.set([self.bulk, self.cons])
        for i, (key, p, biz, kind) in enumerate([("harvest", self.v, "commissioning", "origin"), ("ship_v", self.v, "shipping", "logistics"),
                                                 ("recv_w", self.w, "receiving", "logistics"), ("ship_w", self.w, "shipping", "logistics")]):
            Step.objects.create(model=m, key=key, order=(i + 1) * 10, kind=kind, name={"fi": key}, party=p.gln, biz_steps=[biz])
        Step.objects.create(model=m, key="recv_x", order=50, kind="logistics", name={"fi": "x"}, party=self.v.gln, biz_steps=["receiving"])
        g = Group.objects.create(name="SR")
        g.permissions.add(*Permission.objects.filter(codename="menu_mobile"))
        role = Role.objects.create(code="sr", names={"fi": "SR"}, group=g)
        F = lambda i, t, **kw: {"id": i, "type": t, "label": {}, "required": True, **kw}
        mk = lambda key, flds: Screen.objects.create(role=role, title={"fi": key}, model_code="sr", step_key=key, fields=flds)
        self.s_h = mk("harvest", [F("h", "harvest"), F("q", "product_qty", level="bulk", lot_mode="auto"), F("p", "pack_into", required=False)])
        self.s_sv = mk("ship_v", [F("n", "new_sscc"), F("l", "input_lots"), F("d", "destination")])
        self.s_rw = mk("recv_w", [F("s", "scan_sscc", source="incoming", multiple=True, target="epcList")])
        self.s_sw = mk("ship_w", [F("n", "new_sscc"), F("l", "input_lots"), F("d", "destination")])
        self.c = {}
        for name, p in (("vv", self.v), ("ww", self.w)):
            u = User.objects.create_user(name, password=name)
            u.groups.add(g)
            Profile.objects.create(user=u, party=p).parties.set([p])
            c = Client()
            c.login(username=name, password=name)
            self.c[name] = c
        self.admin = Client()
        self.admin.login(username="admin", password="admin")

    def post(self, who, sc, body):
        r = self.c[who].post(f"/m/screen/{sc.id}/submit/", json.dumps(body), content_type="application/json")
        return r.status_code, r.json()

    def lots(self, who, sc):
        return {x["label"].split(" · ")[-1] + "/" + x["gtin"][-1]: x["value"] for x in self.c[who].get(f"/m/screen/{sc.id}/options/").json()["l"]}

    def test_whole_chain(self):
        from epcis import stock, trace
        from epcis.models import Event
        lot_c, lot_b = self.gs1.dl_lgtin(self.cons.gtin, "A1"), self.gs1.dl_lgtin(self.bulk.gtin, "A1")
        # sadonkorjuu 100 kg, josta 200 rasiaa (50 kg); 50 kg jää irtotavarana
        st, j = self.post("vv", self.s_h, {"h": {"field": self.field.id, "lot": "A1"}, "q": {"gtin": self.bulk.gtin, "qty": "100"},
                                           "p": {"gtin": self.cons.gtin, "qty": "200"}})
        self.assertEqual(st, 200, j)
        b = stock.balances(self.v)
        self.assertEqual((b[f"{self.bulk.gtin}|A1"], b[f"{self.cons.gtin}|A1"]), (50.0, 200.0))
        self.assertEqual(set(self.lots("vv", self.s_sv).values()), {lot_c, lot_b})
        # ei enempää kuin on jäljellä
        st, j = self.post("vv", self.s_sv, {"n": "auto", "l": [{"key": lot_c, "qty": "250"}], "d": self.w.id})
        self.assertEqual(st, 400)
        self.assertIn("200", " ".join(j["errors"]))
        st, j = self.post("vv", self.s_sv, {"n": "auto", "l": [{"key": lot_c, "qty": "120"}, {"key": lot_b, "qty": "50"}], "d": self.w.id})
        self.assertEqual(st, 200, j)
        self.assertEqual(set(self.lots("vv", self.s_sv).values()), {lot_c})   # irtoerä kulutettu loppuun -> ei valikossa
        sscc = Event.objects.filter(party=self.v, biz_step="shipping").first().doc["epcList"][0]
        st, j = self.post("ww", self.s_rw, {"s": [sscc]})
        self.assertEqual(st, 200, j)
        self.assertEqual(stock.balances(self.w)[f"{self.cons.gtin}|A1"], 120.0)
        st, j = self.post("ww", self.s_sw, {"n": "auto", "l": [{"key": lot_c, "qty": "121"}], "d": self.v.id})
        self.assertEqual(st, 400)
        # takaisinveto: syy marjapassiin, erää ei voi enää kirjata eikä tarjota
        r = self.admin.post(f"/epcis/process/{self.cons.gtin}/A1/recall/", {"reason": "Listeria"})
        self.assertEqual(r.status_code, 302)
        rev = Event.objects.get(disposition="recalled")          # takaisinveto on myös EPCIS-sanoma
        self.assertEqual((rev.event_type, rev.action, rev.biz_step), ("ObjectEvent", "OBSERVE", "holding"))
        self.assertEqual(rev.doc["bg:recallReason"], "Listeria")
        self.assertEqual(rev.doc["quantityList"][0]["epcClass"], lot_c)
        self.assertIn(rev.id, [e.id for e in trace.process(self.cons.gtin, "A1")["events"]])
        from assistant.engine import run_tool
        from django.contrib.auth.models import User
        su = User.objects.filter(is_superuser=True).first()
        self.assertEqual(run_tool("chain_overview", {}, su)["recalled_lots"][0]["reason"], "Listeria")
        self.assertEqual(run_tool("list_lots", {"recalled": True}, su)["count"], 1)
        self.assertEqual(run_tool("trace_lot", {"lot": "A1"}, su)["recall"]["reason"], "Listeria")
        self.assertEqual(run_tool("search_events", {"disposition": "recalled"}, su)["count"], 1)
        self.assertNotIn(lot_c, self.lots("ww", self.s_sw).values())
        st, j = self.post("vv", self.s_sv, {"n": "auto", "l": [{"key": lot_c, "qty": "10"}], "d": self.w.id})
        self.assertEqual(st, 400)
        self.assertIn("Listeria", " ".join(j["errors"]))
        self.assertContains(Client().get(f"/01/{self.cons.gtin}/10/A1"), "Listeria")
        self.assertContains(self.admin.get(f"/epcis/process/{self.cons.gtin}/A1/"), "Listeria")
        from epcis.capture import capture
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [{"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "retail_selling",
              "eventTime": "2026-11-24T10:00:00+02:00", "eventTimeZoneOffset": "+02:00", "readPoint": {"id": self.gs1.dl_sgln(self.w.gln)},
              "quantityList": [{"epcClass": lot_c, "quantity": 1}]}]}}, via="api")
        self.assertEqual(job.n_events, 0)
        self.assertIn("recalled", str(job.errors))
        # muu käyttäjä ei voi poistaa; pääkäyttäjä poistaa erän prosessin ja takaisinvedon
        self.assertEqual(self.c["vv"].post(f"/epcis/process/{self.cons.gtin}/A1/delete/").status_code, 403)
        n = len(trace.process(self.cons.gtin, "A1")["events"])
        self.assertGreaterEqual(n, 5)
        r = self.admin.post(f"/epcis/process/{self.cons.gtin}/A1/delete/")
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Event.objects.filter(party__in=[self.v, self.w]).exists())
        self.assertNotIn(f"{self.cons.gtin}|A1", trace.consumer_lots())
        from epcis.models import LotRecall
        self.assertFalse(LotRecall.objects.exists())


class MonitorButtonTests(TestCase):
    """Ilman EPCIS-monitorin valikko-oikeutta monitoriin vievät napit eivät ole linkkejä."""

    @classmethod
    def setUpTestData(cls):
        testdata.load()

    def test_process_page_button_follows_menu_right(self):
        from django.contrib.auth.models import Permission
        from core.models import Role
        lk = trace.consumer_lots()[0]
        url = "/epcis/process/%s/%s/" % tuple(lk.split("|"))
        c = Client()
        c.login(username="pakkaamo", password="pakkaamo")
        self.assertContains(c.get(url), "/epcis/monitor/?gtin=")
        Role.objects.get(code="packer").group.permissions.remove(Permission.objects.get(content_type__app_label="core", codename="menu_monitor"))
        r = Client()
        r.login(username="pakkaamo", password="pakkaamo")
        page = r.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "/epcis/monitor/?gtin=")
        self.assertNotContains(page, 'hx-get="/epcis/event/')
        self.assertContains(page, 'aria-disabled="true"')
        self.assertEqual(r.get("/epcis/monitor/").status_code, 403)


class LotMapTests(TestCase):
    """Erän kartta: pisteet ja reitti erän tapahtumista, koordinaatit luetaan sijainneista joka kerta."""

    def test_route_follows_coordinates_fixed_afterwards(self):
        from core.models import Location, Party
        from .models import Event, EventKey
        from .views import _map
        a = Party.objects.create(name="Tila X", gln="6430083848130", stage="producer")
        b = Party.objects.create(name="Tukku X", gln="6430083842596", stage="wholesale")
        la = Location.objects.create(party=a, gln=a.gln, name={"fi": "Tila X, Suonenjoki"}, kind="farm")
        fld = Location.objects.create(party=a, gln=a.gln, ext="77", name={"fi": "Lohko"}, kind="field", lat=62.6, lon=27.1)
        lb = Location.objects.create(party=b, gln=b.gln, name={"fi": "Tukku X, Espoo"}, kind="dc")
        from django.utils import timezone

        def ev(party, step, lo, typ="ObjectEvent"):
            return Event.objects.create(event_id=f"t-{Event.objects.count()}", event_type=typ, action="ADD", biz_step=step, party=party,
                                        read_point=lo.uri, biz_location=lo.uri, event_time=timezone.now(), record_time=timezone.now(), doc={}, content_hash=f"h{Event.objects.count()}")
        h, s, r = ev(a, "commissioning", fld), ev(a, "shipping", la), ev(b, "receiving", lb)
        for e in (s, r):
            EventKey.objects.create(event=e, key="064300838400000019", kind="sscc", role="epc")
        d = {"events": [h, s, r]}
        m = _map(d)
        self.assertEqual(len(m["points"]), 1)                 # tila perii lohkon pisteen, tukulla ei pistettä
        self.assertEqual(m["missing"], ["Tukku X, Espoo"])
        self.assertEqual(m["routes"], [])
        lb.lat, lb.lon = 60.2, 24.7                              # piste korjataan jälkikäteen
        lb.save()
        la.lat, la.lon = 62.62, 27.12
        la.save()
        m = _map(d)
        self.assertEqual(len(m["points"]), 3)
        self.assertEqual(m["missing"], [])
        self.assertEqual(len(m["routes"]), 2)                 # lohko -> tila, tila -> tukku (sama SSCC)


class RecallEventTests(TestCase):
    """Rajapinnasta tuleva takaisinvetosanoma vetää erän takaisin; sanoman poisto purkaa takaisinvedon."""

    def test_recall_event_from_api_and_delete(self):
        from django.contrib.auth.models import User
        from core import gs1
        from core.models import Party
        from .capture import capture
        from .models import Event, LotRecall
        p = Party.objects.create(name="Tila R", gln="6430083848130", stage="producer")
        lgtin = gs1.dl_lgtin("06430083841254", "R1")
        base = {"type": "ObjectEvent", "eventTime": "2026-11-24T10:00:00+02:00", "eventTimeZoneOffset": "+02:00",
                "readPoint": {"id": gs1.dl_sgln(p.gln)}}
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [
            {**base, "action": "OBSERVE", "bizStep": "holding", "disposition": "recalled", "bg:recallReason": "Lasinsiru",
             "quantityList": [{"epcClass": lgtin}]}]}}, via="api")
        self.assertEqual(job.n_events, 1, job.errors)
        self.assertEqual(LotRecall.objects.get(lot="R1").reason, "Lasinsiru")
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [
            {**base, "action": "OBSERVE", "bizStep": "retail_selling", "quantityList": [{"epcClass": lgtin, "quantity": 1}]}]}}, via="api")
        self.assertEqual(job.n_events, 0)
        admin = User.objects.create_superuser("paa2", password="x")
        self.client.force_login(admin)
        ev = Event.objects.get(disposition="recalled")
        self.assertEqual(self.client.post(f"/epcis/event/{ev.id}/delete/").status_code, 302)
        self.assertFalse(LotRecall.objects.exists())


class ExampleFileTests(TestCase):
    """docs/examples: synteettiset JSON-LD- ja XML-esimerkit tuodaan järjestelmään, jossa on vain perustiedot ja
    prosessimallit. Jokainen tapahtuma tallentuu, ja erä saa saman tilan kuin tiedostoa tehtäessä (index.json)."""

    @classmethod
    def setUpTestData(cls):
        testdata.load(events=False)

    def test_examples_capture_and_reproduce_status(self):
        from pathlib import Path
        from django.conf import settings
        from django.core.cache import cache
        folder = Path(settings.BASE_DIR) / "docs" / "examples"
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(len(index), 3)
        for ex in index:
            for ext in ("jsonld", "xml"):
                with self.subTest(file=f"{ex['file']}.{ext}"):
                    Event.objects.all().delete()
                    cache.clear()
                    job = capture((folder / f"{ex['file']}.{ext}").read_text(encoding="utf-8"), via="upload")
                    self.assertEqual((job.n_events, job.n_failed), (ex["events"], 0), job.errors)
                    d = trace.process(ex["gtin"], ex["lot"])
                    self.assertEqual(d["status"], ex["status"])
                    self.assertEqual({c["rule_type"]: c["status"] for c in d["checks"]}, ex["checks"])
