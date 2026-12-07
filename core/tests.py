# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
import testdata
import json
from io import StringIO

from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from core import gs1
from core.models import Location, Party, TradeItem
from epcis.capture import capture
from mobile.models import Screen

NEW_GLN = gs1.with_check("643099900001")
NEW_GTIN = gs1.with_check("0643099900002")


class MasterDataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        testdata.load()

    def client_for(self, user):
        c = Client()
        c.login(username=user, password=user)
        return c

    def _party_post(self, **kw):
        d = {"name": "Testitila Oy", "gln": NEW_GLN, "gcp": "6430999", "stage": "producer", "city": "Kuopio",
             "location_kind": "farm", "public": "on"}
        d.update(kw)
        return d

    def test_create_party_validates_gln(self):
        c = self.client_for("admin")
        r = c.post("/parties/new/", self._party_post(gln="6430999000010"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Party.objects.filter(name="Testitila Oy").exists())
        r = c.post("/parties/new/", self._party_post())
        self.assertEqual(r.status_code, 302)
        p = Party.objects.get(gln=NEW_GLN)
        self.assertTrue(p.active)
        self.assertTrue(Location.objects.filter(party=p, gln=NEW_GLN, kind="farm").exists())
        self.assertTrue(p.deletable)
        r = c.post(f"/parties/{p.pk}/delete/")
        self.assertFalse(Party.objects.filter(pk=p.pk).exists())

    def test_party_gln_change_follows_to_locations_and_steps(self):
        """Toimijan GLN:n vaihto: sijainnit (toimijan GLN:llä), prosessimallin vaiheet ja osalliset seuraavat, jotta
        prosessikuva näyttää aina toimijan nykyisen tunnisteen. Sijainnin oma GLN ei muutu."""
        from chain.models import ProcessModel, Step
        from core import gs1
        p = Party.objects.create(name="Tila X", gln=gs1.gln("6430001", 1), gcp="6430001", stage="producer")
        own = gs1.gln("6430001", 9)
        Location.objects.create(party=p, gln=p.gln, ext="", name={"fi": "Tila"}, kind="farm")
        Location.objects.create(party=p, gln=own, ext="", name={"fi": "Oma"}, kind="field")
        m = ProcessModel.objects.create(code="gln-test", version=1, status="active", participants=[p.gln])
        Step.objects.create(model=m, key="s1", order=10, name={"fi": "Vaihe"}, party=p.gln, biz_steps=["commissioning"])
        c = self.client_for("admin")
        new = gs1.gln("6430002", 1)
        r = c.post(f"/parties/{p.pk}/", {"name": "Tila X", "gln": new, "gcp": "6430002", "stage": "producer", "public": "on", "active": "on"})
        self.assertEqual(r.status_code, 302, r.content[:300])
        p.refresh_from_db()
        self.assertEqual(p.gln, new)
        self.assertEqual(Step.objects.get(key="s1").party, new)
        self.assertEqual(ProcessModel.objects.get(code="gln-test").participants, [new])
        self.assertEqual(set(Location.objects.filter(party=p).values_list("gln", flat=True)), {new, own})

    def test_party_with_data_can_only_be_deactivated(self):
        c = self.client_for("admin")
        p = Party.objects.get(name="Kauppakulma Oy")
        self.assertFalse(p.deletable)
        c.post(f"/parties/{p.pk}/delete/")
        self.assertTrue(Party.objects.filter(pk=p.pk).exists())
        # GLN on lukittu: muutos ei mene läpi
        c.post(f"/parties/{p.pk}/", self._party_post(name="Kauppakulma Oy", gln=NEW_GLN, stage="retail", active="1"))
        p.refresh_from_db()
        self.assertNotEqual(p.gln, NEW_GLN)
        c.post(f"/parties/{p.pk}/state/")
        p.refresh_from_db()
        self.assertFalse(p.active)
        # ei aktiivista toimijaa ei tarjota vastaanottajaksi mobiilissa
        grower = self.client_for("viljelija")
        ship = Screen.objects.get(role__code="producer", biz_step="shipping")
        packer = Party.objects.get(name="Savon Marjapakkaamo Oy")
        self.assertIn(packer.id, [x["value"] for x in grower.get(f"/m/screen/{ship.id}/options/").json()["d1"]])
        packer.active = False
        packer.save()
        self.assertNotIn(packer.id, [x["value"] for x in grower.get(f"/m/screen/{ship.id}/options/").json()["d1"]])
        # saapuva sanoma otetaan vastaan, mutta siitä huomautetaan
        loc = p.locations.first()
        ev = {"type": "ObjectEvent", "eventTime": "2026-10-27T10:00:00.000+02:00", "eventTimeZoneOffset": "+02:00",
              "action": "OBSERVE", "bizStep": "inspecting", "readPoint": {"id": loc.uri}, "bizLocation": {"id": loc.uri},
              "quantityList": [{"epcClass": gs1.dl_lgtin(TradeItem.objects.filter(level="consumer").first().gtin, "X1"), "quantity": 1}]}
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [ev]}}, via="api")
        self.assertEqual(job.n_events, 1)
        self.assertTrue(any("inactive party" in w["warning"] for w in job.warnings))

    def test_inactive_party_user_cannot_record(self):
        p = Party.objects.get(name="Kauppakulma Oy")
        p.active = False
        p.save()
        c = self.client_for("kauppa")
        s = Screen.objects.filter(role__code="retail").first()
        self.assertIn("error", c.get(f"/m/screen/{s.id}/options/").json())
        r = c.post(f"/m/screen/{s.id}/submit/", json.dumps({}), content_type="application/json")
        self.assertFalse(r.json()["ok"])

    def test_authority_cannot_edit_parties(self):
        c = self.client_for("valvoja")
        self.assertEqual(c.get("/parties/").status_code, 200)
        self.assertEqual(c.get("/parties/new/").status_code, 403)

    def test_products_create_deactivate_delete(self):
        c = self.client_for("pakkaamo")
        packer = Party.objects.get(name="Savon Marjapakkaamo Oy")
        other = Party.objects.exclude(pk=packer.pk).filter(stage="producer").first()
        post = {"name_fi": "Testimarja 100 g", "name_en": "Test berry 100 g", "gtin": NEW_GTIN, "owner": other.pk,
                "level": "consumer", "berry": "lingonberry", "net_g": "100", "temp_class": "fresh", "shelf_days": "7"}
        r = c.post("/products/new/", post)
        self.assertEqual(r.status_code, 302)
        it = TradeItem.objects.get(gtin=NEW_GTIN)
        self.assertEqual(it.owner, packer)              # toimija luo tuotteita vain omiin nimiinsä
        self.assertEqual(it.image, "img/berries/generic.svg")
        self.assertTrue(it.deletable)
        # vieraan omistajan tuotetta ei voi muokata
        foreign = TradeItem.objects.exclude(owner=packer).first()
        self.assertEqual(c.get(f"/products/{foreign.pk}/").status_code, 403)
        # ei aktiivinen tuote ei näy mobiilin tuotelistassa eikä sitä voi kirjata
        c.post(f"/products/{it.pk}/state/")
        it.refresh_from_db()
        self.assertFalse(it.active)
        pack = Screen.objects.get(role__code="packer", event_type="TransformationEvent")
        opts = c.get(f"/m/screen/{pack.id}/options/").json()
        self.assertNotIn(it.gtin, [x["value"] for x in opts["q1"]])
        c.post(f"/products/{it.pk}/delete/")
        self.assertFalse(TradeItem.objects.filter(pk=it.pk).exists())

    def test_product_with_events_can_only_be_deactivated(self):
        c = self.client_for("admin")
        it = TradeItem.objects.filter(level="consumer").first()
        self.assertGreater(it.usage()["events"], 0)
        c.post(f"/products/{it.pk}/delete/")
        self.assertTrue(TradeItem.objects.filter(pk=it.pk).exists())
        gtin = it.gtin
        c.post(f"/products/{it.pk}/", {"name_en": "Renamed", "gtin": NEW_GTIN, "owner": it.owner_id, "level": it.level,
                                       "berry": it.berry, "active": "1"})
        it.refresh_from_db()
        self.assertEqual(it.gtin, gtin)                 # GTIN on lukittu
        self.assertEqual(it.name, {"en": "Renamed"})
        self.assertTrue(it.active)

    def test_locations_create_edit_and_delete(self):
        """Sijainti tehdään aina toimijalle; toimijalla voi olla monta sijaintia, kullakin oma GLN tai laajennus."""
        c = self.client_for("admin")
        p = Party.objects.get(name="Kauppakulma Oy")
        base = {"party": p.pk, "kind": "field", "name_fi": "Lohko 7", "name_en": "Parcel 7", "ext": "L7"}
        self.assertEqual(c.post("/locations/new/", {**base, "name_fi": "", "name_en": ""}).status_code, 200)   # nimi pakollinen
        self.assertEqual(c.post("/locations/new/", {**base, "gln": "6430999000010"}).status_code, 200)       # tarkiste väärin
        r = c.post("/locations/new/", base)   # tyhjä GLN = toimijan GLN
        self.assertEqual(r.status_code, 302)
        lo = Location.objects.get(party=p, ext="L7")
        self.assertEqual((lo.gln, lo.active, lo.label), (p.gln, True, "Lohko 7"))
        self.assertEqual(c.post("/locations/new/", base).status_code, 200)   # sama GLN + laajennus toiselle
        r = c.post(f"/locations/{lo.pk}/", {**base, "name_fi": "Lohko 7 B", "lat": "62,9", "lon": "27.6", "active": "1"})
        lo.refresh_from_db()
        self.assertEqual((lo.label, lo.lat, lo.lon), ("Lohko 7 B", 62.9, 27.6))
        self.assertContains(c.get("/parties/?tab=locations&q=lohko"), "Lohko 7 B")
        self.assertContains(c.get(f"/parties/{p.pk}/"), "Lohko 7 B")
        self.assertTrue(lo.deletable)
        c.post(f"/locations/{lo.pk}/delete/")
        self.assertFalse(Location.objects.filter(pk=lo.pk).exists())
        self.assertEqual(self.client_for("valvoja").get("/locations/new/").status_code, 403)

    def test_location_area_from_text_or_geojson(self):
        """Alue annetaan piirtämällä (GeoJSON kenttään) tai kirjoittamalla koordinaattiparit; keskipiste karttapisteeksi."""
        from core import geo
        c = self.client_for("admin")
        p = Party.objects.get(name="Kauppakulma Oy")
        base = {"party": p.pk, "kind": "field", "name_fi": "Lohko 9", "ext": "L9"}
        r = c.post("/locations/new/", {**base, "area": "61,50, 23,76\n61.51, 23.77\n61.50, 23.78"})
        self.assertEqual(r.status_code, 302)
        lo = Location.objects.get(ext="L9")
        self.assertEqual(lo.area["type"], "Polygon")
        self.assertEqual(lo.area["coordinates"][0][0], [23.76, 61.5])          # GeoJSON: pituus, leveys
        self.assertEqual(lo.area["coordinates"][0][0], lo.area["coordinates"][0][-1])   # suljettu rengas
        self.assertAlmostEqual(lo.lat, 61.503333, places=5)
        drawn = '{"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[24,60],[24.1,60],[24.1,60.1],[24,60]]]}}'
        c.post(f"/locations/{lo.pk}/", {**base, "area": drawn, "lat": "60.05", "lon": "24.05", "active": "1"})
        lo.refresh_from_db()
        self.assertEqual((lo.area["coordinates"][0][1], lo.lat), ([24.1, 60.0], 60.05))
        for bad in ("61.5, 23.7\n61.6, 23.8", "{\"type\": \"Point\", \"coordinates\": [24, 60]}", "95, 24\n60, 24\n61, 25", "pelto"):
            r = c.post(f"/locations/{lo.pk}/", {**base, "area": bad, "active": "1"})
            self.assertEqual(r.status_code, 200, bad)
            self.assertTrue(r.context["errors"].get("area"), bad)
        c.post(f"/locations/{lo.pk}/", {**base, "area": "", "active": "1"})
        lo.refresh_from_db()
        self.assertIsNone(lo.area)
        self.assertEqual(geo.parse_area('{"type":"MultiPolygon","coordinates":[[[[24,60],[24.1,60],[24.1,60.1]]],[[[25,61],[25.1,61],[25.1,61.1]]]]}')["type"], "MultiPolygon")
        self.assertContains(c.get(f"/locations/{lo.pk}/"), "area-map")

    def test_locations_on_the_map(self):
        """Kolmas välilehti: kartalla vain sijainnit, joille on annettu piste tai alue; suodattimet rajaavat."""
        c = self.client_for("admin")
        p = Party.objects.get(name="Kauppakulma Oy")
        Location.objects.create(party=p, gln=p.gln, ext="A1", kind="field", name={"fi": "Alueellinen"},
                                area={"type": "Polygon", "coordinates": [[[24, 60], [24.1, 60], [24.1, 60.1], [24, 60]]]})
        Location.objects.create(party=p, gln=p.gln, ext="N1", kind="field", name={"fi": "Ilman paikkaa"})
        r = c.get("/parties/?tab=map")
        names = [x["name"] for x in r.context["map"]["points"]]
        self.assertIn("Alueellinen", names)
        self.assertNotIn("Ilman paikkaa", names)
        self.assertGreaterEqual(r.context["n_nogeo"], 1)
        a = next(x for x in r.context["map"]["points"] if x["name"] == "Alueellinen")
        self.assertAlmostEqual(a["lat"], 60.033333, places=5)   # alueen keskipiste
        self.assertContains(r, "loc-map")
        r = c.get(f"/parties/?tab=map&party={p.pk}&kind=store")
        self.assertNotIn("Alueellinen", [x["name"] for x in r.context["map"]["points"]])
        for lang in ("en", "sv", "de"):
            self.assertEqual(c.get("/parties/?tab=map", HTTP_ACCEPT_LANGUAGE=lang).status_code, 200)

    def test_location_with_events_can_only_be_deactivated(self):
        from epcis.models import Event
        c = self.client_for("admin")
        e = Event.objects.exclude(biz_location="").first()
        lo = next(lo for lo in Location.objects.all() if lo.uri == e.biz_location)
        self.assertFalse(lo.deletable)
        c.post(f"/locations/{lo.pk}/delete/")
        self.assertTrue(Location.objects.filter(pk=lo.pk).exists())
        gln, ext = lo.gln, lo.ext
        c.post(f"/locations/{lo.pk}/", {"party": lo.party_id, "kind": lo.kind, "name_fi": "Uusi nimi", "gln": NEW_GLN, "ext": "X", "active": "1"})
        lo.refresh_from_db()
        self.assertEqual((lo.gln, lo.ext, lo.name.get("fi")), (gln, ext, "Uusi nimi"))   # tunniste lukittu
        c.post(f"/locations/{lo.pk}/state/")
        lo.refresh_from_db()
        self.assertFalse(lo.active)
        self.assertContains(c.get("/parties/?tab=locations&state=inactive"), "Uusi nimi")

    def test_user_with_many_parties_and_locations(self):
        """Käyttäjälle annetaan monta toimijaa ja sijaintia; mobiilissa valitaan kirjaava toimija ja sijainti."""
        from core.access import locations_of, parties_of
        from django.contrib.auth.models import User
        admin = self.client_for("admin")
        u = User.objects.get(username="pakkaamo")
        own, other = Party.objects.get(name="Savon Marjapakkaamo Oy"), Party.objects.get(name="Kauppakulma Oy")
        lo = Location.objects.create(party=other, gln=other.gln, ext="X9", kind="store", name={"fi": "Myymälä 9"})
        self.assertContains(admin.get(f"/users/{u.pk}/"), "Myymälä 9")
        r = admin.post(f"/users/{u.pk}/", {"role": u.groups.first().role.pk, "parties": [own.pk, other.pk], "locations": [lo.pk]})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(pk=u.pk)
        self.assertEqual({p.pk for p in parties_of(u)}, {own.pk, other.pk})
        locs = locations_of(u)
        self.assertIn(lo, locs)                                                     # valittu sijainti
        self.assertTrue(all(x.party_id == own.pk for x in locs if x != lo))         # pakkaamolle ei valittu -> kaikki sen sijainnit
        self.assertNotIn(Location.objects.filter(party=other).exclude(pk=lo.pk).first(), locs)
        c = self.client_for("pakkaamo")
        self.assertContains(c.get("/m/app/"), 'name="acting"')
        c.post("/m/acting/", {"acting": f"{other.pk}:{lo.pk}"})
        u.profile.refresh_from_db()
        self.assertEqual((u.profile.party_id, u.profile.location_id), (other.pk, lo.pk))
        c.post("/m/acting/", {"acting": f"{Party.objects.get(name='Marjatila Kivelä').pk}:"})   # ei oma -> ei muutu
        u.profile.refresh_from_db()
        self.assertEqual(u.profile.party_id, other.pk)

    def test_user_sees_and_edits_only_own_products(self):
        from core.masterdata import container_choices
        from django.contrib.auth.models import User
        c = self.client_for("pakkaamo")
        own = Party.objects.get(name="Savon Marjapakkaamo Oy")
        foreign = TradeItem.objects.exclude(owner=own).first()
        page = c.get("/products/")
        self.assertTrue(all(it.owner_id == own.pk for it in page.context["page"]))
        self.assertEqual(c.get(f"/products/{foreign.pk}/").status_code, 403)
        # luonti vain omalle toimijalle: vieras omistaja vaihtuu omaksi
        r = c.post("/products/new/", {"gtin": gs1.gtin14(gs1.with_check("643010000999")), "name_fi": "Uusi rasia", "owner": foreign.owner_id,
                                      "level": "consumer", "temp_class": "fresh", "shelf_days": "5"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(TradeItem.objects.get(name__fi="Uusi rasia").owner, own)
        # sisältää: omat + niiden prosessien tuotteet, joissa oma toimija on osallisena
        u = User.objects.get(username="pakkaamo")
        from chain.models import ProcessModel
        m = next(m for m in ProcessModel.objects.filter(status="active") if own.gln in m.participants)
        bulk = TradeItem.objects.filter(level="bulk").exclude(owner=own).first()
        m.items.add(bulk)   # tuottajan irtomarja pakkaamon prosessissa
        choices = set(container_choices(u).values_list("gtin", flat=True))
        self.assertIn(bulk.gtin, choices)
        self.assertTrue(set(TradeItem.objects.filter(owner=own, level__in=["bulk", "consumer"]).values_list("gtin", flat=True)) <= choices)
        stranger = Party.objects.create(name="Vieras Oy", gln=NEW_GLN, stage="producer")
        alien = TradeItem.objects.create(gtin=gs1.gtin14(gs1.with_check("643099900001")), owner=stranger, name={"fi": "Vieras"}, level="bulk")
        self.assertNotIn(alien.gtin, choices | set(container_choices(u).values_list("gtin", flat=True)))
        self.assertIn(alien.gtin, set(container_choices(User.objects.get(username="admin")).values_list("gtin", flat=True)))
        self.assertEqual(self.client_for("admin").get(f"/products/{alien.pk}/").status_code, 200)

    def test_participant_sees_whole_process_but_records_only_own(self):
        from django.contrib.auth.models import User
        from epcis.models import Event
        from epcis.query import visible
        u = User.objects.get(username="kauppa")
        harvest = Event.objects.filter(stage="producer", biz_step="commissioning").first()
        self.assertTrue(visible(u).filter(pk=harvest.pk).exists())     # koko prosessi näkyy
        grower_loc = Location.objects.filter(party__stage="producer").first()
        ev = {"type": "ObjectEvent", "action": "OBSERVE", "bizStep": "inspecting", "eventTime": "2026-11-09T10:00:00+02:00",
              "eventTimeZoneOffset": "+02:00", "epcList": [f"https://id.gs1.org/00/{gs1.with_check('16430100000000099')}"],
              "bizLocation": {"id": grower_loc.uri}}
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [ev]}}, via="upload", user=u)
        self.assertEqual(job.n_events, 0)
        self.assertIn("does not belong to your parties", job.errors[0]["errors"][0])
        own_loc = Location.objects.filter(party__name="Kauppakulma Oy").first()
        job = capture({"type": "EPCISDocument", "epcisBody": {"eventList": [{**ev, "bizLocation": {"id": own_loc.uri}}]}}, via="upload", user=u)
        self.assertEqual(job.n_events, 1)

    def test_forms_render_in_all_languages(self):
        c = self.client_for("admin")
        p = Party.objects.first()
        it = TradeItem.objects.first()
        for lang in ("fi", "en", "sv", "de"):
            c.cookies["django_language"] = lang
            for url in ("/parties/", "/parties/new/", f"/parties/{p.pk}/", "/products/", "/products/new/", f"/products/{it.pk}/"):
                self.assertEqual(c.get(url).status_code, 200, (lang, url))


