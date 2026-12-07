# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Perustiedot: toimijat (GLN), sijainnit (GLN + laajennus), tuotteet (GTIN) ja roolit.

Monikieliset tekstit tallennetaan JSON-sanakirjana {"fi": ..., "en": ..., "sv": ..., "de": ...};
näyttö valitsee käyttäjän kielen (core.i18n.loc).
"""
import re

from django.conf import settings
from django.contrib.auth.models import Group
from django.db import models
from django.utils.translation import gettext_lazy as _

from . import gs1
from .i18n import loc

STAGE_CHOICES = [("producer", "producer"), ("packer", "packer"), ("wholesale", "wholesale"),
                 ("retail", "retail"), ("consumer", "consumer"), ("authority", "authority"), ("network", "network")]


_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def safe_color(value, default: str) -> str:
    """Väri tallennetaan vain #rrggbb-muodossa: arvo päätyy tyylimääreeseen (myös kuluttajan marjapassiin),
    joten muu sisältö (esim. toisesta järjestelmästä) voisi lisätä CSS:ää."""
    return value if isinstance(value, str) and _HEX_COLOR.match(value) else default


_IMAGES = {p.stem for p in (settings.BASE_DIR / "static" / "img" / "berries").glob("*.svg")}


def _clear_capture_cache():
    """Kirjauksen GLN- ja GTIN-välimuisti tyhjäksi, kun toimija tai tuote muuttuu (esim. ei aktiivinen)."""
    from epcis.capture import clear_cache
    clear_cache()


class Party(models.Model):
    """Ketjun toimija. GLN (AI 417) tunnistaa osapuolen, GCP on sen GS1-yritysetuliite."""
    name = models.CharField(max_length=160)
    gln = models.CharField("GLN", max_length=13, unique=True)
    gcp = models.CharField(_("GS1 company prefix"), max_length=12, blank=True)
    stage = models.CharField(max_length=16, choices=STAGE_CHOICES)
    city = models.CharField(max_length=80, blank=True)
    region = models.CharField(max_length=80, blank=True)
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    description = models.JSONField(default=dict, blank=True)
    color = models.CharField(max_length=9, default="#00bdf3")
    business_id = models.CharField(_("Business ID"), max_length=12, blank=True)
    certifications = models.JSONField(default=list, blank=True)
    public = models.BooleanField(_("Shown to consumers"), default=True)
    active = models.BooleanField(_("Active"), default=True)

    class Meta:
        ordering = ["stage", "name"]

    def __str__(self):
        return self.name

    @property
    def pgln(self):
        return gs1.dl_pgln(self.gln)

    @property
    def desc(self):
        return loc(self.description)

    def save(self, *a, **kw):
        self.color = safe_color(self.color, "#00bdf3")
        super().save(*a, **kw)
        gs1.register_prefix(self.gcp)
        _clear_capture_cache()

    def usage(self) -> dict:
        """Jäljitysdata, joka estää poiston: tapahtumat (oma, lähettäjä tai vastaanottaja) ja omistetut tuotteet."""
        from django.db.models import Q
        from epcis.models import Event
        return {"events": Event.objects.filter(Q(party=self) | Q(source_gln=self.gln) | Q(dest_gln=self.gln)).count(),
                "items": self.items.count()}

    @property
    def deletable(self) -> bool:
        u = self.usage()
        return not u["events"] and not u["items"]


class Location(models.Model):
    """Fyysinen paikka: GLN (AI 414) + laajennus (AI 254), esim. pelto, kylmävarasto, kauppa."""
    KINDS = [("farm", _("Farm")), ("field", _("Field parcel")), ("forest", _("Picking area")),
             ("buying", _("Buying station")), ("packing", _("Packing house")), ("cold", _("Cold store")),
             ("dc", _("Distribution centre")), ("dock", _("Loading dock")), ("store", _("Store")),
             ("backroom", _("Store back room")), ("shelf", _("Sales floor")), ("vehicle", _("Vehicle")),
             ("office", _("Office"))]
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="locations")
    gln = models.CharField("GLN", max_length=13)
    ext = models.CharField(_("GLN extension"), max_length=20, blank=True)
    name = models.JSONField(default=dict)
    kind = models.CharField(max_length=12, choices=KINDS)
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    attrs = models.JSONField(default=dict, blank=True)
    area = models.JSONField(null=True, blank=True)   # geoalue GeoJSON-geometriana (Polygon / MultiPolygon), esim. peltolohko
    active = models.BooleanField(_("Active"), default=True)

    class Meta:
        ordering = ["party__stage", "party__name", "gln", "ext"]
        unique_together = [("gln", "ext")]

    def __str__(self):
        return f"{self.label} ({self.gln}{'/' + self.ext if self.ext else ''})"

    @property
    def label(self):
        return loc(self.name)

    @property
    def uri(self):
        return gs1.dl_sgln(self.gln, self.ext or None)

    @classmethod
    def by_uri(cls, uri: str):
        """Sijainti tapahtuman tunnisteesta (GLN AI 414 + laajennus AI 254); None, jos tuntematon."""
        ai = gs1.parse_dl(uri or "")
        return cls.objects.filter(gln=ai.get("414", "-"), ext=ai.get("254", "")).select_related("party").first()

    def usage(self) -> dict:
        """Jäljitysdata, joka estää poiston: tapahtumat, joiden lukupiste tai sijainti on tämä, ja käyttäjät."""
        from django.db.models import Q
        from epcis.models import Event
        return {"events": Event.objects.filter(Q(read_point=self.uri) | Q(biz_location=self.uri)).count(),
                "users": self.profile_set.count()}

    @property
    def deletable(self) -> bool:
        u = self.usage()
        return not u["events"] and not u["users"]


class TradeItem(models.Model):
    """Kauppanimike GTIN-tunnuksella. Hierarkia: irtomarja (kg) -> kuluttajapakkaus -> laatikko (ltk)."""
    LEVELS = [("bulk", _("Bulk, by weight")), ("consumer", _("Consumer unit")), ("case", _("Case"))]
    gtin = models.CharField("GTIN", max_length=14, unique=True)
    owner = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="items")
    name = models.JSONField(default=dict)
    brand = models.CharField(max_length=60, blank=True)
    level = models.CharField(max_length=10, choices=LEVELS)
    berry = models.CharField(max_length=60, blank=True)   # tuoteryhmä, vapaa teksti
    contains = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="parents")
    contains_qty = models.PositiveIntegerField(default=0)
    net_g = models.PositiveIntegerField(_("Net content (g)"), default=0)
    temp_class = models.CharField(max_length=10, default="fresh")  # fresh / frozen / unknown (ei tiedossa)
    shelf_days = models.PositiveIntegerField(default=5)
    description = models.JSONField(default=dict, blank=True)
    attrs = models.JSONField(default=dict, blank=True)
    color = models.CharField(max_length=9, default="#c2185b")
    active = models.BooleanField(_("Active"), default=True)

    class Meta:
        ordering = ["berry", "level", "gtin"]

    def save(self, *a, **kw):
        self.color = safe_color(self.color, "#c2185b")
        super().save(*a, **kw)
        _clear_capture_cache()

    def usage(self) -> dict:
        """Jäljitysdata, joka estää poiston: tapahtumat, kuluttajaskannaukset ja ylemmät pakkaustasot.
        Prosessiin kuuluminen ei estä poistoa: tuote vain poistuu prosessista."""
        from django.db.models import Q
        from epcis.models import EventKey
        from passport.models import Scan
        ev = EventKey.objects.filter(Q(lot_key__startswith=self.gtin + "|") | Q(key__contains=f"/01/{self.gtin}")).values("event_id").distinct().count()
        return {"events": ev, "scans": Scan.objects.filter(gtin=self.gtin).count(), "parents": self.parents.count()}

    @property
    def deletable(self) -> bool:
        return not any(self.usage().values())

    def __str__(self):
        return f"{self.label} ({self.gtin})"

    @property
    def label(self):
        return loc(self.name)

    @property
    def desc(self):
        return loc(self.description)

    @property
    def gtin13(self):
        return self.gtin[1:] if len(self.gtin) == 14 and self.gtin[0] == "0" else self.gtin

    @property
    def consumer_item(self):
        """Laatikon sisältämä kuluttajapakkaus (tai nimike itse)."""
        return self.contains if self.level == "case" and self.contains else self

    @property
    def image(self):
        return f"img/berries/{self.berry}.svg" if self.berry in _IMAGES else "img/berries/generic.svg"


class Role(models.Model):
    """Rooli = Djangon Group + näyttönimi neljällä kielellä ja ketjun vaihe.
    Valikko-oikeudet ovat Groupin permissioneita (core.menu_<avain>)."""
    group = models.OneToOneField(Group, on_delete=models.CASCADE, related_name="role")
    code = models.SlugField(unique=True)
    names = models.JSONField(default=dict)
    icon = models.CharField(max_length=40, default="fa-user")
    color = models.CharField(max_length=9, default="#00bdf3")
    stage = models.CharField(max_length=16, choices=STAGE_CHOICES, blank=True)   # johdetaan vaiheiden toimijoista (monitorin suodatin)
    steps = models.JSONField(default=list, blank=True)   # prosessin ketjun vaiheet "malli/vaihe": roolilla voi olla monta
    sees_all = models.BooleanField(_("Sees all events"), default=False)
    order = models.PositiveSmallIntegerField(default=50)
    active = models.BooleanField(_("Active"), default=True)

    PROTECTED = ("admin",)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.label

    @property
    def label(self):
        return loc(self.names) or self.group.name

    def step_rows(self) -> list[dict]:
        """Roolin prosessivaiheet näyttöä varten: malli, vaihe, toimija; poistunut vaihe merkitään (lost)."""
        from chain.models import ProcessModel
        names = dict(Party.objects.values_list("gln", "name"))
        models_ = {m.code: m for m in ProcessModel.objects.filter(status="active").prefetch_related("steps")}
        out = []
        for ref in self.steps or []:
            code, _s, key = str(ref).partition("/")
            m = models_.get(code)
            st = next((x for x in m.steps.all() if x.key == key), None) if m else None
            out.append({"ref": ref, "model": m.label if m else code, "label": st.label if st else key, "icon": st.icon if st else "fa-circle",
                        "color": st.color if st else "#90a4ae", "party": names.get(st.party, "") if st else "", "lost": st is None})
        return out

    @property
    def protected(self) -> bool:
        """Pääkäyttäjärooli: ei voi poistaa eikä merkitä ei aktiiviseksi."""
        return self.code in self.PROTECTED

    def usage(self) -> dict:
        """Roolin alla tehdyt asiat, jotka estävät poiston: käyttäjät, mobiilinäytöt ja käyttäjien kirjaamat tapahtumat."""
        from epcis.models import Event
        return {"users": self.group.user_set.count(), "screens": self.screens.count(),
                "events": Event.objects.filter(capture__user__groups=self.group).count()}

    @property
    def deletable(self) -> bool:
        return not self.protected and not any(self.usage().values())


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    # käyttäjällä voi olla monta toimijaa ja sijaintia; party/location = nykyinen kirjaava toimija ja sijainti
    # (mobiilissa vaihdettavissa käyttäjän omien välillä)
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.SET_NULL, related_name="users")
    location = models.ForeignKey(Location, null=True, blank=True, on_delete=models.SET_NULL)
    parties = models.ManyToManyField(Party, blank=True, related_name="member_profiles")
    locations = models.ManyToManyField(Location, blank=True, related_name="member_profiles")
    theme = models.CharField(max_length=8, default="dark")


class MenuAccess(models.Model):
    """Pelkkä oikeuksien kantaja: jokainen valikon kohta on oma permission (core.menu_<avain>)."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("menu_dashboard", "Menu: Dashboard"),
            ("menu_monitor", "Menu: EPCIS monitor"),
            ("menu_process", "Menu: Processes"),
            ("menu_process_models", "Menu: Process models"),
            ("menu_capture", "Menu: Capture events"),
            ("menu_passports", "Menu: Berry passports"),
            ("menu_mobile", "Menu: Mobile capture"),
            ("menu_builder", "Menu: Mobile screen builder"),
            ("menu_assistant", "Menu: AI assistant"),
            ("menu_parties", "Menu: Parties and locations"),
            ("menu_products", "Menu: Products"),
            ("menu_connections", "Menu: Connections and API"),
            ("menu_ai_settings", "Menu: AI settings"),
            ("menu_roles", "Menu: Roles and menus"),
            ("menu_users", "Menu: Users"),
        ]
