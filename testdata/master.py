# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Testiaineiston perustiedot: kuvitteelliset toimijat, sijainnit, tuotteet, roolit, käyttäjät ja mobiilinäytöt.

Vain automaattitestien käyttöön (testdata.load); sovellus ei tuo tätä pakettia. Kaikki nimet ja tunnisteet ovat keksittyjä.
"""
from __future__ import annotations

from django.contrib.auth.models import Group, Permission, User

from core import gs1
from core.i18n import L
from core.menu import ITEMS
from core.models import Location, Party, Profile, Role, TradeItem

ORGANIC = "EU organic FI-EKO"

PARTIES = [
    # key, nimi, gcp, vaihe, kaupunki, maakunta, lat, lon, väri, y-tunnus, sertifikaatit, kuvaus
    ("kivela", "Marjatila Kivelä", "6430011", "producer", "Suonenjoki", "Pohjois-Savo", 62.627, 27.122, "#e53950", "3141592-6",
     ["GlobalG.A.P."], L(
         "A third-generation family farm growing strawberries on 24 hectares of sandy ridge soil in Suonenjoki.",
         "Kolmannen polven perhetila, joka viljelee mansikkaa 24 hehtaarilla Suonenjoen harjumailla.",
         "En familjegård i tredje generationen som odlar jordgubbar på 24 hektar åsmark i Suonenjoki.",
         "Ein Familienbetrieb in dritter Generation, der auf 24 Hektar Sandböden in Suonenjoki Erdbeeren anbaut.")),
    ("hiekkaharju", "Hiekkaharjun Marjatila", "6430022", "producer", "Kangasala", "Pirkanmaa", 61.464, 24.072, "#d81b60", "2718281-8",
     ["GlobalG.A.P."], L(
         "Raspberries grown in high tunnels on the Kangasala ridge; picked by hand every second day.",
         "Vadelmaa korkeissa tunneleissa Kangasalan harjulla; poimitaan käsin joka toinen päivä.",
         "Hallon som odlas i höga tunnlar på Kangasalaåsen; plockas för hand varannan dag.",
         "Himbeeren aus hohen Folientunneln am Kangasala-Os; jeden zweiten Tag von Hand gepflückt.")),
    ("kainuu", "Kainuun Metsämarja Oy", "6430033", "producer", "Kuhmo", "Kainuu", 64.128, 29.519, "#3949ab", "1618033-9",
     [ORGANIC], L(
         "Buys wild bilberries from local pickers in certified organic picking areas around Kuhmo.",
         "Ostaa luonnonmustikkaa paikallisilta poimijoilta luomusertifioiduilta keruualueilta Kuhmon ympäristöstä.",
         "Köper vilda blåbär av lokala plockare i ekologiskt certifierade plockområden runt Kuhmo.",
         "Kauft wilde Heidelbeeren von örtlichen Sammlern in bio-zertifizierten Sammelgebieten rund um Kuhmo.")),
    ("lappi", "Lapin Suomarja Oy", "6430044", "producer", "Pelkosenniemi", "Lappi", 67.110, 27.510, "#f39c12", "1414213-5",
     [ORGANIC], L(
         "Cloudberries from the open bogs of Eastern Lapland, picked in July and cooled within hours.",
         "Lakkaa Itä-Lapin avosoilta, poimitaan heinäkuussa ja jäähdytetään muutamassa tunnissa.",
         "Hjortron från Östra Lapplands öppna myrar, plockade i juli och kylda inom några timmar.",
         "Moltebeeren aus den offenen Mooren Ostlapplands, im Juli gepflückt und binnen Stunden gekühlt.")),
    ("mynamaki", "Mynämäen Herukkatila", "6430055", "producer", "Mynämäki", "Varsinais-Suomi", 60.679, 21.990, "#6a1b9a", "1732050-8",
     ["GlobalG.A.P."], L(
         "Blackcurrants machine-harvested on clay fields in Southwest Finland and frozen the next day.",
         "Mustaherukkaa konekorjattuna Varsinais-Suomen savipelloilta, pakastetaan seuraavana päivänä.",
         "Svarta vinbär maskinskördade på lerjordar i Egentliga Finland och frysta följande dag.",
         "Schwarze Johannisbeeren, maschinell auf Lehmfeldern Südwestfinnlands geerntet und am Folgetag tiefgefroren.")),
    ("pakkaamo", "Savon Marjapakkaamo Oy", "6430100", "packer", "Suonenjoki", "Pohjois-Savo", 62.618, 27.140, "#00bdf3", "2236067-9",
     ["FSSC 22000"], L(
         "Packs Finnish berries into consumer packs under the Poimu brand and freezes blackcurrants.",
         "Pakkaa suomalaiset marjat Poimu-kuluttajapakkauksiin ja pakastaa mustaherukat.",
         "Packar finska bär i Poimu-konsumentförpackningar och fryser svarta vinbär.",
         "Verpackt finnische Beeren in Poimu-Verbraucherpackungen und friert Johannisbeeren ein.")),
    ("tukku", "Pohjolan Tuoretukku Oy", "6430200", "wholesale", "Vantaa", "Uusimaa", 60.312, 24.968, "#5e95c8", "2645751-3",
     ["IFS Logistics"], L(
         "Fresh and frozen produce wholesaler; distribution centre in Vantaa serving stores across Finland.",
         "Tuore- ja pakastetuotteiden tukku; Vantaan jakelukeskus palvelee kauppoja koko Suomessa.",
         "Grossist för färska och frysta varor; distributionscentralen i Vanda betjänar butiker i hela Finland.",
         "Großhändler für Frische- und Tiefkühlware; das Verteilzentrum in Vantaa beliefert Läden in ganz Finnland.")),
    ("virta", "Kylmäkuljetus Virta Oy", "6430400", "wholesale", "Kuopio", "Pohjois-Savo", 62.892, 27.678, "#26a69a", "3316624-7",
     [], L(
         "Temperature-controlled road transport; every trailer reports its temperature as EPCIS sensor data.",
         "Lämpösäädellyt maantiekuljetukset; jokainen perävaunu raportoi lämpötilansa EPCIS-anturitietona.",
         "Temperaturstyrda vägtransporter; varje släp rapporterar sin temperatur som EPCIS-sensordata.",
         "Temperaturgeführter Straßentransport; jeder Auflieger meldet seine Temperatur als EPCIS-Sensordaten.")),
    ("kauppa", "Kauppakulma Oy", "6430300", "retail", "Helsinki", "Uusimaa", 60.170, 24.940, "#f6a723", "2449489-7",
     [], L(
         "A grocery chain with neighbourhood stores in Helsinki, Tampere and Kuopio.",
         "Päivittäistavaraketju, jolla on lähikauppoja Helsingissä, Tampereella ja Kuopiossa.",
         "En dagligvarukedja med närbutiker i Helsingfors, Tammerfors och Kuopio.",
         "Eine Lebensmittelkette mit Nachbarschaftsläden in Helsinki, Tampere und Kuopio.")),
    ("valvonta", "Elintarvikevalvonta (testi)", "6430900", "authority", "Helsinki", "Uusimaa", 60.190, 24.920, "#90a4ae", "",
     [], L("Food control authority (test role).", "Elintarvikevalvonta (testirooli).",
           "Livsmedelstillsyn (testroll).", "Lebensmittelüberwachung (Testrolle).")),
]

# key, puolue, ref, laajennus, nimi, tyyppi, lat, lon, lisätiedot
LOCATIONS = [
    ("kivela-farm", "kivela", 1, "", L("Kivelä farm yard", "Kivelän tilakeskus", "Kiveläs gårdscentrum", "Hof Kivelä"), "farm", 62.627, 27.122, {}),
    ("kivela-l3", "kivela", 1, "3", L("Field 3 Kotipelto", "Lohko 3 Kotipelto", "Skifte 3 Kotipelto", "Feld 3 Kotipelto"), "field", 62.631, 27.115, {"variety": "Polka", "parcel": "778-12-0345-3", "ha": 6.2}),
    ("kivela-l5", "kivela", 1, "5", L("Field 5 Rantapelto", "Lohko 5 Rantapelto", "Skifte 5 Rantapelto", "Feld 5 Rantapelto"), "field", 62.620, 27.131, {"variety": "Honeoye", "parcel": "778-12-0345-5", "ha": 4.8}),
    ("kivela-l7", "kivela", 1, "7", L("Field 7 Mäkipelto", "Lohko 7 Mäkipelto", "Skifte 7 Mäkipelto", "Feld 7 Mäkipelto"), "field", 62.635, 27.104, {"variety": "Polka", "parcel": "778-12-0345-7", "ha": 5.5}),
    ("hiekka-farm", "hiekkaharju", 1, "", L("Hiekkaharju farm", "Hiekkaharjun tila", "Hiekkaharju gård", "Hof Hiekkaharju"), "farm", 61.464, 24.072, {}),
    ("hiekka-t1", "hiekkaharju", 1, "11", L("Tunnels 1–4", "Tunnelit 1–4", "Tunnlar 1–4", "Tunnel 1–4"), "field", 61.466, 24.070, {"variety": "Glen Ample", "parcel": "211-05-0098-1", "ha": 1.6}),
    ("hiekka-t5", "hiekkaharju", 1, "15", L("Tunnels 5–8", "Tunnelit 5–8", "Tunnlar 5–8", "Tunnel 5–8"), "field", 61.462, 24.077, {"variety": "Glen Ample", "parcel": "211-05-0098-2", "ha": 1.4}),
    ("kainuu-station", "kainuu", 1, "", L("Kuhmo buying station", "Ostopiste Kuhmo", "Uppköpsställe Kuhmo", "Ankaufstelle Kuhmo"), "buying", 64.128, 29.519, {}),
    ("kainuu-a1", "kainuu", 1, "21", L("Picking area Lentiira", "Keruualue Lentiira", "Plockområde Lentiira", "Sammelgebiet Lentiira"), "forest", 64.360, 29.820, {"variety": "Vaccinium myrtillus", "parcel": "KAI-LUOMU-0412", "ha": 1850}),
    ("kainuu-a2", "kainuu", 1, "22", L("Picking area Iivantiira", "Keruualue Iivantiira", "Plockområde Iivantiira", "Sammelgebiet Iivantiira"), "forest", 64.545, 29.600, {"variety": "Vaccinium myrtillus", "parcel": "KAI-LUOMU-0413", "ha": 2240}),
    ("lappi-station", "lappi", 1, "", L("Pelkosenniemi buying station", "Ostopiste Pelkosenniemi", "Uppköpsställe Pelkosenniemi", "Ankaufstelle Pelkosenniemi"), "buying", 67.110, 27.510, {}),
    ("lappi-a1", "lappi", 1, "31", L("Picking area Luosto bogs", "Keruualue Luoston aavat", "Plockområde Luostomyrarna", "Sammelgebiet Luosto-Moore"), "forest", 67.170, 27.000, {"variety": "Rubus chamaemorus", "parcel": "LAP-LUOMU-0077", "ha": 3100}),
    ("lappi-a2", "lappi", 1, "32", L("Picking area Pyhä bogs", "Keruualue Pyhän suot", "Plockområde Pyhämyrarna", "Sammelgebiet Pyhä-Moore"), "forest", 67.000, 27.230, {"variety": "Rubus chamaemorus", "parcel": "LAP-LUOMU-0078", "ha": 2650}),
    ("myn-farm", "mynamaki", 1, "", L("Mynämäki farm", "Mynämäen tila", "Mynämäki gård", "Hof Mynämäki"), "farm", 60.679, 21.990, {}),
    ("myn-l2", "mynamaki", 1, "2", L("Field 2 Ojapelto", "Lohko 2 Ojapelto", "Skifte 2 Ojapelto", "Feld 2 Ojapelto"), "field", 60.683, 21.981, {"variety": "Mortti", "parcel": "503-07-0117-2", "ha": 9.4}),
    ("myn-l4", "mynamaki", 1, "4", L("Field 4 Isopelto", "Lohko 4 Isopelto", "Skifte 4 Isopelto", "Feld 4 Isopelto"), "field", 60.672, 22.004, {"variety": "Ola", "parcel": "503-07-0117-4", "ha": 11.0}),
    ("pak-dock", "pakkaamo", 1, "", L("Packing house, receiving", "Pakkaamo, vastaanotto", "Packeri, mottagning", "Packbetrieb, Wareneingang"), "packing", 62.618, 27.140, {}),
    ("pak-line", "pakkaamo", 1, "41", L("Packing line 1", "Pakkauslinja 1", "Packlinje 1", "Verpackungslinie 1"), "packing", 62.618, 27.140, {}),
    ("pak-iqf", "pakkaamo", 1, "42", L("IQF freezing tunnel", "IQF-pakastustunneli", "IQF-frystunnel", "IQF-Gefriertunnel"), "packing", 62.618, 27.140, {}),
    ("pak-cold", "pakkaamo", 1, "43", L("Cold store +2 °C", "Kylmävarasto +2 °C", "Kyllager +2 °C", "Kühllager +2 °C"), "cold", 62.618, 27.140, {}),
    ("pak-frz", "pakkaamo", 1, "44", L("Freezer store −22 °C", "Pakastevarasto −22 °C", "Fryslager −22 °C", "Tiefkühllager −22 °C"), "cold", 62.618, 27.140, {}),
    ("dc", "tukku", 1, "", L("Vantaa distribution centre", "Vantaan jakelukeskus", "Vanda distributionscentral", "Verteilzentrum Vantaa"), "dc", 60.312, 24.968, {}),
    ("dc-cold", "tukku", 1, "51", L("Fresh store +2 °C", "Tuorevarasto +2 °C", "Färsklager +2 °C", "Frischelager +2 °C"), "cold", 60.312, 24.968, {}),
    ("dc-frz", "tukku", 1, "52", L("Freezer store −22 °C", "Pakastevarasto −22 °C", "Fryslager −22 °C", "Tiefkühllager −22 °C"), "cold", 60.312, 24.968, {}),
    ("dc-dock", "tukku", 1, "53", L("Outbound dock", "Lähtölaituri", "Utlastningsramp", "Warenausgang"), "dock", 60.312, 24.968, {}),
    ("virta-hq", "virta", 1, "", L("Virta terminal Kuopio", "Virran terminaali Kuopio", "Virtas terminal Kuopio", "Virta-Terminal Kuopio"), "office", 62.892, 27.678, {}),
    ("virta-t1", "virta", 1, "61", L("Reefer trailer RKV-512", "Kylmäperävaunu RKV-512", "Kylsläp RKV-512", "Kühlauflieger RKV-512"), "vehicle", 62.892, 27.678, {}),
    ("virta-t2", "virta", 1, "62", L("Reefer trailer RKV-618", "Kylmäperävaunu RKV-618", "Kylsläp RKV-618", "Kühlauflieger RKV-618"), "vehicle", 62.892, 27.678, {}),
    ("kauppa-hq", "kauppa", 1, "", L("Kauppakulma head office", "Kauppakulman pääkonttori", "Kauppakulmas huvudkontor", "Kauppakulma Zentrale"), "office", 60.170, 24.940, {}),
    ("st-kallio", "kauppa", 11, "", L("Kauppakulma Kallio, Helsinki", "Kauppakulma Kallio, Helsinki", "Kauppakulma Berghäll, Helsingfors", "Kauppakulma Kallio, Helsinki"), "store", 60.1841, 24.9497, {"weight": 0.40}),
    ("st-hervanta", "kauppa", 12, "", L("Kauppakulma Hervanta, Tampere", "Kauppakulma Hervanta, Tampere", "Kauppakulma Hervanta, Tammerfors", "Kauppakulma Hervanta, Tampere"), "store", 61.4507, 23.8510, {"weight": 0.35}),
    ("st-puijo", "kauppa", 13, "", L("Kauppakulma Puijonlaakso, Kuopio", "Kauppakulma Puijonlaakso, Kuopio", "Kauppakulma Puijonlaakso, Kuopio", "Kauppakulma Puijonlaakso, Kuopio"), "store", 62.9050, 27.6510, {"weight": 0.25}),
    ("valvonta-hq", "valvonta", 1, "", L("Office", "Toimisto", "Kontor", "Büro"), "office", 60.190, 24.920, {}),
]

BERRIES = {
    # avain: (tila, irtonimike, kuluttajanimike, netto g, ltk-kpl, säilyvyys pv, lämpö, väri, laatikon paino kg, sertifikaatti)
    "strawberry": ("kivela", L("Strawberry, fresh, bulk", "Mansikka, tuore, irto", "Jordgubbe, färsk, lösvikt", "Erdbeere, frisch, lose"),
                   L("Poimu Strawberry 500 g", "Poimu Mansikka 500 g", "Poimu Jordgubbar 500 g", "Poimu Erdbeeren 500 g"),
                   500, 8, 5, "fresh", "#e53950", 5.0, None),
    "raspberry": ("hiekkaharju", L("Raspberry, fresh, bulk", "Vadelma, tuore, irto", "Hallon, färsk, lösvikt", "Himbeere, frisch, lose"),
                  L("Poimu Raspberry 200 g", "Poimu Vadelma 200 g", "Poimu Hallon 200 g", "Poimu Himbeeren 200 g"),
                  200, 12, 4, "fresh", "#d81b60", 2.0, None),
    "bilberry": ("kainuu", L("Wild bilberry, fresh, bulk", "Metsämustikka, tuore, irto", "Vilda blåbär, färska, lösvikt", "Wildheidelbeere, frisch, lose"),
                 L("Poimu Organic Wild Bilberry 250 g", "Poimu Luomu Metsämustikka 250 g", "Poimu Ekologiska vilda blåbär 250 g", "Poimu Bio-Wildheidelbeeren 250 g"),
                 250, 10, 7, "fresh", "#3949ab", 5.0, ORGANIC),
    "cloudberry": ("lappi", L("Cloudberry, fresh, bulk", "Lakka, tuore, irto", "Hjortron, färska, lösvikt", "Moltebeere, frisch, lose"),
                   L("Poimu Organic Cloudberry 150 g", "Poimu Luomu Lakka 150 g", "Poimu Ekologiska hjortron 150 g", "Poimu Bio-Moltebeeren 150 g"),
                   150, 12, 5, "fresh", "#f39c12", 2.0, ORGANIC),
    "blackcurrant": ("mynamaki", L("Blackcurrant, fresh, bulk", "Mustaherukka, tuore, irto", "Svarta vinbär, färska, lösvikt", "Schwarze Johannisbeere, frisch, lose"),
                     L("Poimu Blackcurrant 400 g, frozen", "Poimu Mustaherukka 400 g, pakaste", "Poimu Svarta vinbär 400 g, fryst", "Poimu Schwarze Johannisbeeren 400 g, tiefgekühlt"),
                     400, 10, 540, "frozen", "#6a1b9a", 10.0, None),
}

ROLES = [
    # koodi, nimet, ikoni, väri, vaihe, näkee kaiken, valikot
    ("admin", L("Administrator", "Pääkäyttäjä", "Huvudanvändare", "Administrator"), "fa-user-gear", "#00bdf3", "", True, list(ITEMS)),
    ("producer", L("Grower / producer", "Viljelijä / tuottaja", "Odlare / producent", "Erzeuger"), "fa-seedling", "#8bc34a", "producer", False,
     ["dashboard", "monitor", "process", "process_models", "capture", "passports", "mobile", "assistant"]),
    ("packer", L("Packing house", "Pakkaamo", "Packeri", "Packbetrieb"), "fa-boxes-packing", "#00bdf3", "packer", False,
     ["dashboard", "monitor", "process", "process_models", "capture", "passports", "mobile", "assistant", "products"]),
    ("wholesale", L("Wholesale / logistics", "Tukku / logistiikka", "Grossist / logistik", "Großhandel / Logistik"), "fa-truck-fast", "#5e95c8", "wholesale", False,
     ["dashboard", "monitor", "process", "process_models", "capture", "mobile", "assistant", "connections"]),
    ("retail", L("Retail store", "Kauppa", "Butik", "Einzelhandel"), "fa-store", "#f6a723", "retail", False,
     ["dashboard", "monitor", "process", "process_models", "passports", "mobile", "assistant"]),
    ("authority", L("Authority", "Viranomainen", "Myndighet", "Behörde"), "fa-scale-balanced", "#90a4ae", "authority", True,
     ["dashboard", "monitor", "process", "passports", "assistant", "parties", "products"]),
]

USERS = [
    # tunnus, nimi, rooli, toimija, sijainti
    ("admin", ("Ada", "Admin"), "admin", None, None),
    ("viljelija", ("Ville", "Kivelä"), "producer", "kivela", "kivela-farm"),
    ("pakkaamo", ("Pia", "Pakkanen"), "packer", "pakkaamo", "pak-line"),
    ("tukku", ("Teemu", "Tukkila"), "wholesale", "tukku", "dc"),
    ("kuljettaja", ("Kalle", "Virta"), "wholesale", "virta", "virta-t1"),
    ("kauppa", ("Kaisa", "Kauppinen"), "retail", "kauppa", "st-kallio"),
    ("valvoja", ("Veera", "Valvonen"), "authority", "valvonta", "valvonta-hq"),
]


def ensure_roles(only=None):
    for i, (code, names, icon, color, stage, sees, menus) in enumerate(ROLES):
        if only and code not in only:
            continue
        g, _ = Group.objects.get_or_create(name=names["fi"])
        role, created = Role.objects.get_or_create(code=code, defaults={"group": g, "names": names, "icon": icon, "color": color,
                                                                        "stage": stage, "sees_all": sees, "order": i * 10})
        if created:
            perms = Permission.objects.filter(content_type__app_label="core", codename__in=[f"menu_{m}" for m in menus])
            g.permissions.set(perms)
    # perustietojen ylläpito: pääkäyttäjä luo, muokkaa ja poistaa toimijoita ja tuotteita
    admin = Role.objects.filter(code="admin").select_related("group").first()
    if admin:
        admin.group.permissions.add(*Permission.objects.filter(
            content_type__app_label="core", codename__in=[f"{a}_{m}" for a in ("add", "change", "delete") for m in ("party", "tradeitem")]))


def build_master():
    parties = {}
    for key, name, gcp, stage, city, region, lat, lon, color, bid, certs, desc in PARTIES:
        p, _ = Party.objects.update_or_create(
            gln=gs1.gln(gcp, 1),
            defaults=dict(name=name, gcp=gcp, stage=stage, city=city, region=region, lat=lat, lon=lon, color=color,
                          business_id=bid, certifications=certs, description=desc, public=stage != "authority"))
        gs1.register_prefix(gcp)
        parties[key] = p
    locs = {}
    for key, pk, ref, ext, name, kind, lat, lon, attrs in LOCATIONS:
        p = parties[pk]
        g = gs1.gln(p.gcp, ref)
        lo, _ = Location.objects.update_or_create(gln=g, ext=ext, defaults=dict(party=p, name=name, kind=kind, lat=lat, lon=lon, attrs=attrs))
        locs[key] = lo
    items = {}
    pack = parties["pakkaamo"]
    for n, (berry, (farm, bulk_name, cons_name, net, per_case, shelf, temp, color, crate, cert)) in enumerate(BERRIES.items()):
        fp = parties[farm]
        bulk, _ = TradeItem.objects.update_or_create(
            gtin=gs1.gtin14(gs1.with_check(fp.gcp + "00010")),
            defaults=dict(owner=fp, name=bulk_name, level="bulk", berry=berry, net_g=0, temp_class="fresh", shelf_days=3,
                          color=color, attrs={"crate_kg": crate}))
        cons, _ = TradeItem.objects.update_or_create(
            gtin=gs1.gtin14(gs1.with_check(pack.gcp + f"001{n + 1:02d}")),
            defaults=dict(owner=pack, name=cons_name, brand="Poimu", level="consumer", berry=berry, net_g=net,
                          temp_class=temp, shelf_days=shelf, color=color, attrs={"certification": cert} if cert else {}))
        case_name = {k: f"{v} · {per_case} ×" for k, v in cons_name.items()}
        case, _ = TradeItem.objects.update_or_create(
            gtin=gs1.case_gtin(cons.gtin13),
            defaults=dict(owner=pack, name=case_name, brand="Poimu", level="case", berry=berry, contains=cons,
                          contains_qty=per_case, net_g=net * per_case, temp_class=temp, shelf_days=shelf, color=color))
        items[berry] = {"bulk": bulk, "consumer": cons, "case": case, "farm": fp, "per_case": per_case, "net": net,
                        "shelf": shelf, "temp": temp, "crate": crate}
    return parties, locs, items


def ensure_users(parties, locs):
    for username, (first, last), role, pk, lk in USERS:
        u, created = User.objects.get_or_create(username=username, defaults={"first_name": first, "last_name": last})
        if created:
            u.set_password(username)
            if username == "admin":
                u.is_superuser = u.is_staff = True
            u.save()
        u.groups.add(Role.objects.get(code=role).group)
        prof, _ = Profile.objects.get_or_create(user=u)
        prof.party = parties.get(pk) if pk else None
        prof.location = locs.get(lk) if lk else None
        prof.save()


def F(fid, ftype, label, **kw):
    d = {"id": fid, "type": ftype, "label": label, "required": kw.pop("required", True)}
    d.update(kw)
    return d


SCREENS = [
    ("producer", L("Harvest", "Sadonkorjuu", "Skörd", "Ernte"), "fa-seedling", "#8bc34a", "ObjectEvent", "ADD", "commissioning", "active",
     L("Record the berries picked today. The lot number is created automatically.",
       "Kirjaa tänään poimitut marjat. Eränumero muodostuu automaattisesti.",
       "Registrera dagens plockade bär. Partinumret skapas automatiskt.",
       "Erfassen Sie die heute gepflückten Beeren. Die Chargennummer wird automatisch erzeugt."),
     [F("h1", "harvest", L("Field and harvest date", "Lohko ja korjuupäivä", "Skifte och skördedatum", "Feld und Erntedatum")),
      F("q1", "product_qty", L("Berries and weight (kg)", "Marjat ja paino (kg)", "Bär och vikt (kg)", "Beeren und Gewicht (kg)"), level="bulk", lot_mode="auto", target="quantityList"),
      F("c1", "crates", L("Crates", "Laatikoita", "Lådor", "Kisten"), required=False),
      F("g1", "gps", L("Location", "Sijainti", "Position", "Standort"), required=False)]),
    ("producer", L("Build a pallet", "Lavan kokoaminen", "Bygg en pall", "Palette bilden"), "fa-pallet", "#8bc34a", "AggregationEvent", "ADD", "packing", "in_progress",
     L("Print a new SSCC label and record which harvest lot is on the pallet.",
       "Tulosta uusi SSCC-lavalappu ja kirjaa, mikä sadonkorjuuerä lavalla on.",
       "Skriv ut en ny SSCC-etikett och registrera vilket skördeparti som finns på pallen.",
       "Drucken Sie ein neues SSCC-Etikett und erfassen Sie, welche Erntecharge auf der Palette ist."),
     [F("p1", "new_sscc", L("New pallet label", "Uusi lavatunniste", "Ny pallettikett", "Neues Palettenetikett")),
      F("q1", "product_qty", L("Lot on the pallet (kg)", "Lavan erä (kg)", "Parti på pallen (kg)", "Charge auf der Palette (kg)"), level="bulk", lot_mode="stock", target="childQuantityList")]),
    ("producer", L("Ship to packing house", "Lähetys pakkaamolle", "Skicka till packeriet", "Versand an Packbetrieb"), "fa-truck-ramp-box", "#8bc34a", "ObjectEvent", "OBSERVE", "shipping", "in_transit",
     L("Scan the pallets loaded on the truck.", "Skannaa autoon lastatut lavat.", "Skanna pallarna som lastats på bilen.", "Scannen Sie die verladenen Paletten."),
     [F("s1", "scan_sscc", L("Pallets", "Lavat", "Pallar", "Paletten"), multiple=True, source="mine", target="epcList"),
      F("d1", "destination", L("Receiver", "Vastaanottaja", "Mottagare", "Empfänger"), stage="packer"),
      F("b1", "biz_tx", L("Despatch advice no.", "Lähetysluettelon nro", "Följesedelnr", "Lieferschein-Nr."), tx_type="desadv", required=False)]),
    ("packer", L("Receive delivery", "Vastaanotto", "Mottagning", "Wareneingang"), "fa-dolly", "#00bdf3", "ObjectEvent", "OBSERVE", "receiving", "in_progress",
     L("Scan the arriving pallets and measure the berry temperature.", "Skannaa saapuvat lavat ja mittaa marjojen lämpötila.",
       "Skanna inkommande pallar och mät bärens temperatur.", "Scannen Sie ankommende Paletten und messen Sie die Beerentemperatur."),
     [F("s1", "scan_sscc", L("Arriving pallets", "Saapuvat lavat", "Inkommande pallar", "Ankommende Paletten"), multiple=True, source="incoming", target="epcList"),
      F("t1", "temperature", L("Berry temperature °C", "Marjojen lämpötila °C", "Bärens temperatur °C", "Beerentemperatur °C"))]),
    ("packer", L("Quality check", "Laaduntarkastus", "Kvalitetskontroll", "Qualitätsprüfung"), "fa-star-half-stroke", "#00bdf3", "ObjectEvent", "OBSERVE", "inspecting", "conformant",
     L("Sample the lot: sugar content (°Brix) and quality class.", "Näytteenotto: sokeripitoisuus (°Brix) ja laatuluokka.",
       "Provtagning: sockerhalt (°Brix) och kvalitetsklass.", "Probenahme: Zuckergehalt (°Brix) und Qualitätsklasse."),
     [F("q1", "product_qty", L("Lot (kg)", "Erä (kg)", "Parti (kg)", "Charge (kg)"), level="bulk", lot_mode="stock", target="quantityList"),
      F("k1", "quality", L("Quality", "Laatu", "Kvalitet", "Qualität"))]),
    ("packer", L("Pack into consumer packs", "Pakkaus kuluttajapakkauksiin", "Packa i konsumentförpackningar", "In Verbraucherpackungen verpacken"), "fa-boxes-packing", "#00bdf3", "TransformationEvent", "", "commissioning", "active",
     L("Choose the harvest lots and the packed product. Origin is carried over to the new lot automatically.",
       "Valitse sadonkorjuuerät ja pakattu tuote. Alkuperätieto siirtyy uuteen erään automaattisesti.",
       "Välj skördepartierna och den packade produkten. Ursprunget förs automatiskt över till det nya partiet.",
       "Wählen Sie die Erntechargen und das verpackte Produkt. Die Herkunft wird automatisch auf die neue Charge übertragen."),
     [F("i1", "input_lots", L("Harvest lots used (kg)", "Käytetyt sadonkorjuuerät (kg)", "Använda skördepartier (kg)", "Verwendete Erntechargen (kg)")),
      F("q1", "product_qty", L("Packed product and packs", "Pakattu tuote ja kpl", "Packad produkt och st", "Verpacktes Produkt und Stück"), level="consumer", lot_mode="auto", target="outputQuantityList"),
      F("b1", "best_before", L("Best before", "Parasta ennen", "Bäst före", "Mindestens haltbar bis"), required=False)]),
    ("packer", L("Palletise cases", "Lavaus", "Pallettering", "Palettieren"), "fa-pallet", "#00bdf3", "AggregationEvent", "ADD", "packing", "in_progress",
     L("Label a new pallet and record the cases on it.", "Merkitse uusi lava ja kirjaa sen laatikot.", "Märk en ny pall och registrera kartongerna.", "Etikettieren Sie eine neue Palette und erfassen Sie die Kartons."),
     [F("p1", "new_sscc", L("New pallet label", "Uusi lavatunniste", "Ny pallettikett", "Neues Palettenetikett")),
      F("q1", "product_qty", L("Cases", "Laatikot", "Kartonger", "Kartons"), level="case", lot_mode="manual", target="childQuantityList")]),
    ("packer", L("Ship to wholesale", "Lähetys tukkuun", "Skicka till grossist", "Versand an Großhandel"), "fa-truck-ramp-box", "#00bdf3", "ObjectEvent", "OBSERVE", "shipping", "in_transit",
     L("Scan the pallets of this shipment.", "Skannaa tämän lähetyksen lavat.", "Skanna pallarna i denna sändning.", "Scannen Sie die Paletten dieser Sendung."),
     [F("s1", "scan_sscc", L("Pallets", "Lavat", "Pallar", "Paletten"), multiple=True, source="mine", target="epcList"),
      F("d1", "destination", L("Receiver", "Vastaanottaja", "Mottagare", "Empfänger"), stage="wholesale"),
      F("b1", "biz_tx", L("Despatch advice no.", "Lähetysluettelon nro", "Följesedelnr", "Lieferschein-Nr."), tx_type="desadv", required=False)]),
    ("wholesale", L("Receive at DC", "Vastaanotto jakelukeskukseen", "Mottagning i DC", "Wareneingang im Verteilzentrum"), "fa-dolly", "#5e95c8", "ObjectEvent", "OBSERVE", "receiving", "in_progress",
     L("Scan arriving pallets; sender and despatch advice are filled in from the shipping event.",
       "Skannaa saapuvat lavat; lähettäjä ja lähetysluettelo täydentyvät lähetystapahtumasta.",
       "Skanna inkommande pallar; avsändare och följesedel fylls i från sändningshändelsen.",
       "Scannen Sie ankommende Paletten; Absender und Lieferschein werden aus dem Versandereignis übernommen."),
     [F("s1", "scan_sscc", L("Arriving pallets", "Saapuvat lavat", "Inkommande pallar", "Ankommende Paletten"), multiple=True, source="incoming", target="epcList"),
      F("t1", "temperature", L("Product temperature °C", "Tuotteen lämpötila °C", "Produkttemperatur °C", "Produkttemperatur °C"))]),
    ("wholesale", L("Cold store check", "Kylmävaraston tarkastus", "Kontroll av kyllager", "Kühllagerkontrolle"), "fa-temperature-low", "#5e95c8", "ObjectEvent", "OBSERVE", "storing", "sellable_not_accessible",
     L("Record the storage temperature of the pallets.", "Kirjaa lavojen varastolämpötila.", "Registrera pallarnas lagertemperatur.", "Erfassen Sie die Lagertemperatur der Paletten."),
     [F("s1", "scan_sscc", L("Pallets", "Lavat", "Pallar", "Paletten"), multiple=True, source="mine", target="epcList", required=False),
      F("t1", "temperature", L("Storage temperature °C", "Varastolämpötila °C", "Lagertemperatur °C", "Lagertemperatur °C"))]),
    ("wholesale", L("Load and transport", "Lastaus ja kuljetus", "Lastning och transport", "Verladen und Transport"), "fa-truck", "#26a69a", "ObjectEvent", "OBSERVE", "transporting", "in_transit",
     L("The driver scans the loaded units; the trailer temperature is sent as sensor data.",
       "Kuljettaja skannaa lastatut yksiköt; perävaunun lämpötila lähtee anturitietona.",
       "Föraren skannar de lastade enheterna; släpets temperatur skickas som sensordata.",
       "Der Fahrer scannt die verladenen Einheiten; die Aufliegertemperatur wird als Sensordaten gesendet."),
     [F("s1", "scan_sscc", L("Loaded units", "Lastatut yksiköt", "Lastade enheter", "Verladene Einheiten"), multiple=True, source="transit", target="epcList"),
      F("t1", "temperature", L("Trailer temperature °C", "Perävaunun lämpötila °C", "Släpets temperatur °C", "Aufliegertemperatur °C")),
      F("g1", "gps", L("Location", "Sijainti", "Position", "Standort"), required=False)]),
    ("retail", L("Receive at store", "Vastaanotto kauppaan", "Mottagning i butik", "Wareneingang im Laden"), "fa-dolly", "#f6a723", "ObjectEvent", "OBSERVE", "receiving", "in_progress",
     L("Scan the roll cage label when the delivery arrives.", "Skannaa rullakon tunniste, kun toimitus saapuu.",
       "Skanna rullburens etikett när leveransen kommer.", "Scannen Sie das Rollbehälteretikett bei Ankunft der Lieferung."),
     [F("s1", "scan_sscc", L("Roll cages", "Rullakot", "Rullburar", "Rollbehälter"), multiple=True, source="incoming", target="epcList"),
      F("t1", "temperature", L("Product temperature °C", "Tuotteen lämpötila °C", "Produkttemperatur °C", "Produkttemperatur °C"), required=False)]),
    ("retail", L("Stock the shelf", "Hyllytys", "Fyll på hyllan", "Regal auffüllen"), "fa-store", "#f6a723", "ObjectEvent", "OBSERVE", "stocking", "sellable_accessible",
     L("Record the packs put on the shelf.", "Kirjaa hyllyyn viedyt pakkaukset.", "Registrera förpackningarna som ställts på hyllan.", "Erfassen Sie die ins Regal gestellten Packungen."),
     [F("q1", "product_qty", L("Product, lot and packs", "Tuote, erä ja kpl", "Produkt, parti och st", "Produkt, Charge und Stück"), level="consumer", lot_mode="stock", target="quantityList")]),
    ("retail", L("Waste", "Hävikki", "Svinn", "Abschrift"), "fa-trash-can", "#f6a723", "ObjectEvent", "OBSERVE", "destroying", "destroyed",
     L("Record packs removed from sale.", "Kirjaa myynnistä poistetut pakkaukset.", "Registrera förpackningar som tagits ur försäljning.", "Erfassen Sie aus dem Verkauf genommene Packungen."),
     [F("q1", "product_qty", L("Product, lot and packs", "Tuote, erä ja kpl", "Produkt, parti och st", "Produkt, Charge und Stück"), level="consumer", lot_mode="stock", target="quantityList"),
      F("n1", "note", L("Reason", "Syy", "Orsak", "Grund"), required=False)]),
]


def ensure_screens():
    from mobile.models import Screen
    if Screen.objects.exists():
        return
    for i, (role, title, icon, color, et, action, step, disp, help_, fields) in enumerate(SCREENS):
        Screen.objects.create(role=Role.objects.get(code=role), title=title, help=help_, icon=icon, color=color,
                              event_type=et, action=action or "ADD", biz_step=step, disposition=disp, fields=fields, order=i)