class RoleTests(TestCase):
    """Roolit luodaan vapaasti; roolia, jonka alla on tehty asioita, ei poisteta vaan merkitään ei aktiiviseksi."""

    @classmethod
    def setUpTestData(cls):
        testdata.load()

    def client_for(self, user):
        c = Client()
        c.login(username=user, password=user)
        return c

    def _role_post(self, **kw):
        d = {"name_en": "Carrier", "name_fi": "Kuljettaja", "name_sv": "Transportör", "name_de": "Spediteur", "code": "carrier",
             "icon": "truck", "color": "#5e95c8", "stage": "wholesale", "order": "35", "menu_process": "on", "menu_mobile": "on"}
        d.update(kw)
        return d

    def test_users_menu_cannot_escalate_to_administrator(self):
        from core.models import Role
        from django.contrib.auth.models import Group, Permission, User
        g = Group.objects.create(name="delegate")
        g.permissions.set(Permission.objects.filter(content_type__app_label="core", codename__in=["menu_users", "menu_roles"]))
        User.objects.create_user("delegate", password="delegate").groups.add(g)
        c = self.client_for("delegate")
        admin = User.objects.get(username="admin")
        old = admin.password
        self.assertEqual(c.post(f"/users/{admin.pk}/", {"password": "Uusi-salasana-2026"}).status_code, 403)
        admin.refresh_from_db()
        self.assertEqual(admin.password, old)
        role = Role.objects.get(code="admin")
        self.assertEqual(c.get(f"/roles/{role.pk}/edit/").status_code, 403)
        self.assertEqual(c.post(f"/roles/{role.pk}/all/").status_code, 403)

    def test_create_role_and_give_it_to_a_user(self):
        from core.access import menu_keys
        from core.models import Role
        from django.contrib.auth.models import User
        admin = self.client_for("admin")
        r = admin.post("/roles/new/", self._role_post(code=""))      # koodi johdetaan nimestä
        self.assertEqual(r.status_code, 302)
        role = Role.objects.get(code="carrier")
        self.assertEqual(role.icon, "fa-truck")
        self.assertTrue(role.active)
        self.assertEqual({p.codename for p in role.group.permissions.all()}, {"menu_process", "menu_mobile"})
        # sama koodi toiseen kertaan ei mene läpi
        r = admin.post("/roles/new/", self._role_post(name_en="Carrier 2"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Role.objects.filter(code="carrier").count(), 1)
        # näkyy roolisivulla ja käyttäjien roolivalinnassa
        self.assertContains(admin.get("/roles/"), ">carrier<")
        self.assertContains(admin.get("/users/"), ">Kuljettaja</option>")
        r = admin.post("/users/new/", {"username": "rahti", "password": "Rahti-2026-salasana", "role": role.id})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username="rahti")
        self.assertEqual(menu_keys(u), {"process", "mobile"})
        c = Client()
        c.login(username="rahti", password="Rahti-2026-salasana")
        self.assertEqual(c.get("/epcis/processes/").status_code, 200)
        self.assertEqual(c.get("/epcis/monitor/").status_code, 403)
        # muokkaus: koodi lukittu, valikot ja nimi vaihtuvat
        r = admin.post(f"/roles/{role.pk}/edit/", self._role_post(code="other", name_en="Haulier", menu_mobile=""))
        self.assertEqual(r.status_code, 302)
        role.refresh_from_db()
        self.assertEqual(role.code, "carrier")
        self.assertEqual(role.names["en"], "Haulier")
        self.assertEqual({p.codename for p in role.group.permissions.all()}, {"menu_process"})
        # roolilla on nyt käyttäjä: poisto ei onnistu
        self.assertFalse(role.deletable)
        admin.post(f"/roles/{role.pk}/delete/")
        self.assertTrue(Role.objects.filter(pk=role.pk).exists())

    def test_inactive_role_grants_nothing_and_cannot_be_chosen(self):
        from core.access import menu_keys, sees_all
        from core.models import Role
        from django.contrib.auth.models import User
        from mobile.views import _screens_for
        admin = self.client_for("admin")
        role = Role.objects.get(code="producer")
        grower = User.objects.get(username="viljelija")
        self.assertTrue(_screens_for(grower).exists())
        r = admin.post(f"/roles/{role.pk}/state/")
        self.assertEqual(r.status_code, 302)
        role.refresh_from_db()
        self.assertFalse(role.active)
        # käyttäjä pitää roolinsa, mutta se ei anna mitään
        grower = User.objects.get(username="viljelija")
        self.assertEqual(menu_keys(grower), set())
        self.assertFalse(_screens_for(grower).exists())
        c = self.client_for("viljelija")
        self.assertEqual(c.get("/epcis/processes/").status_code, 403)
        r = c.get("/")
        self.assertEqual(r.status_code, 403)
        self.assertTemplateUsed(r, "core/no_access.html")
        # ei valittavissa käyttäjälle eikä rakentajassa
        admin.cookies["django_language"] = "en"
        page = admin.get(f"/users/{grower.id}/")
        self.assertNotContains(page, ">Grower / producer</option>")        # ei enää valittavissa
        self.assertContains(page, "Grower / producer · Inactive")           # nykyinen rooli näkyy, mutta vain lukittuna
        self.assertContains(page, "The role is inactive")
        r = admin.post(f"/users/{grower.id}/", {"role": role.id, "parties": [p.id for p in grower.profile.parties.all()]})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(grower.groups.filter(pk=role.group_id).exists())   # tyhjä/kelvoton valinta ei muuta roolia
        self.assertNotContains(admin.get("/m/builder/"), "?role=producer")
        n_screens = role.screens.count()
        self.assertEqual(admin.post("/m/builder/new/", {"role": "producer"}).status_code, 302)   # ei uutta näyttöä, ohje rakentajaan
        self.assertEqual(role.screens.count(), n_screens)
        # näkee kaiken -rooli ei aktiivisena ei näe kaikkea
        auth = Role.objects.get(code="authority")
        auth.active = False
        auth.save()
        self.assertFalse(sees_all(User.objects.get(username="valvoja")))
        # takaisin aktiiviseksi
        admin.post(f"/roles/{role.pk}/state/")
        self.assertEqual(menu_keys(User.objects.get(username="viljelija")), {"monitor", "process", "process_models",
                                                                             "capture", "passports", "mobile", "assistant"})

    def test_role_with_data_cannot_be_deleted_but_empty_role_can(self):
        from core.models import Role
        from django.contrib.auth.models import Group
        admin = self.client_for("admin")
        for code in ("producer", "packer", "wholesale", "retail", "authority"):
            role = Role.objects.get(code=code)
            self.assertFalse(role.deletable, code)
            self.assertTrue(role.usage()["users"] >= 1 and role.usage()["screens"] >= 1 if code != "authority" else True, code)
            admin.post(f"/roles/{role.pk}/delete/")
            self.assertTrue(Role.objects.filter(pk=role.pk).exists(), code)
        admin.post("/roles/new/", self._role_post())
        role = Role.objects.get(code="carrier")
        self.assertTrue(role.deletable)
        gid = role.group_id
        admin.post(f"/roles/{role.pk}/delete/")
        self.assertFalse(Role.objects.filter(code="carrier").exists())
        self.assertFalse(Group.objects.filter(pk=gid).exists())

    def test_admin_role_is_protected(self):
        from core.models import Role
        admin = self.client_for("admin")
        role = Role.objects.get(code="admin")
        self.assertTrue(role.protected)
        admin.post(f"/roles/{role.pk}/state/")
        role.refresh_from_db()
        self.assertTrue(role.active)
        admin.post(f"/roles/{role.pk}/delete/")
        self.assertTrue(Role.objects.filter(code="admin").exists())
        admin.post(f"/roles/{role.pk}/edit/", self._role_post(name_en="Administrator", code="admin", menu_roles=""))
        self.assertTrue(role.group.permissions.filter(codename="menu_roles").exists())
        self.assertEqual(admin.post(f"/roles/{role.pk}/roles/").status_code, 409)

    def test_role_pages_render_in_all_languages(self):
        from core.models import Role
        c = self.client_for("admin")
        role = Role.objects.get(code="retail")
        for lang in ("fi", "en", "sv", "de"):
            c.cookies["django_language"] = lang
            for url in ("/roles/", "/roles/new/", f"/roles/{role.pk}/edit/", "/users/"):
                self.assertEqual(c.get(url).status_code, 200, (lang, url))


