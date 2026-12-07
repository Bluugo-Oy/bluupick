# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
import testdata
import json
from copy import deepcopy

from django.test import Client, TestCase
from django.utils import translation

from core.models import Party, TradeItem
from epcis import trace

from . import engine, exchange
from . import rules as R
from .models import ProcessModel


class ProcessModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        testdata.load()

    def _lot(self, code):
        m = ProcessModel.objects.get(code=code, status="active")
        gt = m.items.first().gtin
        return next(lk for lk in trace.consumer_lots() if lk.startswith(gt + "|"))

    def test_events_fall_into_model_steps(self):
        for lk in trace.consumer_lots():
            d = trace.process(*trace.split_key(lk))
            self.assertIn(d["model"]["code"], ("fresh-berries", "frozen-berries"))
            self.assertNotIn("_other", [s["key"] for s in d["steps"]], lk)
            self.assertEqual(d["steps"][0]["key"], "harvest")
            self.assertEqual(d["events"][0].stage, "producer")

    def test_products_have_different_processes(self):
        with translation.override("en"):
            fresh = trace.process(*trace.split_key(self._lot("fresh-berries")))
            frozen = trace.process(*trace.split_key(self._lot("frozen-berries")))
        self.assertEqual(fresh["steps"][2]["label"], "Packing")
        self.assertEqual(frozen["steps"][2]["label"], "Packing and freezing")

    def test_product_without_model_uses_default_process(self):
        lk = self._lot("frozen-berries")
        for m in ProcessModel.objects.filter(code="frozen-berries"):
            m.status = "retired"
            m.save()
        d = trace.process(*trace.split_key(lk))
        self.assertEqual(d["model"]["code"], "default")
        self.assertEqual({c["key"] for c in d["checks"]}, {"gln", "chain", "cold", "hash"})

    def test_removed_step_moves_events_outside_the_model(self):
        m = ProcessModel.objects.get(code="fresh-berries", status="active")
        lk = self._lot("fresh-berries")
        defn = engine.definition(m)
        defn["steps"] = [s for s in defn["steps"] if s["key"] != "store"]
        exchange.write(m, defn)
        d = trace.process(*trace.split_key(lk))
        self.assertEqual(d["steps"][-1]["key"], "_other")
        self.assertTrue(all(e.stage == "retail" for e in d["steps"][-1]["events"]))

    def test_save_is_in_use_at_once_without_agreement(self):
        """Ei luonnosta, ehdotusta eikä hyväksyntää: tallennus on heti voimassa, myös ilman osallisia."""
        admin = Client()
        admin.login(username="admin", password="admin")
        r = admin.post("/process-models/new/", {"name": "Uusi prosessi"})
        m = ProcessModel.objects.get(code="uusi-prosessi")
        self.assertEqual((r.status_code, m.status), (302, "active"))
        body = {"name": {"fi": "Uusi prosessi"}, "participants": [], "items": [],
                "steps": [{"key": "a", "name": {"fi": "A"}}, {"key": "b", "name": {"fi": "B"}}],
                "rules": [{"key": "hash", "rule_type": "integrity"}]}
        r = admin.post(f"/process-models/{m.pk}/save/", json.dumps(body), content_type="application/json")
        self.assertTrue(r.json()["ok"])
        self.assertEqual(list(m.steps.values_list("key", flat=True)), ["a", "b"])
        self.assertEqual(m.rules.count(), 1)
        for action in ("propose", "approve", "version"):
            self.assertEqual(admin.post(f"/process-models/{m.pk}/{action}/").status_code, 404)
        self.assertEqual(admin.get(f"/process-models/{m.pk}/").status_code, 200)
        self.assertNotContains(admin.get(f"/process-models/{m.pk}/"), "all must approve")
        admin.post(f"/process-models/{m.pk}/state/")
        m.refresh_from_db()
        self.assertEqual(m.status, "retired")

    def test_step_has_one_party(self):
        """Vaiheen toimija valitaan toimijalistasta: vain sen kirjaamat tapahtumat kuuluvat vaiheeseen."""
        m = ProcessModel.objects.get(code="fresh-berries", status="active")
        lk = self._lot("fresh-berries")
        d = trace.process(*trace.split_key(lk))
        grower = d["steps"][0]["events"][0].party
        other = Party.objects.filter(stage="retail").first()   # ei kirjaa sadonkorjuuta
        defn = engine.definition(m)
        defn["steps"][0].update(party=grower.gln, biz_steps=["commissioning"])
        defn["participants"] = [g for g in defn["participants"] if g != grower.gln]
        exchange.write(m, defn)
        m.refresh_from_db()
        self.assertIn(grower.gln, m.participants)   # vaiheen toimija on aina osallinen
        self.assertEqual(m.steps.get(key="harvest").stages, [])
        self.assertEqual(trace.process(*trace.split_key(lk))["steps"][0]["key"], "harvest")
        self.assertTrue(trace.process(*trace.split_key(lk))["steps"][0]["events"])
        defn["steps"][0]["party"] = other.gln
        exchange.write(m, defn)
        self.assertFalse(trace.process(*trace.split_key(lk))["steps"][0]["events"])

    def test_packaging_follows_the_process_model(self):
        """Prosessisivun pakkausnäkymä: yksi solmu per prosessimallin vaihe mallin järjestyksessä."""
        admin = Client()
        admin.login(username="admin", password="admin")
        lk = self._lot("fresh-berries")
        d = trace.process(*trace.split_key(lk))
        nodes = trace.packaging(d)
        self.assertEqual([n["key"] for n in nodes], [s["key"] for s in d["steps"]])
        pack = next(n for n in nodes if n["key"] == "packing")
        self.assertTrue(any(ln.get("in") for ln in pack["lines"]) and any(not ln.get("in") for ln in pack["lines"]))
        m = ProcessModel.objects.get(code="fresh-berries", status="active")
        defn = engine.definition(m)
        defn["steps"] = defn["steps"][:2]
        exchange.write(m, defn)
        with translation.override("en"):
            r = admin.get("/epcis/process/%s/%s/" % trace.split_key(lk))
        self.assertEqual([n["key"] for n in r.context["packaging"]], [s["key"] for s in defn["steps"]] + ["_other"])
        self.assertNotContains(r, "roll cages to stores")

    def test_row_with_events_cannot_be_removed(self):
        """Toimija-tuote-rivi, jolla on prosessissa EPCIS-sanomia, on lukittu; tallennus ei poista sitä."""
        admin = Client()
        admin.login(username="admin", password="admin")
        m = ProcessModel.objects.get(code="fresh-berries", status="active")
        defn = engine.definition(m)
        use = engine.event_usage(defn["participants"], defn["items"])
        used_gtin = next(iter(use["items"]))
        self.assertTrue(use["parties"])
        r = admin.get(f"/process-models/{m.pk}/")
        self.assertEqual(r.context["data"]["usage"]["items"][used_gtin], use["items"][used_gtin])
        body = {**defn, "items": [g for g in defn["items"] if g != used_gtin]}
        r = admin.post(f"/process-models/{m.pk}/save/", json.dumps(body), content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn(used_gtin, engine.definition(m)["items"])
        # tuote ilman sanomia poistuu
        from core import gs1
        owner = Party.objects.get(gln=defn["participants"][0])
        free = TradeItem.objects.create(gtin=gs1.gtin14(gs1.with_check("643999900099")), owner=owner, name={"en": "New"}, level="consumer")
        if free:
            exchange.write(m, {**defn, "items": defn["items"] + [free.gtin]})
            body = engine.definition(m)
            body["items"] = [g for g in body["items"] if g != free.gtin]
            r = admin.post(f"/process-models/{m.pk}/save/", json.dumps(body), content_type="application/json")
            self.assertTrue(r.json()["ok"])

    def test_ilmd_fields_from_dropdown(self):
        """Erätietokentät valitaan valikosta: tunnetut + kirjatuista sanomista löytyneet; tyhjä valinta ei palauta oletusta."""
        opts = {o["key"] for o in R.ilmd_options()}
        self.assertTrue({"cbvmda:harvestStartDate", "bg:fieldParcelID"} <= opts)
        self.assertEqual(next(p for p in R.RULES["required_ilmd"].params if p.name == "fields").kind, "ilmd")
        ctx = {"d": {}, "events": [], "step_events": {}}
        seen = {}
        R.RULES["origin"].fn = (lambda f: (lambda c, p: seen.update(p) or f(c, p)))(R.RULES["origin"].fn)
        try:
            R.evaluate({"rule_type": "origin", "params": {"required_ilmd": []}}, {**ctx, "has_transform_step": False,
                                                                                  "d": {"harvests": [], "transforms": []}})
        finally:
            R.RULES["origin"].fn = R.origin
        self.assertEqual(seen["required_ilmd"], [])

    def test_mobile_screen_linked_to_step(self):
        """Mobiilinäyttö prosessin vaiheesta: pohja ja kentät vaiheesta, näkyy vain vaiheen toimijalle, kirjaa erätiedot."""
        from django.contrib.auth.models import User
        from chain.models import Rule
        from mobile import steps as ST
        from mobile.models import Screen
        from mobile.views import _screens_for
        m = ProcessModel.objects.get(code="fresh-berries", status="active")
        grower = Party.objects.get(name="Marjatila Kivelä")
        st = m.steps.get(key="harvest")
        st.party, st.stages = grower.gln, []
        st.save()
        Rule.objects.create(model=m, key="harvest-data", rule_type="required_ilmd", params={"step": "harvest", "fields": ["bg:pickers", "bg:variety"]})
        m.save()
        admin = Client()
        admin.login(username="admin", password="admin")
        r = admin.post("/m/builder/new/", {"model": m.code, "step": "harvest"})
        self.assertEqual(r.status_code, 302)
        sc = Screen.objects.latest("id")
        self.assertEqual((sc.model_code, sc.step_key, sc.biz_step, sc.action), (m.code, "harvest", "commissioning", "ADD"))
        types = [f["type"] for f in sc.fields]
        self.assertIn("harvest", types)
        self.assertIn("product_qty", types)
        self.assertEqual([f["key"] for f in sc.fields if f["type"] == "lot_data"], ["bg:pickers"])   # lajike tulee sadonkorjuukentästä
        self.assertIn("bg:pickers", ST.required_ilmd(m, st))
        # näkyy vain vaiheen toimijana kirjaavalle
        viljelija, pakkaamo = User.objects.get(username="viljelija"), User.objects.get(username="pakkaamo")
        sc.role = viljelija.groups.first().role
        sc.save()
        self.assertIn(sc, _screens_for(viljelija))
        pakkaamo.groups.add(viljelija.groups.first())
        self.assertNotIn(sc, _screens_for(User.objects.get(username="pakkaamo")))
        # tuotteet prosessista, kirjaus erätiedoilla
        c = Client()
        c.login(username="viljelija", password="viljelija")
        opts = c.get(f"/m/screen/{sc.id}/options/").json()
        pq = next(f for f in sc.fields if f["type"] == "product_qty")
        gtins = {o["value"] for o in opts[pq["id"]]}
        self.assertTrue(gtins and gtins <= set(m.items.values_list("gtin", flat=True)))
        hv = next(f for f in sc.fields if f["type"] == "harvest")
        ld = next(f for f in sc.fields if f["type"] == "lot_data")
        # erä on käyttäjän antama ja pakollinen; lajike tulee tuotteen tiedoista
        TradeItem.objects.filter(gtin=sorted(gtins)[0]).update(attrs={"variety": "Polka"})
        body = {pq["id"]: {"gtin": sorted(gtins)[0], "qty": "50"}, hv["id"]: {"field": (opts[hv["id"]] or [{}])[0].get("value"), "lot": "T-1"},
                ld["id"]: "6"}
        r = c.post(f"/m/screen/{sc.id}/submit/", json.dumps(body), content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        ev = r.json()["event"]
        self.assertEqual((ev["bizStep"], ev["action"], ev["ilmd"]["bg:pickers"], ev["ilmd"]["bg:variety"]), ("commissioning", "ADD", "6", "Polka"))
        # vaiheen muutos näkyy näytössä heti
        st.biz_steps = ["inspecting"]
        st.save()
        self.assertEqual(ST.shape(sc)["biz_step"], "inspecting")

    def test_user_records_only_own_steps_and_sees_whole_process(self):
        """Kirjaa tapahtumia: vain omat vaiheet; mukana yhdessäkin vaiheessa -> koko prosessi; pääkäyttäjä kaikki."""
        from django.contrib.auth.models import User
        from core.models import Party as P
        m = ProcessModel.objects.get(code="fresh-berries", status="active")
        grower = P.objects.get(name="Marjatila Kivelä")
        packer = P.objects.get(name="Savon Marjapakkaamo Oy")
        for key, party in (("harvest", grower), ("packing", packer)):
            st = m.steps.get(key=key)
            st.party, st.stages = party.gln, []
            st.save()
        m.participants = [packer.gln, grower.gln]   # muut toimijat eivät ole mukana
        m.save()
        c = Client()
        c.login(username="pakkaamo", password="pakkaamo")
        keys = [st.key for st in c.get(f"/epcis/capture/?model={m.code}").context["steps"]]
        self.assertEqual(keys, ["packing"])   # vain oma vaihe
        r = c.get(f"/epcis/capture/?model={m.code}&step=harvest")
        self.assertIsNone(r.context["ex"])   # toisen vaihetta ei voi valita
        admin = Client()
        admin.login(username="admin", password="admin")
        self.assertIn("harvest", [st.key for st in admin.get(f"/epcis/capture/?model={m.code}").context["steps"]])
        # koko prosessi näkyy osalliselle, ei muille
        from epcis.views import _models_for
        self.assertIn(m, _models_for(User.objects.get(username="pakkaamo")))
        self.assertNotIn(m, _models_for(User.objects.get(username="kauppa")))
        lk = self._lot("fresh-berries")
        g, lot = trace.split_key(lk)
        page = c.get(f"/epcis/process/{g}/{lot}/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, m.label)   # otsikko = prosessimallin nimi kuten listassa
        self.assertTrue(all(not e["hidden"] for lane in page.context["lanes"] for e in lane["events"]))

    def test_model_from_another_system_does_not_overwrite_our_own(self):
        m = ProcessModel.objects.get(code="fresh-berries")
        doc = json.loads(json.dumps(exchange.export(m)))
        doc["definition"]["name"] = {"en": "Theirs"}
        same, what = exchange.import_doc(doc)
        self.assertEqual((same.pk, what), (m.pk, "kept"))
        m.delete()
        new, what = exchange.import_doc(doc)
        self.assertEqual((what, new.origin, new.status), ("created", "imported", "active"))
        doc["definition"]["name"] = {"en": "Theirs 2"}
        doc["active"] = False
        upd, what = exchange.import_doc(doc)
        self.assertEqual((upd.pk, what, upd.status, upd.name), (new.pk, "updated", "retired", {"en": "Theirs 2"}))
        old = deepcopy(doc)   # vanha /1-muoto hyväksyntöineen käy, hyväksynnät ohitetaan
        old.update({"format": "bluugo-process-model/1", "status": "agreed", "approvals": {"x": {}}})
        old.pop("active")
        self.assertEqual(exchange.import_doc(old)[0].status, "active")

    def test_event_target_found_only_for_process_parties_and_products(self):
        from epcis.models import Event
        idx = engine.target_index()
        sale = Event.objects.filter(biz_step="retail_selling").select_related("party").first()
        self.assertIsNone(engine.target_problem(sale, idx))
        # toimija poistetaan prosesseista -> kohdetta ei löydy
        for m in ProcessModel.objects.all():
            m.participants = [g for g in m.participants if g != sale.party.gln]
            m.save()
        note = engine.target_problem(sale, engine.target_index())
        self.assertIn(sale.party.name, note)
        # tuote poistetaan prosesseista
        for m in ProcessModel.objects.all():
            m.items.clear()
        self.assertIsNotNone(engine.target_problem(sale, engine.target_index()))
        self.assertNotIn(sale.party.name, engine.target_problem(sale, engine.target_index()))
        c = Client()
        c.cookies["django_language"] = "en"
        c.login(username="admin", password="admin")
        self.assertContains(c.get("/epcis/monitor/"), "Target not found")

    def test_internal_processes_are_removed(self):
        c = Client()
        c.login(username="admin", password="admin")
        self.assertEqual(c.get("/process-models/internal/fresh-berries/packing/").status_code, 404)
        self.assertNotContains(c.get("/process-models/"), "pm-internal")
        self.assertFalse(hasattr(engine, "internal_for"))

    def test_permissions(self):
        n = ProcessModel.objects.get(code="fresh-berries", status="active")
        c = Client()
        c.login(username="pakkaamo", password="pakkaamo")
        self.assertEqual(c.get("/process-models/").status_code, 200)
        self.assertEqual(c.get(f"/process-models/{n.pk}/").status_code, 200)
        r = c.post(f"/process-models/{n.pk}/save/", json.dumps(engine.definition(n)), content_type="application/json")
        self.assertEqual(r.status_code, 403)
        admin = Client()
        admin.login(username="admin", password="admin")
        r = admin.post(f"/process-models/{n.pk}/save/", json.dumps(engine.definition(n)), content_type="application/json")
        self.assertTrue(r.json()["ok"])   # käytössä olevaa mallia voi muokata, ei lukitusta

    def test_pages_render_in_all_languages(self):
        c = Client()
        c.login(username="admin", password="admin")
        m = ProcessModel.objects.get(code="fresh-berries", status="active")
        for lang in ("fi", "en", "sv", "de"):
            c.cookies["django_language"] = lang
            for url in ("/process-models/", f"/process-models/{m.pk}/"):
                self.assertEqual(c.get(url).status_code, 200, (lang, url))

    def test_rules_do_not_depend_on_product_kind(self):
        """Ei-marjatuote: sama sääntökirjasto toimii, vaikka tuotteella ei ole sadonkorjuuta eikä sertifikaattia."""
        from chain import rules as R
        d = trace.process(*trace.split_key(self._lot("fresh-berries")))
        d = dict(d, harvests=[], transforms=[])
        ctx = {"d": d, "item": None, "events": d["events"], "step_events": {s["key"]: s["events"] for s in d["steps"]},
               "step_names": {}, "has_transform_step": False}
        for t in R.RULES:
            R.evaluate({"rule_type": t, "severity": "warn"}, ctx)   # ei kaadu
        self.assertEqual(R.evaluate({"rule_type": "certification"}, ctx), None)
        self.assertEqual(R.evaluate({"rule_type": "origin", "severity": "fail"}, ctx)["status"], "fail")


class _Ev:
    """Kevyt tapahtuma engine.assign- ja sääntötesteihin: toimija, bizStep, lähetyksen vastaanottaja (GLN),
    tapahtuman sisältö (doc) ja SSCC-avaimet."""
    def __init__(self, gln, biz, dest="", etype="ObjectEvent", action="OBSERVE", doc=None, ssccs=()):
        self.party = type("P", (), {"gln": gln, "id": int(gln[-4:]), "name": gln})()
        self.party_id = self.party.id
        self.biz_step, self.event_type, self.action, self.stage, self.dest_gln, self.temp_alert = biz, etype, action, "", dest, False
        self.doc = doc or {}
        ks = [type("K", (), {"kind": "sscc", "key": x})() for x in ssccs]
        self.keys = type("Q", (), {"all": lambda _s: ks})()


class BranchingRouteTests(TestCase):
    """Haarautuva prosessi: viljelijältä tukkuun tai suoraan kauppaan, tukusta terminaaliin tai suoraan kauppaan."""
    V, W, T, K = "6400000000017", "6400000000024", "6400000000031", "6400000000048"

    def _defn(self):
        S = lambda key, party, biz, nxt=(): {"key": key, "name": {"en": key}, "party": party, "biz_steps": [biz], "next": list(nxt)}
        return engine._norm({"steps": [
            S("harvest", self.V, "commissioning"), S("ship_v", self.V, "shipping", ["recv_w", "recv_k"]),
            S("recv_w", self.W, "receiving"), S("ship_w", self.W, "shipping", ["recv_t", "recv_k"]),
            S("recv_t", self.T, "receiving"), S("ship_t", self.T, "shipping"),
            S("recv_k", self.K, "receiving"), S("sale", self.K, "retail_selling")], "rules": []})

    def _states(self, events):
        return {s["key"]: s["state"] for s in engine.assign(self._defn(), events)}

    def test_edges_default_to_order_and_branch(self):
        E = engine.edges(self._defn()["steps"])
        self.assertEqual(E["harvest"], ["ship_v"])
        self.assertEqual(E["ship_v"], ["recv_w", "recv_k"])
        self.assertEqual(E["ship_t"], ["recv_k"])        # tyhjä next = järjestyksessä seuraava (yhtymä kauppaan)
        self.assertEqual(E["sale"], [])

    def test_nothing_recorded_keeps_every_step_waiting(self):
        self.assertNotIn("skipped", self._states([]).values())

    def test_direct_to_store_skips_wholesaler_and_terminal(self):
        st = self._states([_Ev(self.V, "commissioning"), _Ev(self.V, "shipping", self.K)])
        self.assertEqual(st["recv_k"], "pending")
        for k in ("recv_w", "ship_w", "recv_t", "ship_t"):
            self.assertEqual(st[k], "skipped", k)

    def test_via_wholesaler_straight_to_store_skips_terminal(self):
        st = self._states([_Ev(self.V, "shipping", self.W), _Ev(self.W, "receiving"), _Ev(self.W, "shipping", self.K)])
        self.assertEqual(st["recv_t"], "skipped")
        self.assertEqual(st["ship_t"], "skipped")
        self.assertIn(st["recv_k"], ("pending", "optional"))

    def test_lot_split_at_wholesaler_keeps_both_branches(self):
        st = self._states([_Ev(self.V, "shipping", self.W), _Ev(self.W, "receiving"),
                           _Ev(self.W, "shipping", self.K), _Ev(self.W, "shipping", self.T)])
        self.assertEqual(st["recv_t"], "pending")
        self.assertEqual(st["recv_k"], "pending")
        self.assertNotIn("skipped", st.values())

    def test_missing_step_on_route_still_waits(self):
        st = self._states([_Ev(self.V, "shipping", self.W), _Ev(self.W, "shipping", self.K)])
        self.assertEqual(st["recv_w"], "pending")     # tukun vastaanotto puuttuu reitiltä: odottaa, ei ohitettu

    def test_next_parties_skip_own_steps(self):
        steps = self._defn()["steps"]
        self.assertEqual(engine.next_parties(steps, "harvest"), [self.W, self.K])
        self.assertEqual(engine.next_parties(steps, "ship_w"), [self.T, self.K])
        self.assertEqual(engine.prev_parties(steps, "recv_k"), [self.V, self.W, self.T])

    def test_flow_edges_mark_route_taken(self):
        steps = engine.assign(self._defn(), [_Ev(self.V, "shipping", self.K)])
        on = {(e["a"], e["b"]): e["on"] for e in engine.flow_edges(steps)}
        self.assertTrue(on[("ship_v", "recv_k")])
        self.assertFalse(on[("ship_v", "recv_w")])
        self.assertFalse(on[("ship_w", "recv_k")])

    def test_step_before_on_skipped_branch_is_not_a_deviation(self):
        steps = engine.assign(self._defn(), [_Ev(self.V, "shipping", self.K), _Ev(self.K, "receiving")])
        ctx = {"d": {"steps": steps}, "step_events": {s["key"]: s["events"] for s in steps},
               "step_names": {s["key"]: s["label"] for s in steps}}
        self.assertEqual(R.step_before(ctx, {"step": "recv_w", "then": "recv_k"})[0], "na")

    def test_pallet_assembly_belongs_to_the_step_that_ships_it(self):
        """Mobiilin lähetys: ensin lava + erät (AggregationEvent ADD packing), sitten lähetys. Kokoaminen kuuluu
        lähetysvaiheeseen saman SSCC:n perusteella, ei "mallin ulkopuolisiin"."""
        S = "https://id.gs1.org/00/364000000000000017"
        agg = _Ev(self.V, "packing", etype="AggregationEvent", action="ADD", doc={"parentID": S})
        steps = engine.assign(self._defn(), [_Ev(self.V, "commissioning"), agg, _Ev(self.V, "shipping", self.W, doc={"epcList": [S]})])
        by = {s["key"]: s for s in steps}
        self.assertNotIn("_other", by)
        self.assertEqual(by["ship_v"]["n"], 2)
        # toisen toimijan kokoama lava ei kuulu viljelijän lähetykseen
        agg2 = _Ev(self.W, "packing", etype="AggregationEvent", action="ADD", doc={"parentID": S})
        steps = engine.assign(self._defn(), [_Ev(self.V, "shipping", self.W, doc={"epcList": [S]}), agg2])
        self.assertIn("_other", {s["key"] for s in steps})

    def test_route_rule_allows_a_pallet_to_continue_as_it_is(self):
        """Terminaali lähettää vastaanottamansa lavan sellaisenaan kauppaan: sama SSCC on lähetetty kahdelle
        vastaanottajalle, ja kumpikin vastaanotto on reitin mukainen. Väärä vastaanottaja on poikkeama."""
        S = "https://id.gs1.org/00/364000000000000017"
        defn = self._defn()
        evs = [_Ev(self.V, "shipping", self.W, ssccs=[S]), _Ev(self.W, "receiving", ssccs=[S]),
               _Ev(self.W, "shipping", self.T, ssccs=[S]), _Ev(self.T, "receiving", ssccs=[S]),
               _Ev(self.T, "shipping", self.K, ssccs=[S]), _Ev(self.K, "receiving", ssccs=[S])]
        ctx = lambda events: {"d": {"model": defn, "steps": engine.assign(defn, events)}, "events": events}
        self.assertEqual(R.route(ctx(evs), {})[0], "ok")
        wrong = evs[:2] + [_Ev(self.K, "receiving", ssccs=[S])]   # lähetetty tukkuun, kauppa vastaanotti
        self.assertEqual(R.route(ctx(wrong), {})[0], "bad")

    def test_route_rule_ignores_missing_shipment_of_the_sender(self):
        """Tukun lähetys puuttuu: terminaalin vastaanotossa lähettäjä on tukku, joten sitä ei verrata terminaalin
        omaan lähetykseen kauppaan. Lähettäjän lähetys väärälle vastaanottajalle on edelleen poikkeama."""
        S = "https://id.gs1.org/00/364000000000000017"
        defn = self._defn()
        def ev(gln, biz, dest="", src=""):
            e = _Ev(gln, biz, dest, ssccs=[S])
            e.source_gln = src
            return e
        ctx = lambda events: {"d": {"model": defn, "steps": engine.assign(defn, events)}, "events": events}
        evs = [ev(self.V, "shipping", self.W, self.V), ev(self.W, "receiving", src=self.V),
               ev(self.T, "receiving", src=self.W), ev(self.T, "shipping", self.K, self.T), ev(self.K, "receiving", src=self.T)]
        self.assertEqual(R.route(ctx(evs), {})[0], "ok")
        wrong = evs[:2] + [ev(self.W, "shipping", self.K, self.W)] + evs[2:]   # tukku lähetti kauppaan, terminaali vastaanotti
        self.assertEqual(R.route(ctx(wrong), {})[0], "bad")

    def test_line_colours_saved_and_shown_on_edges(self):
        """Valinnaisen reitin korostus: viivan väri tallentuu (vain kelvolliset värit tunnettuihin vaiheisiin) ja kulkee
        prosessinäkymän yhdysviivoihin."""
        testdata.load()
        m = ProcessModel.objects.create(code="colour-test", version=1, status="active")
        d = self._defn()
        d["steps"][1]["next_colors"] = {"recv_w": "#E53935", "recv_k": "red", "nope": "#000000"}
        exchange.write(m, d)
        got = {s["key"]: s["next_colors"] for s in engine.definition(m)["steps"]}
        self.assertEqual(got["ship_v"], {"recv_w": "#e53935"})
        self.assertEqual(got["harvest"], {})
        steps = engine.assign(engine.definition(m), [_Ev(self.V, "shipping", self.W)])
        by = {(e["a"], e["b"]): e for e in engine.flow_edges(steps)}
        self.assertEqual(by[("ship_v", "recv_w")]["color"], "#e53935")
        self.assertNotIn("color", by[("ship_v", "recv_k")])

    def test_next_is_saved_and_unknown_keys_dropped(self):
        testdata.load()
        m = ProcessModel.objects.create(code="branch-test", version=1, status="active")
        d = self._defn()
        d["steps"][1]["next"] = ["recv_w", "recv_k", "nope", "ship_v"]
        exchange.write(m, d)
        got = {s["key"]: s["next"] for s in engine.definition(m)["steps"]}
        self.assertEqual(got["ship_v"], ["recv_w", "recv_k"])
        self.assertEqual(got["harvest"], [])
        self.assertEqual(exchange.project(engine.definition(m))["steps"][1]["next"], ["recv_w", "recv_k"])


class HarvestPackTests(TestCase):
    """Sadonkorjuu pakataan heti kuluttajapakkauksiin: yksi mobiilikirjaus tekee sadonkorjuun (irtoerä, kg) ja
    pakkausmuunnoksen (sama eränumero kuluttajapakkauksena, kpl). Molemmat kuuluvat prosessin sadonkorjuuvaiheeseen."""

    def test_harvest_and_pack_creates_two_events_and_a_passport_lot(self):
        from django.contrib.auth.models import User
        from core import gs1
        from core.models import Location, Profile, Role
        from mobile.models import Screen
        from .models import Step
        testdata.load()
        v = Party.objects.create(name="Tila H", gln=gs1.gln("6430333", 1), gcp="6430333", stage="producer")
        field = Location.objects.create(party=v, gln=v.gln, ext="1", name={"fi": "Lohko"}, kind="field")
        Location.objects.create(party=v, gln=v.gln, ext="", name={"fi": "Tila"}, kind="farm")
        bulk = TradeItem.objects.create(gtin=gs1.with_check("0643033300001"), owner=v, name={"fi": "Irto"}, level="bulk", berry="Verdi")
        cons = TradeItem.objects.create(gtin=gs1.with_check("0643033300002"), owner=v, name={"fi": "Rasia"}, level="consumer", berry="Verdi", net_g=250)
        m = ProcessModel.objects.create(code="hp", version=1, status="active", participants=[v.gln])
        m.items.set([bulk, cons])
        Step.objects.create(model=m, key="harvest", order=10, kind="origin", name={"fi": "Sadonkorjuu"}, party=v.gln, biz_steps=["commissioning"])
        Step.objects.create(model=m, key="ship", order=20, name={"fi": "Lähetys"}, party=v.gln, biz_steps=["shipping"])
        role = Role.objects.create(code="vh", names={"fi": "V"}, group=__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.create(name="VH"),
                                   steps=["hp/harvest"])
        role.group.permissions.add(*__import__("django.contrib.auth.models", fromlist=["Permission"]).Permission.objects.filter(codename="menu_mobile"))
        sc = Screen.objects.create(role=role, title={"fi": "S"}, model_code="hp", step_key="harvest", event_type="ObjectEvent", action="ADD", biz_step="commissioning",
                                   fields=[{"id": "h", "type": "harvest", "label": {}, "required": True},
                                           {"id": "q", "type": "product_qty", "label": {}, "required": True, "level": "bulk", "lot_mode": "auto"},
                                           {"id": "p", "type": "pack_into", "label": {}, "required": True}])
        u = User.objects.create_user("vh", password="vh")
        u.groups.add(role.group)
        Profile.objects.create(user=u, party=v).parties.set([v])
        c = Client()
        c.login(username="vh", password="vh")
        body = {"h": {"field": field.id, "date": "2026-11-24", "lot": "H-1"}, "q": {"gtin": bulk.gtin, "qty": "50"}, "p": {"gtin": cons.gtin, "qty": "300"}}
        r = c.post(f"/m/screen/{sc.id}/submit/", json.dumps(body), content_type="application/json")
        self.assertEqual(r.status_code, 400)   # 300 × 250 g > 50 kg
        body["p"]["qty"] = "200"
        r = c.post(f"/m/screen/{sc.id}/submit/", json.dumps(body), content_type="application/json")
        self.assertTrue(r.json()["ok"], r.json())
        from epcis.models import Event
        t = Event.objects.get(event_type="TransformationEvent", party=v)
        self.assertEqual(t.doc["outputQuantityList"], [{"epcClass": gs1.dl_lgtin(cons.gtin, "H-1"), "quantity": 200}])
        self.assertEqual(t.doc["ilmd"]["cbvmda:harvestStartDate"], "2026-11-24")
        lk = f"{cons.gtin}|H-1"
        self.assertIn(lk, trace.consumer_lots())
        self.assertNotIn(f"{bulk.gtin}|H-1", trace.consumer_lots())
        d = trace.process(cons.gtin, "H-1")
        self.assertEqual({s["key"]: s["n"] for s in d["steps"]}.get("harvest"), 2)
        self.assertNotIn("_other", {s["key"] for s in d["steps"]})
