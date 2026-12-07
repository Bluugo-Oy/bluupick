# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Testiaineiston marjapassit: kuluttajalle kansantajuinen tarina ja vinkit neljällä kielellä."""
from core.i18n import L

from passport.models import SECTIONS, Passport

STORIES = {
    "strawberry": (
        L("Picked by hand in the morning on the sandy ridge fields of Suonenjoki, cooled within an hour and packed the same evening.",
          "Poimittu käsin aamulla Suonenjoen harjupelloilla, jäähdytetty tunnin sisällä ja pakattu samana iltana.",
          "Handplockade på morgonen på Suonenjokis åsfält, kylda inom en timme och packade samma kväll.",
          "Morgens von Hand auf den Sandfeldern von Suonenjoki gepflückt, binnen einer Stunde gekühlt und noch am selben Abend verpackt."),
        L("Keep in the fridge and rinse just before eating. Best within two days.",
          "Säilytä jääkaapissa ja huuhtele juuri ennen syömistä. Parhaimmillaan kahden päivän sisällä.",
          "Förvara i kylskåp och skölj precis före förtäring. Bäst inom två dagar.",
          "Im Kühlschrank aufbewahren und erst kurz vor dem Verzehr waschen. Am besten innerhalb von zwei Tagen.")),
    "raspberry": (
        L("Grown in high tunnels in Kangasala, which protect the berries from rain. Picked straight into the punnet you are holding.",
          "Kasvatettu Kangasalan korkeissa tunneleissa, jotka suojaavat marjoja sateelta. Poimittu suoraan tähän rasiaan.",
          "Odlade i höga tunnlar i Kangasala som skyddar bären mot regn. Plockade direkt i askn du håller i.",
          "In hohen Folientunneln in Kangasala angebaut, die die Beeren vor Regen schützen. Direkt in diese Schale gepflückt."),
        L("Raspberries are delicate: do not stack, keep cool and enjoy soon.",
          "Vadelma on herkkä: älä pinoa, pidä viileässä ja nauti pian.",
          "Hallon är ömtåliga: stapla inte, förvara svalt och njut snart.",
          "Himbeeren sind empfindlich: nicht stapeln, kühl lagern und bald genießen.")),
    "bilberry": (
        L("Wild bilberries from certified organic forests around Kuhmo, picked by local pickers and bought at the village buying station.",
          "Luonnonmustikkaa Kuhmon luomusertifioiduista metsistä; paikalliset poimijat poimivat ja kylän ostopiste osti marjat.",
          "Vilda blåbär från ekologiskt certifierade skogar kring Kuhmo, plockade av lokala plockare och köpta vid byns uppköpsställe.",
          "Wilde Heidelbeeren aus bio-zertifizierten Wäldern um Kuhmo, von örtlichen Sammlern gepflückt und an der Dorfankaufstelle gekauft.")),
    "cloudberry": (
        L("The gold of Lapland: cloudberries from the open bogs of Pelkosenniemi. Each berry is picked by hand, one by one.",
          "Lapin kultaa: lakkaa Pelkosenniemen avosoilta. Jokainen marja on poimittu käsin yksitellen.",
          "Lapplands guld: hjortron från Pelkosenniemis öppna myrar. Varje bär är handplockat, ett i taget.",
          "Das Gold Lapplands: Moltebeeren aus den offenen Mooren von Pelkosenniemi. Jede Beere einzeln von Hand gepflückt."),
        L("Try with warm leipäjuusto (Finnish squeaky cheese).",
          "Kokeile lämpimän leipäjuuston kanssa.",
          "Prova med varm leipäjuusto (finsk brödost).",
          "Probieren Sie sie mit warmem Leipäjuusto (finnischer Brotkäse).")),
    "blackcurrant": (
        L("Machine-harvested in Mynämäki and frozen individually (IQF) the next day, so you can pour exactly the amount you need.",
          "Konekorjattu Mynämäellä ja pakastettu marja kerrallaan (IQF) seuraavana päivänä, joten voit annostella juuri tarvitsemasi määrän.",
          "Maskinskördade i Mynämäki och frysta styckvis (IQF) följande dag, så att du kan hälla upp precis den mängd du behöver.",
          "In Mynämäki maschinell geerntet und am Folgetag einzeln tiefgefroren (IQF), damit Sie genau die benötigte Menge entnehmen können."),
        L("Rich in vitamin C. Great in smoothies and porridge straight from the freezer.",
          "Runsaasti C-vitamiinia. Sopii smoothieen ja puuroon suoraan pakkasesta.",
          "Rik på C-vitamin. Passar i smoothies och gröt direkt från frysen.",
          "Reich an Vitamin C. Ideal für Smoothies und Brei direkt aus dem Gefrierfach.")),
}
DEFAULT_TIP = L("Keep cool. Enjoy fresh.", "Säilytä viileässä. Nauti tuoreena.", "Förvara svalt. Njut färskt.", "Kühl lagern. Frisch genießen.")


def ensure_passports(items):
    for berry, it in items.items():
        story, *tip = STORIES[berry]
        Passport.objects.get_or_create(item=it["consumer"], defaults={
            "sections": list(SECTIONS), "story": story, "tips": tip[0] if tip else DEFAULT_TIP,
            "accent": it["consumer"].color})