@override_settings(ADMIN_PASSWORD="Kokeilu-salasana-2026")
class EmptySystemTests(TestCase):
    """Uusi järjestelmä alkaa tyhjänä: käynnistys luo vain pääkäyttäjäroolin ja -tunnuksen."""

    def setUp(self):
        from django.core.management import call_command
        call_command("bepcis_init", stdout=StringIO())
        self.c = Client()
        self.c.login(username="admin", password="Kokeilu-salasana-2026")

    def test_only_admin_and_no_data(self):
        from django.contrib.auth.models import User
        from chain.models import ProcessModel
        from core.models import Party, Role, TradeItem
        from epcis.models import Event
        self.assertEqual(list(User.objects.values_list("username", flat=True)), ["admin"])
        self.assertEqual(list(Role.objects.values_list("code", flat=True)), ["admin"])
        self.assertFalse(Party.objects.exists() or TradeItem.objects.exists() or ProcessModel.objects.exists() or Event.objects.exists())

    def test_pages_without_example_chain(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("dashboard", r["Location"])
        login = Client().get("/login/")
        self.assertNotContains(login, "login-art")
        self.assertNotContains(login, "Food Data in Action")
        mon = self.c.get("/epcis/monitor/")
        self.assertNotContains(mon, "mon-chip")
        r = self.c.post("/m/builder/new/", {"role": ""})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.get("/m/builder/").status_code, 200)

    def test_unknown_storage_temperature(self):
        from core.models import Party, TradeItem
        p = Party.objects.create(gln=gs1.gln("6439999", 1), name="Testi Oy", gcp="6439999", stage="packer")
        r = self.c.post("/products/new/", {"gtin": gs1.gtin14(gs1.with_check("643999900010")), "name_en": "Test", "owner": p.pk, "level": "consumer",
                                           "temp_class": "unknown", "shelf_days": "5"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(TradeItem.objects.get().temp_class, "unknown")
        self.assertContains(self.c.get("/products/new/"), 'value="unknown" selected')

    def test_active_process_is_a_filter_before_any_events(self):
        from chain.models import ProcessModel
        r = self.c.post("/process-models/new/", {"name": "Mustikkaketju"})
        self.assertEqual(r.status_code, 302)
        page = self.c.get("/epcis/processes/")
        self.assertContains(page, '<option value="mustikkaketju"')   # prosessisuodatin, ei prosessikortteja
        self.assertNotContains(page, "pm-card")
        self.assertNotContains(page, "Waiting for the first EPCIS events")
        m = ProcessModel.objects.get(code="mustikkaketju")
        self.c.post(f"/process-models/{m.pk}/state/")   # ei käytössä -> ei näy
        self.assertNotContains(self.c.get("/epcis/processes/"), "Mustikkaketju")

    def test_product_group_is_free_text(self):
        from core.models import Party, TradeItem
        self.assertNotContains(self.c.get("/products/new/"), "<datalist")
        p = Party.objects.create(gln=gs1.gln("6439998", 1), name="Ryhmä Oy", gcp="6439998", stage="packer")
        self.c.post("/products/new/", {"gtin": gs1.gtin14(gs1.with_check("643999800010")), "name_fi": "Testi", "owner": p.pk,
                                        "level": "consumer", "berry": "Metsämarjat, pakaste", "shelf_days": "5"})
        self.assertEqual(TradeItem.objects.get(owner=p).berry, "Metsämarjat, pakaste")


    def _field_user(self):
        """Toimija, tuote, käytössä oleva malli ja kenttäkäyttäjä, jonka roolilla on mobiilikirjaus ja prosessit."""
        from django.contrib.auth.models import Group, Permission, User
        from chain.models import ProcessModel
        from core.models import Party, Profile, Role, TradeItem
        p = Party.objects.create(gln=gs1.gln("6439997", 1), name="Tila Oy", gcp="6439997", stage="producer")
        it = TradeItem.objects.create(gtin=gs1.gtin14(gs1.with_check("643999700010")), name={"fi": "Mansikka"}, owner=p, level="consumer")
        m = ProcessModel.objects.create(code="mansikka", status="active", participants=[p.gln])
        m.items.add(it)
        g = Group.objects.create(name="Viljelijä")
        Role.objects.create(group=g, code="viljelija", names={"fi": "Viljelijä"})
        g.permissions.add(*Permission.objects.filter(codename__in=["menu_mobile", "menu_process"]))
        u = User.objects.create_user("kentta", password="kentta")
        u.groups.add(g)
        Profile.objects.create(user=u, party=p)
        return u, p, it

    def test_lot_without_transformation_is_a_process(self):
        from epcis import trace
        from epcis.capture import capture, document
        u, p, it = self._field_user()
        ev = {"type": "ObjectEvent", "eventTime": "2026-11-04T14:52:59.897+02:00", "eventTimeZoneOffset": "+02:00",
              "action": "OBSERVE", "bizStep": "commissioning", "disposition": "in_progress",
              "readPoint": {"id": f"https://id.gs1.org/414/{p.gln}"}, "bizLocation": {"id": f"https://id.gs1.org/414/{p.gln}"},
              "quantityList": [{"epcClass": f"https://id.gs1.org/01/{it.gtin}/10/M1", "quantity": 22}]}
        job = capture(document([ev]), via="mobile", party=p, user=u)
        self.assertEqual(job.n_events, 1)
        lk = f"{it.gtin}|M1"
        self.assertEqual(trace.consumer_lots(), [lk])
        self.assertEqual(trace.resolve_lots(job.events.first()), [lk])
        c = Client()
        c.login(username="kentta", password="kentta")
        self.assertContains(c.get("/epcis/processes/"), "M1")
        self.assertEqual(c.get(f"/epcis/process/{it.gtin}/M1/").status_code, 200)

    def test_mobile_capture_has_own_phone_address(self):
        u, _p, _it = self._field_user()
        c = Client()
        c.login(username="kentta", password="kentta")
        r = c.get("/m/")
        self.assertRedirects(r, "/m/app/", fetch_redirect_response=False)
        phone = c.get("/m/app/")
        self.assertContains(phone, "m-full")
        self.assertNotContains(phone, "m-side")
        self.assertContains(c.get("/epcis/processes/"), 'href="/m/app/" class="" target="_blank"')
        admin = self.c.get("/m/")
        self.assertContains(admin, "m-side")
        self.assertContains(admin, "/m/app/")
        self.assertNotContains(self.c.get("/epcis/processes/"), 'target="_blank"')

    def test_admin_deletes_event_and_process_updates(self):
        from epcis import trace
        from epcis.capture import capture, document
        from epcis.models import Event, EventKey
        u, p, it = self._field_user()
        loc = {"id": f"https://id.gs1.org/414/{p.gln}"}
        evs = [{"type": "ObjectEvent", "eventTime": f"2026-11-04T1{h}:00:00.000+02:00", "eventTimeZoneOffset": "+02:00",
                "action": "OBSERVE", "bizStep": "commissioning", "readPoint": loc, "bizLocation": loc,
                "quantityList": [{"epcClass": f"https://id.gs1.org/01/{it.gtin}/10/D1", "quantity": q}]} for h, q in ((0, 5), (1, 7))]
        capture(document(evs), via="mobile", party=p, user=u)
        from django.contrib.auth.models import Permission
        u.groups.first().permissions.add(Permission.objects.get(codename="menu_monitor"))
        first, second = Event.objects.order_by("id")
        self.assertEqual(len(trace.process(it.gtin, "D1")["events"]), 2)
        c = Client()
        c.login(username="kentta", password="kentta")
        self.assertNotContains(c.get(f"/epcis/event/{first.id}/"), f"/epcis/event/{first.id}/delete/")
        self.assertEqual(c.post(f"/epcis/event/{first.id}/delete/").status_code, 403)
        self.assertContains(self.c.get(f"/epcis/event/{first.id}/"), f"/epcis/event/{first.id}/delete/")
        self.assertEqual(self.c.get(f"/epcis/event/{first.id}/delete/").status_code, 405)
        r = self.c.post(f"/epcis/event/{first.id}/delete/")
        self.assertRedirects(r, "/epcis/monitor/", fetch_redirect_response=False)
        self.assertFalse(Event.objects.filter(pk=first.pk).exists() or EventKey.objects.filter(event_id=first.pk).exists())
        self.assertEqual([e.id for e in trace.process(it.gtin, "D1")["events"]], [second.id])   # ei vanhaa välimuistista
        self.c.post(f"/epcis/event/{second.id}/delete/")
        self.assertNotIn(f"{it.gtin}|D1", trace.consumer_lots())


class RoleStepsTests(TestCase):
    """Roolilla voi olla monta prosessin ketjun vaihetta, myös eri toimijoiden (esim. tukku ja terminaali).
    Mobiili näyttää roolin vaiheiden näytöt, ja tapahtuma kirjataan vaiheen toimijan nimissä."""

    def setUp(self):
        from django.contrib.auth.models import User
        from chain.models import ProcessModel, Step
        from core.models import Profile, Role
        testdata.load()
        self.w = Party.objects.create(name="Tukku T", gln=gs1.gln("6430111", 1), gcp="6430111", stage="wholesale")
        self.t = Party.objects.create(name="Terminaali T", gln=gs1.gln("6430111", 2), gcp="6430111", stage="wholesale")
        self.k = Party.objects.create(name="Kauppa T", gln=gs1.gln("6430222", 1), gcp="6430222", stage="retail")
        for p in (self.w, self.t, self.k):
            Location.objects.create(party=p, gln=p.gln, ext="", name={"fi": p.name}, kind="dc")
        m = ProcessModel.objects.create(code="rs", version=1, status="active", participants=[self.w.gln, self.t.gln, self.k.gln])
        for i, (key, party, biz) in enumerate([("w_recv", self.w, "receiving"), ("t_recv", self.t, "receiving"), ("k_recv", self.k, "receiving")]):
            Step.objects.create(model=m, key=key, order=(i + 1) * 10, name={"fi": key}, party=party.gln, biz_steps=[biz])
        self.c = Client()
        self.c.login(username="admin", password="admin")
        r = self.c.post("/roles/new/", {"name_fi": "Tukku ja terminaali", "code": "tt", "icon": "fa-truck", "color": "#3987e5", "order": "10",
                                        "menu_mobile": "on", "steps": ["rs/w_recv", "rs/t_recv", "rs/nope"]})
        self.assertEqual(r.status_code, 302, r.content[:300])
        self.role = Role.objects.get(code="tt")
        other = Role.objects.create(code="toinen", names={"fi": "Toinen"}, group=__import__("django.contrib.auth.models", fromlist=["Group"]).Group.objects.create(name="Toinen"))
        fld = [{"id": "sc1", "type": "scan_sscc", "label": {}, "required": True, "source": "incoming", "target": "epcList"}]
        self.sw = Screen.objects.create(role=self.role, title={"fi": "W"}, fields=fld, model_code="rs", step_key="w_recv")
        self.st = Screen.objects.create(role=other, title={"fi": "T"}, fields=fld, model_code="rs", step_key="t_recv")   # toisen roolin tekemä
        self.sk = Screen.objects.create(role=self.role, title={"fi": "K"}, fields=fld, model_code="rs", step_key="k_recv")  # ei roolin vaihe
        u = User.objects.create_user("tt", password="tt")
        u.groups.add(self.role.group)
        prof = Profile.objects.create(user=u, party=self.w)
        prof.parties.set([self.w, self.t])
        self.u = Client()
        self.u.login(username="tt", password="tt")

    def test_role_saves_only_known_steps_and_derives_stage(self):
        self.assertEqual(self.role.steps, ["rs/w_recv", "rs/t_recv"])
        self.assertEqual(self.role.stage, "wholesale")
        self.assertEqual(self.c.get(f"/roles/{self.role.pk}/edit/").status_code, 200)
        self.assertContains(self.c.get("/roles/"), "t_recv")

    def test_mobile_shows_screens_of_role_steps_and_records_as_step_party(self):
        from mobile.views import _screens_for
        from django.contrib.auth.models import User
        ids = set(_screens_for(User.objects.get(username="tt")).values_list("id", flat=True))
        self.assertEqual(ids, {self.sw.id, self.st.id})   # roolin vaiheet, ei kaupan vaihetta
        sscc = gs1.dl_sscc(gs1.sscc("6430111", 77))
        r = self.u.post(f"/m/screen/{self.st.id}/submit/", json.dumps({"sc1": [sscc]}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content[:300])
        from epcis.models import Event
        self.assertEqual(Event.objects.order_by("-id").first().party, self.t)   # terminaalin vaihe -> terminaalin nimissä

    def test_mobile_is_role_based_and_admin_can_record_every_role(self):
        """Mobiilissa valitaan rooli: näytöt ovat valitun roolin. Pääkäyttäjä voi valita minkä tahansa roolin ja kirjata
        minkä tahansa toimijan nimissä."""
        self.c.post("/m/acting/", {"role": str(self.role.id), "next": "/m/app/"})
        r = self.c.get("/m/app/")
        self.assertEqual(r.status_code, 200)
        ids = {s["id"] for s in r.context["screens"]}
        self.assertEqual(ids, {self.sw.id, self.st.id})
        self.assertGreaterEqual(len(r.context["roles"]), 2)
        sscc = gs1.dl_sscc(gs1.sscc("6430111", 78))
        r = self.c.post(f"/m/screen/{self.sk.id}/submit/", json.dumps({"sc1": [sscc]}), content_type="application/json")
        self.assertEqual(r.status_code, 404)   # kaupan vaihe ei kuulu roolin vaiheisiin
        r = self.c.post(f"/m/screen/{self.st.id}/submit/", json.dumps({"sc1": [sscc]}), content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content[:300])
        from epcis.models import Event
        self.assertEqual(Event.objects.order_by("-id").first().party, self.t)   # pääkäyttäjä: vaiheen toimijan nimissä
