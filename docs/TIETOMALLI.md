# Bluupick – tietomalli

Tämä dokumentti kuvaa, mitä tietoa järjestelmä käsittelee, missä muodossa se kulkee toimijoiden välillä ja miten
erätieto syntyy, siirtyy ja tarkistetaan. Taulujen rakenne ja suhteet on piirretty UML-kaavioina tiedostossa
[UML.md](UML.md) (luku 3). Esimerkkiaineistot ovat kansiossa [examples/](examples/).

Sisältö:

1. [Periaatteet](#1-periaatteet)
2. [Perustiedot ja GS1-tunnisteet](#2-perustiedot-ja-gs1-tunnisteet)
3. [Tapahtumat (EPCIS 2.0)](#3-tapahtumat-epcis-20)
4. [Erätieto](#4-erätieto)
5. [Tarkistukset ja niiden tarvitsema tieto](#5-tarkistukset-ja-niiden-tarvitsema-tieto)
6. [Mikä tieto näkyy kenelle](#6-mikä-tieto-näkyy-kenelle)
7. [Siirtomuodot](#7-siirtomuodot)

---

## 1. Periaatteet

- **Tapahtuma on standardin mukainen EPCIS 2.0 -tapahtuma.** Järjestelmä tallentaa vastaanotetun tapahtuman
  sellaisenaan (`Event.doc`, JSON-LD) ja SHA-256-tiivisteen sen sisällöstä. Kaikki muu (prosessi, saldot, tarkistukset,
  marjapassi) lasketaan tapahtumista.
- **Ketju kootaan tunnisteista, ei ajasta.** Erä (GTIN + eränumero), lava (SSCC) ja toimija/sijainti (GLN) sitovat
  tapahtumat toisiinsa. Tapahtuma-aika on kirjaushetki, eikä siitä päätellä järjestystä, kestoja tai viiveitä.
- **Perustiedot (toimijat, sijainnit, tuotteet) ovat järjestelmän omia tauluja**, ja tapahtumat viittaavat niihin
  GLN- ja GTIN-tunnisteilla. Tapahtuma otetaan vastaan, vaikka tunniste puuttuisi rekisteristä; tarkistus näyttää sen.
- **Omat laajennukset** kulkevat nimiavaruudessa `bg:` (`https://bluugo.fi/epcis/voc/`). Kaikki muu on GS1 EPCIS 2.0:n
  ja CBV 2.0:n mukaista.

---

## 2. Perustiedot ja GS1-tunnisteet

| Tieto | Taulu | GS1-tunniste | Käyttö tapahtumissa |
|---|---|---|---|
| Toimija (yritys, toimipaikka) | `core.Party` | Osapuolen GLN, AI 417 (`https://id.gs1.org/417/{GLN}`) | `sourceList` / `destinationList` (`owning_party`): kuka lähettää, kenelle |
| Sijainti (tila, peltolohko, varasto, myymälä) | `core.Location` | Sijainnin GLN, AI 414, ja laajennus AI 254 (`https://id.gs1.org/414/{GLN}/254/{laajennus}`) | `bizLocation`, `readPoint`: missä tapahtuma tehtiin. Sijainnin GLN:stä päätellään tapahtuman toimija |
| Tuote | `core.TradeItem` | GTIN-14 (`https://id.gs1.org/01/{GTIN}`) | `epcClass` erän kanssa (LGTIN), ks. luku 4 |
| Lava, rullakko | – (vain tapahtumissa) | SSCC, AI 00 (`https://id.gs1.org/00/{SSCC}`) | `parentID`, `epcList`; mobiilikirjaus luo SSCC:n automaattisesti toimijan GS1-yritystunnisteella |

Tuotteella on **pakkaustaso**: `bulk` (irtotavara, kiloina, esim. sadonkorjuun irtomansikka), `consumer`
(kuluttajapakkaus, esim. 250 g rasia) tai `case` (myyntierä-/kuljetuspakkaus, joka sisältää `contains_qty` kuluttajapakkausta).
Kuluttajapakkauksen nettopaino (`net_g`) ja säilytysluokka (`temp_class`: tuore +8 °C, pakaste −15 °C) ovat tuotetiedoissa.

Kaikki tunnisteet tarkistetaan vastaanotossa: tarkistenumerot, pituudet ja muoto. Sekä GS1 Digital Link -URI- että
EPC URN -muoto hyväksytään, ja tallennettaessa ne normalisoidaan (`core/gs1.py`).

---

## 3. Tapahtumat (EPCIS 2.0)

| Tapahtumatyyppi | Käyttö marjaketjussa | Tyypillinen bizStep |
|---|---|---|
| `ObjectEvent` ADD | Sadonkorjuu: irtoerä syntyy (ILMD) | `commissioning` |
| `TransformationEvent` | Pakkaus: irtoerä (kg) → kuluttajaerä (kpl), erätiedot siirtyvät | `commissioning` |
| `AggregationEvent` ADD | Lavan tai rullakon kokoaminen: SSCC + erät määrineen | `packing` |
| `ObjectEvent` OBSERVE | Lähetys, vastaanotto, varastointi, hyllytys, myynti, hävikki, takaisinveto | `shipping`, `receiving`, `storing`, `stocking`, `retail_selling`, `destroying`, `holding` |
| `AssociationEvent`, `TransactionEvent` | Hyväksytään ja tallennetaan; marjaketjun malli ei käytä | – |

Jokaisesta tapahtumasta tallennetaan lisäksi **tunnisteindeksi** (`EventKey`): yksi rivi jokaista tunnistetta kohden.

| Kenttä | Sisältö |
|---|---|
| `key` | EPC tai epcClass URI-muodossa |
| `role` | `epc`, `parent`, `child`, `input`, `output`, `quantity`: missä kohdassa tapahtumaa tunniste on |
| `kind` | `sscc`, `sgtin`, `lgtin`, `gtin`, … |
| `lot_key` | erän avain `GTIN|erä` (ks. luku 4.2) |
| `qty`, `uom` | määrä ja yksikkö (`KGM` = kg, tyhjä = kpl) |

Indeksin avulla erän kaikki tapahtumat, lavat ja syöte-erät löytyvät ilman, että tapahtumia luetaan aikajärjestyksessä.

---

## 4. Erätieto

### 4.1 Erätason tunnisteet

Erä tunnistetaan aina **GTIN + eränumero** -parilla (GS1 AI 01 + AI 10). EPCIS:ssä se on määräluokka (LGTIN):

```
https://id.gs1.org/01/06430083841254/10/041202026      (GS1 Digital Link, ensisijainen)
urn:epc:class:lgtin:6430083.084125.041202026            (EPC URN, hyväksytään)
```

Eränumero on toimijan oma, vapaamuotoinen merkkijono (GS1:n sallimat merkit, enintään 20 merkkiä). Järjestelmä ei
anna eränumeroita, vaan ne tulevat toimijan kirjauksesta tai järjestelmästä.

Pilotissa erät olivat:

| Erä | Tuote (taso) | Kuka luo | Missä tapahtumassa |
|---|---|---|---|
| Sadonkorjuuerä, esim. `041202026` | Irtomansikka, lajike Verdi (GTIN, `bulk`, kg) | Viljelijä | `ObjectEvent` ADD, `commissioning` |
| Kuluttajaerä, sama eränumero | Mansikka 250 g rasia (GTIN, `consumer`, kpl) | Viljelijä (pakkaus suoraan rasiaan) | `TransformationEvent`, syöte = sadonkorjuuerä kg, tuotos = rasiat kpl |

Kuluttajaerä on se erä, jonka kuluttaja näkee pakkauksesta ja jonka 2D-koodi (GS1 Digital Link
`/01/{GTIN}/10/{erä}`) avaa marjapassin.

### 4.2 Erän avain

Järjestelmä käsittelee erää avaimella `lot_key = "{kuluttajatason GTIN-14}|{eränumero}"`. Myyntierä (`case`) ja sen
sisältämät kuluttajapakkaukset jakavat saman avaimen, koska pakkaaja merkitsee molemmat samalla eränumerolla
(GS1-tuotehierarkia). Näin laatikko- ja rasiatason kirjaukset kuuluvat samaan erään.

### 4.3 Erätiedot (ILMD)

Erän ominaisuudet kirjataan EPCIS:n **ILMD**-osaan (Instance/Lot Master Data). EPCIS:n mukaan ILMD kuuluu vain erän
luovaan tapahtumaan: `ObjectEvent` ADD tai `TransformationEvent`. Myöhemmät tapahtumat viittaavat erään pelkällä
tunnisteella.

| Kenttä | Lähde | Sisältö | Sadonkorjuu | Pakkaus |
|---|---|---|---|---|
| `cbvmda:harvestStartDate` | CBV 2.0 | korjuun alkupäivä | ✓ (pakollinen pilotin mallissa) | kopioidaan |
| `cbvmda:harvestEndDate` | CBV 2.0 | korjuun loppupäivä | ✓ | kopioidaan |
| `cbvmda:countryOfOrigin` | CBV 2.0 | alkuperämaa (ISO 3166, `FI`) | ✓ | kopioidaan |
| `cbvmda:farmList` | CBV 2.0 | tilat: `farmID` (GLN) + `farmIDType` `GLN` | ✓ | kopioidaan |
| `cbvmda:bestBeforeDate` | CBV 2.0 | parasta ennen | – | ✓ (pakkauspäivä + tuotteen säilyvyys) |
| `cbvmda:itemExpirationDate` | CBV 2.0 | viimeinen käyttöpäivä | – | valinnainen |
| `bg:fieldName` | laajennus | peltolohkon tai keruualueen nimi | ✓ | kopioidaan |
| `bg:fieldParcelID` | laajennus | peruslohkotunnus | ✓ (jos lohko valittu) | kopioidaan |
| `bg:variety` | laajennus | lajike | ✓ (tai tuotetiedoista) | kopioidaan |
| `bg:crateCount`, `bg:pickers` | laajennus | keräilylaatikot, poimijat | valinnainen | – |
| `bg:qualityClass`, `bg:brix` | laajennus | laatuluokka, sokeripitoisuus | valinnainen | – |
| `bg:originLots` | laajennus | syöte-erien eränumerot | – | ✓ |
| `bg:packingDate` | laajennus | pakkauspäivä | – | ✓ |

Mobiilinäyttöjen rakentaja tarjoaa nämä kentät valikossa (`chain/rules.py: ILMD_FIELDS`), ja lisäksi kentät, joita
kirjatuista sanomista löytyy. Integraatio voi lähettää myös muita `cbvmda:`- tai omia kenttiä; ne tallentuvat ja
näkyvät tapahtumassa.

Pilotin sadonkorjuun erätiedot (erä 041202026):

```json
"ilmd": {
  "cbvmda:harvestStartDate": "2026-12-04",
  "cbvmda:harvestEndDate": "2026-12-04",
  "cbvmda:countryOfOrigin": "FI",
  "cbvmda:farmList": [{"cbvmda:farmID": "6430083848130", "cbvmda:farmIDType": "GLN"}],
  "bg:fieldName": "Viljelijä A, Suonenjoki"
}
```

Pakkaus lisäsi samaan erään:

```json
"bg:originLots": ["041202026"], "bg:packingDate": "2026-12-04", "cbvmda:bestBeforeDate": "2026-12-09"
```

### 4.4 Erän elinkaari ja tiedon siirtyminen

```mermaid
flowchart LR
  H["Sadonkorjuu<br/>ObjectEvent ADD<br/>irtoerä GTIN(bulk)+erä, kg<br/>ILMD: korjuupäivä, tila, lohko"]
  P["Pakkaus<br/>TransformationEvent<br/>syöte: irtoerä kg<br/>tuotos: kuluttajaerä kpl<br/>ILMD kopioituu + originLots"]
  A["Lavaus<br/>AggregationEvent ADD<br/>SSCC + erät määrineen"]
  S["Lähetys / vastaanotto<br/>ObjectEvent OBSERVE<br/>SSCC, source/destination GLN"]
  R["Kauppa<br/>stocking, retail_selling,<br/>destroying: erä + kpl"]
  C["Kuluttaja<br/>/01/GTIN/10/erä"]
  H --> P --> A --> S --> R --> C
  S -->|"sama SSCC jatkaa<br/>(terminaali → kauppa)"| S
```

1. **Sadonkorjuu** luo irtoerän ja sen alkuperätiedot. Lukupiste (`readPoint`) on pellon tai keruualueen GLN
   laajennuksineen, toimija tilan GLN.
2. **Pakkaus** (`TransformationEvent`) sitoo kuluttajaerän sadonkorjuuerään: syötteenä irtoerän kilot, tuotoksena
   rasiat. Erätiedot kopioituvat automaattisesti, joten käsin syötettyjä virheitä ei synny. Mobiilikirjaus käyttää
   samaa eränumeroa ja laskee syötteen kilot tuotteen nettopainosta (esim. 40 × 250 g = 10 kg). Yksi kuluttajaerä voi
   koostua useasta sadonkorjuuerästä (`bg:originLots`), ja sama sadonkorjuuerä voi jakautua usealle kuluttajaerälle.
3. **Lavaus** (`AggregationEvent` ADD) kertoo, mitä eriä ja kuinka paljon lavalla on. Sekalava (usean erän tuotteita)
   tunnistetaan, eikä sen tapahtumia lueta erän omiksi esimerkiksi tarkastuksissa.
4. **Lähetys ja vastaanotto** viittaavat lavan SSCC:hen. Erä seuraa lavaa: lavan tapahtumat kuuluvat kaikille sen
   erille. Lava voi jatkaa sellaisenaan (terminaali lähettää saman SSCC:n kauppaan), tai toimija voi koota uuden lavan,
   jolloin uusi `AggregationEvent` sitoo erän uuteen SSCC:hen.
5. **Kauppa** kirjaa hyllytyksen, myynnin ja hävikin erätasolla kuluttajapakkauksina.
6. **Kuluttaja** näkee erän tiedot marjapassista. Erän koko sukupuu (kuluttajaerä → pakkaus → sadonkorjuuerät, myös
   usean muunnoksen läpi, esim. tuore → pakaste → jaloste) lasketaan tunnisteista (`epcis/trace.py`).

### 4.5 Saldo ja takaisinveto erätasolla

- **Saldo** lasketaan erittäin ja toimijoittain tapahtumista (`epcis/stock.py`): itse luodut erät (sadonkorjuu,
  pakkauksen tuotos) ja vastaanotettujen lavojen sisältö lisäävät; lähetykset, pakkauksen syötteet, myynnit ja hävikit
  vähentävät. Lavan kokoaminen ei muuta saldoa. Mobiilikirjaus estää lähettämästä tai pakkaamasta
  enempää kuin toimijalla on jäljellä. Tuntematonta erää (edellinen toimija ei ole vielä kirjannut) ei rajata, koska
  kirjausjärjestystä ei oleteta.
- **Takaisinveto** kohdistuu erään (`LotRecall.lot_key`) ja tallentuu itsekin EPCIS-tapahtumaksi
  (`ObjectEvent` OBSERVE, `bizStep` `holding`, `disposition` `recalled`, syy kentässä `bg:recallReason`). Sen jälkeen
  erää tai sen sisältävää lavaa ei voi kirjata missään vaiheessa, ja takaisinveto näkyy prosesseissa, marjapassissa ja
  AI-apurissa.

---

## 5. Tarkistukset ja niiden tarvitsema tieto

Tarkistukset ajetaan kuluttajaerälle sen prosessimallin mukaan (`chain/rules.py`). Malli kytkee säännöt vaiheisiin
parametreilla, ja jokaisella on vakavuus: `warn` = **Huomio**, `fail` = **Ei todennettu**.

| Tarkistus | Tarvittava tieto | Poikkeama |
|---|---|---|
| Alkuperätapahtuma (`origin`) | sadonkorjuu + pakkaus, ILMD-kentät, tuottajan GLN | sadonkorjuu tai vaadittu erätieto puuttuu |
| Toimijat tunnistettu GLN:llä (`parties_identified`) | tapahtumien sijainnin GLN | sijainti ei ole rekisterissä |
| Massatase (`mass_balance`) | sadonkorjuuerän kg, pakkausten syöte-kg (kaikki käytöt), tuotteen nettopaino | erästä pakattu enemmän kuin korjattu, tai saanto yli sallitun |
| Katkeamaton ketju (`handover`) | lähetysten ja vastaanottojen SSCC:t | – (avoin lähetys on tila, ei poikkeama) |
| Kylmäketju (`temperature`) | anturitiedot (`sensorElementList`), tuotteen säilytysluokka | lämpötila yli rajan |
| Tapahtumien eheys (`integrity`) | tallennettu sisältö ja SHA-256 | sisältö muuttunut tallennuksen jälkeen |
| Sertifiointi (`certification`) | tuotteen sertifikaattiväite, tuottajan sertifikaatit | väitteen sertifikaatti puuttuu tuottajalta |
| Pakollinen erätieto (`required_ilmd`) | vaiheen erän luovat tapahtumat ja ILMD | vaadittu kenttä puuttuu |
| Pakollinen edeltävä vaihe (`step_before`) | vaiheisiin kohdistetut tapahtumat | vaihe B on kirjattu, mutta vaihe A puuttuu |
| Reitti mallin mukainen (`route`) | lähetysten vastaanottaja, vastaanoton lähettäjä, mallin reitit | lähetetty muulle kuin seuraavan vaiheen toimijalle, tai lavan vastaanotti muu kuin se, jolle lähettäjä sen lähetti |
| Määrätase (`quantity_balance`) | vaiheen hyllytys, myynti ja hävikki | myyty + hävikki > hyllytetty |

---

## 6. Mikä tieto näkyy kenelle

| Käyttäjä | Näkee |
|---|---|
| Ketjun toimija (rooli) | omat tapahtumansa ja niiden erien ketjun muiden toimijoiden tapahtumat; muiden toimijoiden kaupalliset viitteet (`bizTransactionList`, esim. tilausnumerot, sekä `bg:price`, `bg:contract`, `bg:supplierNote`) peitetään |
| Pääkäyttäjä, rooli "näkee kaikki" | kaikki tapahtumat |
| Viranomainen (toimijan vaihe `authority`, API-avain) | kaikki tapahtumat rajapinnan kautta |
| Kuluttaja (marjapassi) | tuote, alkuperä (tila, lohko, korjuupäivä), kuluttajalle näkyviksi merkityt vaiheet ja tarkistukset (`public`), takaisinveto; ei kaupallisia viitteitä |
| Toinen Bluupick (yhteys) | toimijan omat tapahtumat ja sen erien ketju, perustiedot joihin ne viittaavat, mallit joissa toimija on mukana |

---

## 7. Siirtomuodot

| Muoto | Vastaanotto | Lähtevä |
|---|---|---|
| EPCIS 2.0 JSON-LD | ✓ (REST, liittäminen, tiedosto, mobiili) | ✓ (kysely, tilaukset, yhteydet) |
| EPCIS 2.0 XML | ✓ | ✓ (kysely `Accept: application/xml`, tilaukset) |
| EPCIS 1.2 XML | ✓ (muunnetaan 2.0:ksi) | – |
| GS1 Digital Link | tunnisteina hyväksytään | marjapassin osoite ja QR-koodi |

Rajapintojen kutsut ja testit on kuvattu tiedostossa [TESTAUS.md](TESTAUS.md), esimerkkiaineistot kansiossa
[examples/](examples/).
