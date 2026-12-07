# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""EPCIS 2.0 -tapahtumavarasto.

Jokainen tapahtuma tallennetaan alkuperäisenä JSON-LD-rakenteena (doc) ja sen lisäksi
hakua varten puretuin sarakkein. EventKey indeksoi jokaisen tapahtumassa esiintyvän
tunnisteen (SSCC, SGTIN, LGTIN-erä, GTIN) roolin kanssa: tästä rakentuu jäljitys.
"""
import hashlib
import secrets

from django.conf import settings
from django.db import models

from core import crypto
from core.models import Party


class CaptureJob(models.Model):
    """Yksi vastaanotettu EPCISDocument (EPCIS 2.0 capture-rajapinta, mobiili tai tiedosto)."""
    VIA = [("api", "API"), ("mobile", "Mobile"), ("upload", "Upload"), ("ui", "UI"), ("peer", "Bluupick")]
    created = models.DateTimeField(auto_now_add=True)
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.SET_NULL)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    via = models.CharField(max_length=8, choices=VIA, default="api")
    fmt = models.CharField(max_length=10, default="json")  # json / xml / xml12
    status = models.CharField(max_length=10, default="done")  # done / partial / failed
    n_events = models.PositiveIntegerField(default=0)
    n_failed = models.PositiveIntegerField(default=0)
    errors = models.JSONField(default=list, blank=True)
    warnings = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-created"]


class Event(models.Model):
    event_id = models.CharField(max_length=200, unique=True)
    event_type = models.CharField(max_length=24, db_index=True)
    action = models.CharField(max_length=8, blank=True)
    event_time = models.DateTimeField(db_index=True)
    tz_offset = models.CharField(max_length=6, default="+00:00")
    record_time = models.DateTimeField(db_index=True)
    biz_step = models.CharField(max_length=40, blank=True, db_index=True)
    disposition = models.CharField(max_length=40, blank=True)
    read_point = models.CharField(max_length=200, blank=True)
    biz_location = models.CharField(max_length=200, blank=True, db_index=True)
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.SET_NULL, related_name="events",
                              help_text="Capturing party (from the location GLN or API key)")
    stage = models.CharField(max_length=16, blank=True, db_index=True)
    source_gln = models.CharField(max_length=13, blank=True)
    dest_gln = models.CharField(max_length=13, blank=True)
    doc = models.JSONField()
    content_hash = models.CharField(max_length=64)
    capture = models.ForeignKey(CaptureJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="events")
    via = models.CharField(max_length=8, default="api")
    has_sensor = models.BooleanField(default=False)
    temp_alert = models.BooleanField(default=False)
    summary = models.JSONField(default=dict, blank=True)  # esilasketut luvut näyttöä varten

    class Meta:
        ordering = ["-event_time", "-id"]

    def __str__(self):
        return f"{self.event_type} {self.biz_step} {self.event_time:%Y-%m-%d %H:%M}"


class EventKey(models.Model):
    """Tunnisteindeksi. role: epc/parent/child/input/output/quantity. lot_key = GTIN-perhe + erä."""
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="keys")
    key = models.CharField(max_length=200, db_index=True)
    role = models.CharField(max_length=10)
    kind = models.CharField(max_length=8)
    lot_key = models.CharField(max_length=80, blank=True, db_index=True)
    qty = models.FloatField(null=True, blank=True)
    uom = models.CharField(max_length=6, blank=True)


class ApiKey(models.Model):
    """Toimijan EPCIS-rajapinta-avain (Authorization: Bearer <avain>). Avaimesta tallennetaan vain tiiviste."""
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField(max_length=80)
    prefix = models.CharField(max_length=12)
    hashed = models.CharField(max_length=64, unique=True)
    created = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)
    active = models.BooleanField(default=True)

    @staticmethod
    def make(party, name):
        raw = "bep_" + secrets.token_urlsafe(30)
        obj = ApiKey.objects.create(party=party, name=name, prefix=raw[:10],
                                    hashed=hashlib.sha256(raw.encode()).hexdigest())
        return obj, raw

    @staticmethod
    def lookup(raw):
        return ApiKey.objects.filter(hashed=hashlib.sha256(raw.encode()).hexdigest(), active=True)\
            .select_related("party").first()


class Subscription(models.Model):
    """Kumppanijärjestelmän tilaus: uudet tapahtumat, jotka täsmäävät kyselyyn, lähetetään
    EPCISQueryDocumentina kumppanin osoitteeseen (EPCIS 2.0 -tilausten periaate, push/webhook)."""
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="subscriptions")
    name = models.CharField(max_length=100)
    url = models.URLField(max_length=400)
    query = models.JSONField(default=dict, blank=True)
    fmt = models.CharField(max_length=6, default="json")
    secret_enc = models.CharField(max_length=400, blank=True)   # HMAC-salaisuus salattuna (core.crypto)
    active = models.BooleanField(default=True)
    created = models.DateTimeField(auto_now_add=True)

    @property
    def secret(self) -> str:
        return crypto.decrypt(self.secret_enc)

    @secret.setter
    def secret(self, raw: str):
        self.secret_enc = crypto.encrypt(raw or "")


class Delivery(models.Model):
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="deliveries")
    created = models.DateTimeField(auto_now_add=True)
    n_events = models.PositiveIntegerField(default=0)
    status = models.PositiveIntegerField(default=0)
    ok = models.BooleanField(default=False)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created"]


class Peer(models.Model):
    """Yhteys toisen toimijan Bluupick-järjestelmään: toimija + osoite + token, jonka se on antanut meille.
    Tapahtumat, perustiedot ja prosessimallit kulkevat yhteyttä pitkin automaattisesti (epcis.peers)."""
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="peers",
                              help_text="The party whose Bluupick system is at the other end")
    url = models.URLField(max_length=300)
    token_enc = models.CharField(max_length=400)   # toisen järjestelmän antama token salattuna (core.crypto)
    active = models.BooleanField(default=True)
    created = models.DateTimeField(auto_now_add=True)
    last_sync = models.DateTimeField(null=True, blank=True)
    last_ok = models.BooleanField(default=False)
    last_error = models.CharField(max_length=300, blank=True)
    models_sig = models.CharField(max_length=64, blank=True)  # viimeksi lähetettyjen prosessimallien tiiviste

    @property
    def token(self) -> str:
        return crypto.decrypt(self.token_enc)

    @token.setter
    def token(self, raw: str):
        self.token_enc = crypto.encrypt(raw or "")

    class Meta:
        ordering = ["party__stage", "party__name"]

    def __str__(self):
        return f"{self.party.name} {self.url}"


class PeerEvent(models.Model):
    """Mikä tapahtuma on jo yhteyden toisessa päässä: lähetetty (out) tai sieltä saatu (in). Estää kaiun."""
    peer = models.ForeignKey(Peer, on_delete=models.CASCADE, related_name="known")
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="+")
    direction = models.CharField(max_length=3)  # in / out

    class Meta:
        unique_together = [("peer", "event")]


class PeerLog(models.Model):
    peer = models.ForeignKey(Peer, on_delete=models.CASCADE, related_name="log")
    created = models.DateTimeField(auto_now_add=True)
    direction = models.CharField(max_length=3)  # in / out
    n_events = models.PositiveIntegerField(default=0)
    n_models = models.PositiveIntegerField(default=0)
    n_master = models.PositiveIntegerField(default=0)
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created", "-id"]


class LotRecall(models.Model):
    """Erän takaisinveto: syy näkyy marjapassissa varoituksena, eikä erää (tai sitä sisältävää lavaa) voi enää kirjata."""
    lot_key = models.CharField(max_length=80, unique=True)   # GTIN|erä
    gtin = models.CharField(max_length=14)
    lot = models.CharField(max_length=40)
    reason = models.TextField()
    created = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.gtin} {self.lot}"
