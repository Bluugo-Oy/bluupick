# Bluupick – marjojen alkuperä GS1-standardeilla

> [!IMPORTANT]
> This project is not under active development or maintenance!

> [!NOTE]
> Bluupick on Food Data in Action -kilpailussa toteutettu avoimen lähdekoodin pilottitoteutus, joka havainnollistaa GS1-koodien, EPCIS 2.0 -tapahtumatiedon, CBV 2.0 -sanaston ja GS1 Digital Linkin hyödyntämistä marjojen alkuperän todentamisessa. Toteutus on tarkoitettu oppimiseen, kokeiluihin ja jatkokehitykseen, ja siinä hyödynnetään EPCIS 2.0:n ominaisuuksia pilotin käyttötapauksen edellyttämässä laajuudessa. Tuotantokäyttö ja laajempi järjestelmien välinen yhteentoimivuus voivat edellyttää erillistä EPCIS 2.0 -yhteensopivaa taustajärjestelmää.

Kehitetty Food Data in Action 2026 -kilpailuun (GS1 Finland / Food Data Finland, case: marjojen alkuperän
todentaminen). Yksi portaali, jota koko ketju käyttää:

**Viljelijä / tuottaja → pakkaamo → tukku / logistiikka → kauppa → kuluttaja**

Jokainen toimija kirjaa vaiheensa standardeina **GS1 EPCIS 2.0** -tapahtumina mistä tahansa
EPCIS-kyvykkäästä järjestelmästä (REST-rajapinta, JSON-LD tai XML) tai puhelimella. Portaali kokoaa
tapahtumista jäljityksen, todentaa alkuperän ja näyttää kuluttajalle kansantajuisen marjapassin
GS1 Digital Link -koodin kautta.

Järjestelmä alkaa tyhjänä: toimijat, sijainnit, tuotteet, roolit, käyttäjät, prosessimallit ja mobiilinäytöt luodaan
käyttöliittymässä tai tuodaan rajapinnasta. Koodissa ei ole demodataa eikä riippuvuuksia muihin instansseihin.

Dokumentaatio:

- [docs/UML.md](docs/UML.md) (myös PDF): järjestelmän rakenne UML-kaavioina
- [docs/TIETOMALLI.md](docs/TIETOMALLI.md): tietomalli, GS1-tunnisteet ja erätiedon käsittely
- [docs/TESTAUS.md](docs/TESTAUS.md): testit, rajapintatestit ja testiajon tulokset
- [docs/examples/](docs/examples/): synteettiset EPCIS 2.0 -esimerkkiaineistot (JSON-LD ja XML)

## Käynnistys

```bash
cp .env.example .env && chmod 600 .env    # aseta portti, julkinen osoite ja pääkäyttäjän salasana
docker compose up -d --build
```

Kaikki ympäristökohtainen on `.env`-tiedostossa; koodissa, `Dockerfile`ssa ja `compose.yml`:ssä ei ole koneen nimiä
eikä kiinteitä osoitteita.

| Muuttuja | Merkitys | Oletus |
|---|---|---|
| `BEPCIS_PORT` | portti, jota palvelu kuuntelee (sama kontissa ja isännässä) | 8000 |
| `BEPCIS_PUBLIC_URL` | julkinen osoite: linkit, QR-koodit, toisen järjestelmän yhteys | `http://localhost:<portti>` |
| `BEPCIS_ALLOWED_HOSTS`, `BEPCIS_CSRF_ORIGINS` | sallitut isäntänimet ja lomakkeiden lähteet | johdetaan julkisesta osoitteesta |
| `BEPCIS_ADMIN_PASSWORD` | ensimmäisen pääkäyttäjän `admin` salasana | tyhjä = ei luoda |
| `BEPCIS_HTTPS`, `BEPCIS_BEHIND_PROXY`, `BEPCIS_HSTS_SECONDS` | HTTPS-proxyn takana | 0 |
| `BEPCIS_ALLOW_PRIVATE_URLS` | sisäverkon osoitteet tilauksissa ja yhteyksissä (paikallinen kehitys) | 0 |
| `BEPCIS_SECRET_KEY` | salainen avain | luodaan tiedostoon `data/secret_key` |
| `ANTHROPIC_API_KEY`, `BEPCIS_AI_MODEL` | AI-apuri | tyhjä = apuri pois |
| `BEPCIS_TIME_ZONE` | aikavyöhyke | Europe/Helsinki |

Ensimmäinen käynnistys luo tietokannan (`data/bepcis.sqlite3`), pääkäyttäjäroolin ja tunnuksen `admin`
(`BEPCIS_ADMIN_PASSWORD`; vaihtoehtoisesti `docker compose exec bepcis python manage.py createsuperuser`).
Vaihda salasana kirjautumisen jälkeen. `data/`-kansio on ainoa tila: pidä se pysyvällä levyllä ja varmuuskopioi se.

**Pilvessä:** aseta `BEPCIS_PUBLIC_URL` palvelun https-osoitteeksi, `BEPCIS_HTTPS=1` ja `BEPCIS_BEHIND_PROXY=1`, ja liitä
`/app/data` pysyvään levyyn. Kontissa on yksi gunicorn-prosessi ja SQLite, joten palvelusta ajetaan yksi instanssi.

**Paikallisesti:** `BEPCIS_PUBLIC_URL=http://localhost:8170`, `BEPCIS_PORT=8170`, `BEPCIS_HTTPS=0` ja tarvittaessa
`BEPCIS_ALLOW_PRIVATE_URLS=1`, jos yhdistät toiseen paikalliseen järjestelmään.

AI-apuri tarvitsee Clauden API-avaimen: `.env`-tiedoston `ANTHROPIC_API_KEY` tai pääkäyttäjänä
AI-apurin asetuksista (tallennetaan salattuna).

### Päivitykset ja data (pakollinen ohje)

Päivitys (`docker compose up -d --build`) **ei saa poistaa käyttäjiä, rooleja eikä mitään muuta dataa, eikä muuttaa
käyttäjien salasanoja**. Migraatiot ovat sallittuja.

- Ei `flush`ia, rivien poistoa migraatiossa eikä `data/`-kansion poistoa tai uudelleenluontia.
- Käynnistyksen alustus (`bepcis_init`) vain luo puuttuvan pääkäyttäjäroolin ja ensimmäisen pääkäyttäjän; olemassa olevaa
  käyttäjää, salasanaa, roolia tai prosessia ei kirjoiteta yli.
- Datamigraatio saa muuntaa arvoja (esim. tilan nimen), ei poistaa rivejä.
- Ennen luovutusta: kopioi `data/bepcis.sqlite3` erilleen, aja `migrate`, `bepcis_init` ja `bepcis_cleanup` kopiolle ja
  vertaa käyttäjät (salasanatiivisteet), roolit, toimijat, tuotteet ja prosessit ennen ja jälkeen.
- Huom. `bepcis_cleanup` poistaa käynnistyksessä vain yli `BEPCIS_RETENTION_MONTHS` (24 kk) vanhat kuluttajaskannaukset ja
  AI-keskustelulokit (säilytysaika).

## Mitä portaalissa on

| Osa | Sisältö |
|---|---|
| Työpöytä | ketjun luvut vaiheittain, pakkaustason muutokset, viikkokaavio, huomiota vaativat erät |
| EPCIS-monitori | kaikkien toimijoiden tapahtumat, suodatus (toimija, vaihe, tyyppi, bizStep, tuote, erä, aika, kanava, kylmäketju), koodin liitto/skannaus, JSON-LD- ja XML-näkymä, eheystarkistus; pääkäyttäjä voi poistaa tapahtuman (vahvistuskysymys, prosessit lasketaan uudelleen ilman sitä; muihin instansseihin jo välitetty kopio ei poistu) |
| Prosessit | jokainen prosessin erä vaihepalkkina (pakkauksen tuotoserä tai käytössä olevan mallin tuotteen erä, jolla on mikä tahansa tapahtuma, esim. pelkät mobiilikirjaukset; muunnoksen syöte-erä näkyy tuotoserän sukupuussa); prosessikuva: pakkaustasojen muutos, alkuperän todentaminen (prosessimallin tarkistukset), sadonkorjuuerät, tapahtumat prosessin vaiheittain, reitti kartalla, kaupat, kuluttajaskannaukset |
| Prosessimallit | pääprosessi (osalliset toimijat, niiden tuotteet, vaiheet + tarkistukset), käytössä heti tallennuksen jälkeen ilman sopimista; prosessirakentaja (vaiheet raahattavissa) |
| Marjapassi | GS1 Digital Link -resolveri `/01/{GTIN}/10/{erä}`, QR-koodi, kuluttajasivu neljällä kielellä, osioiden valinta |
| Mobiili | roolikohtaiset kirjausnäytöt puhelimelle (kameraskannaus, ehdotuslistat: saapuvat / vastaanotetut / omat / kuljetuksessa olevat lavat, GPS). Lähetys: uusi lavatunniste + raaka-aine-erät (alasveto tai lavalappu, määrä kiloina irtotavaralle ja kappaleina pakkauksille, plussalla monta erää lavalle) + vastaanottaja (haarassa valitaan seuraavien vaiheiden toimijoista) → ensin lavan kokoaminen, sitten lähetys. Käyttäjät avaavat osoitteen `/m/app/` (koko näyttö, oman roolin näytöt; valikosta omaan ikkunaan); vain pääkäyttäjä näkee `/m/`-esittelynäkymän puhelinkehyksessä ja voi kirjata toisena käyttäjänä. Näytön voi sitoa prosessimallin vaiheeseen (`mobile/steps.py`): tapahtuman pohja tulee vaiheesta, näyttö näkyy vain vaiheen toimijana kirjaavalle, tuotteet tulevat prosessista ja vastaanottaja on seuraavan vaiheen toimija; rakentaja näyttää vaiheen tarkistusten vaatimat erätiedot ja lisää vaiheen kentät (myös Erätietokenttä/ILMD). Prosessimallin vaiheesta: *Uusi mobiilinäyttö tälle vaiheelle* |
| Näyttörakentaja | raahaa kenttiä puhelimeen, jokainen kenttä kirjoittaa määriteltyyn EPCIS-kohtaan, esikatselu tuotettavasta tapahtumasta |
| AI-apuri | Claude + työkalut (ketjun yleiskuva, erät, jäljitys, tapahtumahaku, GS1-koodit) käyttäjän omin oikeuksin |
| Yhteydet | EPCIS 2.0 REST, API-avaimet toimijoittain, tilaukset (webhook-push, HMAC) |
| Ylläpito | roolit ja valikot: roolit luodaan vapaasti (nimi neljällä kielellä, ikoni, väri, ketjun vaihe, valikot; rooli on Djangon ryhmä ja jokainen valikko oma oikeus), tila aktiivinen / ei aktiivinen – roolia, jonka alla on käyttäjiä, mobiilinäyttöjä tai kirjattuja tapahtumia, ei voi poistaa, vain merkitä ei aktiiviseksi; ei aktiivista roolia ei voi valita käyttäjälle eivätkä sen valikot ja mobiilinäytöt ole voimassa; pääkäyttäjärooli on aina aktiivinen. Käyttäjät, toimijat GLN:llä ja tuotteet GTIN-hierarkiana: luonti, muokkaus, tila aktiivinen / ei aktiivinen ja poisto, jos jäljitysdataa ei ole |

## GS1-standardit ratkaisussa

* **GLN** – toimija osapuolena (AI 417) ja jokainen paikka sijaintina (AI 414 + laajennus 254):
  pellot ja keruualueet, pakkauslinja, kylmävarastot, perävaunut, kaupat. Saapuva tapahtuma liitetään
  toimijaan sijainnin GLN:n kautta; tuntematon GLN näkyy varoituksena.
* **GTIN + erä** – irtomarja (kg), kuluttajapakkaus ja laatikko (ltk-GTIN, sama erä). Pakkauksen
  2D-koodin Digital Link ja EPCIS-tapahtumien `epcClass` ovat sama avain.
* **SSCC** – tilan lavat, pakkaamon lavat ja tukun kauppakohtaiset sekarullakot.
* **EPCIS 2.0 / CBV 2.0** – ObjectEvent (sadonkorjuu, varastointi, lähetys, kuljetus, vastaanotto,
  hyllytys, myynti, hävikki), AggregationEvent (lavaus ja purku), TransformationEvent (irtomarja →
  kuluttajapakkaukset), ILMD (sadonkorjuupäivä, tilat, lohko, lajike, parasta ennen), sensorElementList
  (lämpötilat), bizTransactionList (ostotilaus, lähetysluettelo), source/destination.
* **GS1 Digital Link** – resolveri avaa marjapassin; tunnisteet tallennetaan Digital Link -muodossa,
  EPC URN -muodot muunnetaan molempiin suuntiin.

## Alkuperän todentaminen

Jokaiselle kuluttajaerälle ajetaan sen prosessimallin tarkistukset. Marjamalleissa ne ovat:

1. sadonkorjuutapahtuma ILMD-tietoineen ja rekisteröidyn tuottajan GLN
2. kaikkien sijaintien GLN löytyy rekisteristä
3. massatase: pakattu paino ≤ korjattu paino, myös sadonkorjuuerän kaikkien käyttöjen yli
4. katkeamaton ketju: jokainen lähetetty SSCC on vastaanotettu (avoin lähetys on tila, ei poikkeama)
5. kylmäketju: anturiraportit rajoissa (tuore +8 °C, pakaste −15 °C)
6. tapahtumien SHA-256-sisältötiiviste vastaa tallennettua
7. tuottajan sertifikaatti, jos tuotteella on luomuväite
8. pakkauksen erätiedoissa parasta ennen -päiväys (ei näy kuluttajalle)

Ajasta ei päätellä mitään: tapahtuma-aika on kirjaushetki, ja toimija voi kirjata myöhemmin kuin
ketjussa sen jälkeen tuleva. Ketju kootaan tunnisteista (SSCC, GTIN + erä) ja järjestys tulee mallista.

Jos tarkistus ei mene läpi, kuluttaja ei näe "Alkuperä todennettu" -merkkiä.

## Prosessimallit

- **Pääprosessi** (`chain`): osalliset toimijat, niiden tuotteet, vaiheet ja tarkistukset. Osalliset lisätään riveinä
  (toimija → sen tuote tai "vain toimija" → *Lisää rivi*); rivi, jonka tuotteella tai toimijalla on prosessissa
  EPCIS-sanomia (`engine.event_usage`), on lukittu ja tallennus hylkää sen poiston, kunnes sanomat on poistettu. Tila on käytössä / ei
  käytössä; ei luonnoksia, versioita, tiivisteitä eikä hyväksyntöjä. Tallennettu malli on voimassa heti: kun
  prosessin toimijalta tulee EPCIS-sanoma prosessin tuotteesta, prosessi päivittyy automaattisesti. Tapahtuma
  kuuluu ensimmäiseen vaiheeseen, jonka toimija, bizStep ja tapahtumatyyppi täsmäävät; lavan kokoaminen
  (AggregationEvent ADD) kuuluu siihen vaiheeseen, jonka tapahtumassa sama toimija lähettää lavan (sama SSCC).
  Prosessisivun "Erän matka ketjussa" näyttää mallin vaiheet verkkona (`static/js/flow_graph.js`: haarat
  rinnakkain, yhtymät, kuljettu reitti yhtenäisenä ja käyttämätön katkoviivana; tunnistetut tuotteet + erät määrineen
  ja SSCC:t, `trace.packaging`), ei kiinteää marjaketjua. **Haarautuva prosessi:** vaiheelle valitaan *Seuraavat
  vaiheet* (`Step.next`, tyhjä = järjestyksessä seuraava); monta = haara, esim. viljelijältä pakkaamoon, tukkuun,
  keskusvarastoon, terminaaliin tai suoraan kauppaan, ja haarat yhtyvät taas (`engine.edges/route`). Erän kuljettu
  reitti päätellään tunnisteista (lähetyksen vastaanottaja-GLN, SSCC), ei ajasta: reitin ulkopuolinen vaihe on
  "ohitettu" eikä odota kirjausta, ja pakollinen tarkoittaa pakollista kuljetulla reitillä. Erä voi jakautua (osa
  terminaaliin, osa suoraan kauppaan), jolloin molemmat suunnat ovat kuljettuja. Tarkistus *Reitti mallin mukainen*
  varoittaa, jos lähetys menee muualle kuin seuraavan vaiheen toimijalle tai lavan vastaanottaa muu kuin se, jolle se
  lähetettiin (sama lava voi jatkaa sellaisenaan, esim. terminaalista kauppaan). Vaiheen *Viivojen värit* antaa viivalle
  seuraavaan vaiheeseen oman värin (`Step.next_colors`, esim. valinnaisen reitin korostus punaisella); väri näkyy
  rakentajan reittikaaviossa, Prosessi kuvana -ikkunassa ja prosessisivulla. Toimijat voivat olla samaa yritystä
  (sama Y-tunnus ja GS1-yritysetuliite): vaiheen toimijan erottaa aina GLN. Vaiheella on yksi toimija
  ja yksi bizStep, jotka valitaan rakentajassa alasvetovalikosta; vaiheen toimija lisätään aina osallisiin.
  Vanhoissa malleissa vaihe voi olla rajattu toimijan ketjuvaiheella (`stages`), kunnes sille valitaan toimija.
  Prosessimallit-sivun Pääprosessit-laatikon suurennuslasi (info-napin vieressä) avaa mallit kuvana: jokaisen mallin kaikki
  vaiheet ja reitit samassa kaaviossa kuin erän matka prosessisivulla (haarat rinnakkain, yhtymät), myös ennen yhtäkään
  sanomaa (`static/js/process_picture.js`).
  Rakentajan laatikot ovat avattavia (tila muistetaan selaimessa), ja jokaisessa on ohje oikeassa yläkulmassa;
  tarkistusten kentillä on ohjeteksti ja esimerkkiarvo. Vaiheen ikoni valitaan ikonivalitsimesta (kaikki
  `static/css/icons.css`:n ikonit, haku nimellä). *Kirjaa tapahtumia* -sivulla valitaan prosessimalli ja vaihe, ja
  sivu näyttää vaiheen EPCIS 2.0 -esimerkin (JSON-LD ja XML) järjestelmän oikeilla tunnisteilla (`epcis/examples.py`). Puuttuva
  pakollinen vaihe on tila "odottaa kirjauksia". Prosessit-näkymä näyttää vain erät, joiden tuote kuuluu
  käytössä olevaan prosessiin.
- **Kohdetta ei löytynyt:** jos tuote tai toimija poistetaan prosessista (tai ei kuulu mihinkään), sanoma
  tallennetaan silti, mutta EPCIS-monitori näyttää sille huomion (`chain.engine.target_problem`).
- **Rajapinnat:** Bluupick-yhteys välittää omat mallit osallisille automaattisesti. Vastaanottaja luo puuttuvan
  ja päivittää aiemmin vastaanotetun mallin, mutta omaa samannimistä mallia ei kirjoiteta yli.
- **Näkyvyys ja kirjaus:** käyttäjä, jonka toimija on mukana yhdessäkin vaiheessa (tai osallisena), näkee koko
  prosessin; Kirjaa tapahtumia tarjoaa vain vaiheet, joiden toimija on käyttäjän oma. Pääkäyttäjä näkee ja kirjaa kaiken.
  Sisäiset prosessit on poistettu (migraatio chain 0004 poistaa taulun).
- **Marjapassi** vain kuluttajapakkauksille (laatikko ohjautuu rasiaan); matka = prosessin vaiheet, joissa on
  "Näytetään kuluttajalle" (vaiheen nimi, kuluttajateksti lisäselityksenä, kirjaamaton vaihe odottavana).
  Marjapassit-sivu on rivilista (yksi rivi per kuluttajaerä, haku, suodattimet, sivutus) + passin asetukset tuotteittain.
- **Sääntökirjasto** (`chain/rules.py`) on tuotteesta riippumaton: alkuperä, GLN-tunnistus, massatase,
  luovutus (SSCC), lämpötila, eheys, sertifikaatti, pakollinen erätieto, pakollinen edeltävä vaihe, määrätase.
- **Sama raaka-aine-erä** voi kuulua useaan prosessiin: sukupuu kootaan tunnisteista usean muunnoksen läpi,
  ja prosessisivu näyttää muut erät, joihin samoja raaka-aine-eriä on käytetty.
- Esimerkit: *Tuoreet marjat* (mansikka, vadelma, metsämustikka, lakka) ja *Pakastemarjat* (mustaherukka).

## Toimijat, sijainnit ja tuotteet

- **Roolin prosessivaiheet:** roolille valitaan prosessimallien vaiheista ne, jotka sen käyttäjät kirjaavat (`Role.steps`,
  "malli/vaihe"); roolilla voi olla monta vaihetta, myös eri toimijoiden (esim. tukku ja terminaali). Mobiili näyttää roolin
  vaiheisiin sidotut näytöt (kenen tahansa roolin tekemät) ja roolin sitomattomat näytöt; roolin ketjuvaihe (monitorin suodatin)
  johdetaan vaiheen toimijasta. Tapahtuma kirjataan vaiheen toimijan nimissä, kun käyttäjä kuuluu siihen toimijaan
  (`mobile.steps.party_for`), joten käyttäjän ei tarvitse vaihtaa kirjaavaa toimijaa käsin.
- **Sadonkorjuun erä** annetaan mobiilissa itse ja on pakollinen (GS1 AI 10, enintään 20 merkkiä); lajike tulee tuotteen tiedoista.
- **Sadonkorjuu suoraan kuluttajapakkauksiin:** kenttä *Pakataan tuotteeksi* (`pack_into`). Yksi kirjaus tekee kaksi
  EPCIS-tapahtumaa: sadonkorjuun (ObjectEvent ADD commissioning, lajiketuotteen irtoerä kg, sadonkorjuun ILMD) ja
  pakkausmuunnoksen (TransformationEvent, syöte = irtoerä, tuotos = kuluttajapakkaus samalla eränumerolla kpl, alkuperätiedot
  ja parasta ennen). Muunnoksen bizStep on commissioning, joten molemmat kuuluvat prosessin sadonkorjuuvaiheeseen. Rasiamäärä
  lasketaan kiloista, jos pakkauksen nettopaino on annettu, ja määrä ei saa ylittää korjattua. Marjapassi syntyy pakkauserälle;
  irtoerä on syötteenä käytetty, joten sitä ei enää tarjota lähetykseen.
- **Kartat** lähettävät karttatiilipalvelulle Refererin (OSM:n käyttöehto, muuten tiilet näkyvät "Access blocked" -kuvina);
  muu järjestelmä pitää tiukan `same-origin`-asetuksen.
- **Erän saldo** (`epcis/stock.py`): toimijan hallussa oleva määrä tunnisteista: + sadonkorjuu, muunnoksen tuotos ja
  vastaanotettujen lavojen sisältö, − lähetetty, pakkaukseen käytetty, myyty ja hävitetty. Mobiili tarjoaa vain erät, joita on
  jäljellä, eikä anna kirjata tunnetusta erästä enempää kuin on jäljellä. Pakkauksen syöte tulee tuotteen nettopainosta
  (250 g rasia = 0,25 kg irtomansikkaa), ja tuotospakkaukset eivät saa vaatia enempää kuin syötteenä annettiin. Tuntematonta
  erää (lavalapusta syötetty, edellinen toimija ei ole vielä kirjannut) ei rajata, jotta ketju voi muodostua myöhemmin.
- **Takaisinveto on EPCIS-sanoma**: `ObjectEvent` `OBSERVE`, bizStep `holding`, disposition `recalled`, erä `quantityList`issa
  ja syy kentässä `bg:recallReason`; sijainti on tuotteen omistajan GLN. Sanoman tallennus luo takaisinvedon, joten sama sanoma
  toimii myös capture-rajapinnasta ja toisesta instanssista. Prosessisivulla se on oma *Takaisinveto*-vaiheensa. Pääkäyttäjä voi
  purkaa takaisinvedon poistamalla sanoman monitorista. AI-apuri näkee takaisinvedot (chain_overview, list_lots, trace_lot,
  search_events disposition=recalled).
- **Takaisinveto ja erän prosessin poisto** (prosessisivu, vain pääkäyttäjä): *Takaisinveto* kysyy syyn; syy näkyy
  liimattuna varoituksena marjapassin päällä ja prosessisivulla, eikä erää tai sitä sisältävää lavaa voi enää kirjata
  missään vaiheessa (myös EPCIS-rajapinta hylkää, `LotRecall`). *Poista erän prosessi* kysyy vahvistuksen ja poistaa erän
  prosessin kaikki EPCIS-sanomat, takaisinvedon ja passin skannaukset; jos samoja raaka-aine-eriä on muissa erissä, vahvistus
  luettelee ne.
- **Mobiili on roolikohtainen:** yläreunasta valitaan rooli (käyttäjän roolit) ja sijainti (käyttäjän toimijoiden sijainnit),
  ja näkyvissä ovat valitun roolin näytöt. Pääkäyttäjä voi valita minkä tahansa aktiivisen roolin ja sijainnin ja kirjata
  minkä tahansa toimijan nimissä (`mobile.steps.mobile_parties`).
- **GLN:n vaihto seuraa toimijaa:** toimijan GLN on muutettavissa, kunnes toimijalla on tapahtumia. Vaihto päivittää
  toimijan sijainnit, joilla oli toimijan GLN, sekä prosessimallien vaiheet ja osalliset (`core.masterdata.rename_gln`),
  joten prosessikuvat näyttävät aina toimijan nykyisen tunnisteen. Sijainnin oma GLN ei muutu.

- Toimijalla ja tuotteella on kaksi tilaa: **aktiivinen** ja **ei aktiivinen**. Ei aktiivista ei tarjota uusiin
  kirjauksiin (mobiilin listat, prosessirakentaja), eikä ei aktiivisen toimijan käyttäjä voi kirjata mobiilissa.
  Rajapinnasta tuleva sanoma otetaan silti vastaan varoituksen kanssa, jotta jäljitettävyys ei katkea.
- Poisto onnistuu vain, jos jäljitysdataa ei ole: toimijalla ei tapahtumia (oma, lähettäjä tai vastaanottaja)
  eikä tuotteita; tuotteella ei tapahtumia, kuluttajaskannauksia eikä ylempää pakkaustasoa (prosessiin kuuluminen ei estä poistoa).
  Muuten toimija tai tuote voidaan vain merkitä ei aktiiviseksi.
- GLN ja GTIN lukitaan, kun dataa on, koska tunniste kytkee sanomat toimijaan tai tuotteeseen.
- Pääkäyttäjä hallitsee kaikkia; toimija voi luoda ja muokata omia tuotteitaan (tuotevalikon oikeudella).
- **Sijainnit** luodaan ja muokataan *Toimijat ja sijainnit → Sijainnit* -välilehdellä tai toimijan sivulta. Sijainti
  kuuluu aina yhdelle toimijalle, ja toimijalla voi olla monta sijaintia (esim. viljelijän peltolohkot). Sijainnin
  tunniste on oma GLN (AI 414) tai toimijan GLN + laajennus (AI 254); tyhjä GLN = toimijan GLN. Sama tila-, poisto-
  ja lukitussääntö kuin toimijalla: tapahtumia tai käyttäjiä → vain ei aktiivinen, GLN + laajennus lukittu.
- Sijainnille voi antaa **geoalueen** (esim. peltolohko): *Piirrä kartalle* -painikkeella kulmat napsautetaan kartalle
  (Leaflet), tai alue kirjoitetaan kenttään GeoJSONina (Polygon / MultiPolygon / Feature) tai riveinä "leveys, pituus".
  Alue tallennetaan GeoJSON-geometriana (`Location.area`, `core/geo.py` tarkistaa), ja jos leveys- ja pituusaste ovat
  tyhjiä, karttapisteeksi tulee alueen keskipiste. Alue kulkee Bluupick-rajapinnan perustiedoissa ja viennissä.
- *Sijainnit kartalla* -välilehti näyttää kaikki sijainnit, joille on annettu piste tai alue (alue monikulmiona, piste
  ympyränä toimijan ketjuvaiheen värillä, ei aktiivinen katkoviivalla); samat suodattimet kuin sijaintitaulukossa,
  ponnahdusikkunassa toimija, GLN + laajennus sekä linkit tapahtumiin ja muokkaukseen (`static/js/locations_map.js`).

**Käyttäjät ja oikeudet** (Ylläpito > Käyttäjät > Muokkaa): käyttäjällä voi olla monta toimijaa ja sijaintia
(`Profile.parties`, `Profile.locations`; toimija ilman valittuja sijainteja tuo kaikki sijaintinsa, `core.access.parties_of` /
`locations_of`). Käyttäjä näkee vain omien toimijoidensa tuotteet, toimijat ja sijainnit; prosessista, jonka osallisiin jokin
hänen toimijoistaan kuuluu, hän näkee koko prosessin (kaikki erät ja tapahtumat, muiden kaupalliset viitteet peitettynä),
mutta kirjaa vain omien toimijoidensa sijainneista (`capture(..., user=)` hylkää muut). Tuotteen voi luoda vain omille
toimijoille; "Sisältää"-valinnassa ovat omat tuotteet sekä niiden prosessien tuotteet, joissa oma toimija on osallisena.
Mobiilissa käyttäjä valitsee, minkä toimijan ja sijainnin nimissä kirjaa. Pääkäyttäjä näkee ja muuttaa kaikkea;
kaiken näkevä rooli (esim. valvoja) näkee kaikki tuotteet, mutta muokata saa vain omistaja tai pääkäyttäjä.

**Liikesalaisuudet:** toimija näkee omat tapahtumansa ja käsittelemiensä lavojen ja erien tapahtumat;
muiden ostotilaukset ja lähetysluettelot peitetään. Kuluttajalle ei näytetä kaupallisia tietoja.

## Rajapinta

```bash
curl -X POST https://epcis.example.com/epcis/2.0/capture \
  -H "Authorization: Bearer bep_…" -H "Content-Type: application/ld+json" --data-binary @tapahtumat.jsonld
curl "https://epcis.example.com/epcis/2.0/events?EQ_bizStep=shipping&perPage=50" -H "Authorization: Bearer bep_…"
curl "https://epcis.example.com/epcis/2.0/events?MATCH_anyEPC=https://id.gs1.org/01/06430100001012/10/260711MA" \
  -H "Authorization: Bearer bep_…" -H "Accept: application/xml"
```

Tokenit (API-avaimet) luodaan sivulla Ylläpito > Bluupick-rajapinnat. Vastaanotto hyväksyy EPCIS 2.0 JSON-LD:n,
EPCIS 2.0 XML:n ja EPCIS 1.2 XML:n. XML- ja JSON-LD-muodot ovat häviöttömiä: sama tapahtuma tuottaa
saman sisältötiivisteen kummastakin.

## Bluupick-rajapinnat (järjestelmästä toiseen)

Jokaisella toimijalla voi olla oma Bluupick-järjestelmänsä. Yhdistäminen:

1. Järjestelmä B luo sivulla *Bluupick-rajapinnat* tokenin A:n toimijalle ja antaa A:lle osoitteensa + tokenin.
2. A valitsee samalla sivulla toimijan (B), antaa osoitteen ja tokenin ja painaa *Yhdistä*.
   Kättely (`POST /epcis/2.0/bluugo/hello`) luo B:hen vastayhteyden automaattisesti A:n tokenilla.

Sen jälkeen liikenne on automaattista (`POST /epcis/2.0/bluugo/inbox`, muoto `bluugo-peer/1`):
jokaisen kirjauksen, prosessimallin tallennuksen ja *Synkronoi nyt* -painikkeen jälkeen
toiselle lähetetään toimijan omat tapahtumat ja sen käsittelemien erien koko ketju ylä- ja alavirtaan,
niiden perustiedot (vain puuttuvat luodaan) ja pääprosessimallit, joissa toimija on osallisena. Muiden
kaupalliset viitteet peitetään. Saatua tapahtumaa ei lähetetä takaisin,
mutta se välitetään muille yhteyksille, joiden ketjuun se kuuluu. Vastaanottaja rakentaa prosessikuvat
omien prosessimalliensa mukaan. Osoite, jolla toinen järjestelmä tavoittaa tämän: `BEPCIS_PUBLIC_URL` (.env).

## Tekniikka

Django 5.2, SQLite, htmx, Chart.js, Tabler Icons, qrcode, Anthropic SDK. Fontteina käytetään laitteen
järjestelmäfontteja, joten fonttitiedostoja ei jaeta.
Käännökset: englanti lähdekielenä, suomi, ruotsi ja saksa (`python3 tools/i18n.py --check`, katalogit
`tools/translations.py`). Testit: `python manage.py test` (kontissa `docker compose exec bepcis python manage.py test`); testit luovat oman
keksityn aineistonsa paketista `testdata/`, jota sovellus ei tuo eikä käytä ajossa. Ohjeet ja tulokset: `docs/TESTAUS.md`.

## Tietoturva

* Pääkäyttäjä luodaan ensimmäisellä käynnistyksellä `BEPCIS_ADMIN_PASSWORD`-muuttujasta (tai `manage.py createsuperuser`);
  oletustunnuksia tai -salasanoja ei ole. Sisäverkon osoitteet tilauksissa ja yhteyksissä ovat oletuksena estetty
  (`BEPCIS_ALLOW_PRIVATE_URLS=0`).
* Evästeiden nimissä on portti (`bepcis<portti>_session`, `bepcis<portti>_csrf`; vaihdettavissa `BEPCIS_COOKIE_PREFIX`), koska
  selain ei erottele evästeitä portin mukaan: samalla koneella toimivat instanssit eivät kirjaa toisiaan ulos.
* Salainen avain `BEPCIS_SECRET_KEY` (.env, chmod 600); jos tyhjä, avain luodaan kerran tiedostoon `data/secret_key`
  (tai `BEPCIS_SECRET_FILE`). Huomaa: data-kansion varmuuskopio sisältää silloin myös avaimen.
  AI-apurin API-avain, yhteyksien tokenit ja tilausten HMAC-salaisuudet tallennetaan kantaan salattuina
  (Fernet, avain johdettu SECRET_KEY:stä): jos SECRET_KEY vaihtuu, ne syötetään uudelleen.
* Tuotannossa HTTPS-proxyn takana: `BEPCIS_HTTPS=1` (evästeet vain HTTPS:llä), `BEPCIS_HSTS_SECONDS`,
  `BEPCIS_BEHIND_PROXY=1` (X-Forwarded-Proto), `BEPCIS_ALLOWED_HOSTS` omiin nimiin. Tarkistus:
  `python manage.py check --deploy` (jäljelle jäävä X-Frame-Options SAMEORIGIN on tarkoituksellinen: marjapassin esikatselu).
* Rajapinta: API-avaimet tallennetaan SHA-256-tiivisteinä, avain toimii vain oman toimijansa nimissä. Selainistunnolla
  rajapinta vaatii samat oikeudet kuin käyttöliittymä (luku: EPCIS-monitori, kirjoitus: tapahtumien kirjaus + CSRF-token).
  XML-sanomissa DOCTYPE/ENTITY hylätään; kaikkien kenttien nimien on oltava XML-nimiä (laajennukset, ILMD, sensorit),
  koska ne kirjoitetaan XML-vientiin elementteinä.
* Palvelimen ulospäin tekemät kutsut (tilaukset, Bluupick-yhteydet): vain http(s), nimi ratkaistaan ja sisäverkon,
  loopbackin, link-localin ja pilven metadata-osoitteet hylätään (myös IPv6); uudelleenohjauksia ei seurata.
* Bluupick-yhteys on luottamussuhde: yhteyden token (nimi "Bluupick", vain yhteyden luonti tuottaa sen) sallii
  toisen järjestelmän lisätä perustietoja (puuttuvat toimijat, sijainnit, tuotteet), prosessimalleja ja tapahtumia.
  Olemassa olevia rivejä ei ylikirjoiteta, mutta yhdistä vain järjestelmiin, joihin luotat. Yhteyden luo vain kaiken näkevä käyttäjä.
* Näyttörakentaja muuttaa sitä, mitä muut kirjaavat puhelimella: sen käyttö on vain pääkäyttäjillä (superuser).
* Kirjautuminen lukitaan 15 minuutiksi 10 virheen jälkeen (tunnus + IP, `BEPCIS_LOGIN_MAX_FAILURES`; laskuri on
  prosessikohtainen, kontissa on yksi gunicorn-prosessi). Uusien salasanojen on täytettävä Djangon salasanasäännöt.
  Monivaiheista tunnistusta ei ole.
* Kuluttajaskannaus lasketaan samasta selaimesta kerran `BEPCIS_SCAN_RATE_SECONDS`-aikana (oletus 10 min); skannaukset
  ja AI-lokit poistetaan `BEPCIS_RETENTION_MONTHS` (24 kk) jälkeen (`manage.py bepcis_cleanup`, ajetaan käynnistyksessä).
* Kontti ajaa sovelluksen käyttäjänä `bepcis` (ei root), portti julkaistaan `compose.yml`:ssä kaikkiin liitäntöihin:
  proxyn takana vaihda `127.0.0.1:${BEPCIS_PORT}:${BEPCIS_PORT}`. Peruskuvaa `python:3.12-slim` ei ole lukittu digest-tunnisteeseen,
  jotta peruskuvan tietoturvapäivitykset tulevat buildissa mukaan.
* **Jakelupaketti**: `python3 tools/package.py` tekee zipin ilman `.env`- ja `data/`-kansiota. Älä paketoi kansiota
  käsin: .env sisältää SECRET_KEY:n ja kanta salatut avaimet.

### AI-apuri ja tietosuoja

AI-apuri lähettää Clauden rajapintaan käyttäjän kysymyksen, keskustelun 8 viimeisintä viestiä, nykyisen sivun nimen ja
työkalujen palauttamat tiedot (ketjun yleiskuva, erät, jäljitys, tapahtumahaku; enintään 60 000 merkkiä per työkalu)
käyttäjän omin oikeuksin – ei salasanoja, API-avaimia eikä muiden toimijoiden peitettyjä kauppaviitteitä. Kysymykset ja
vastaukset tallennetaan `ChatLog`-tauluun (pääkäyttäjä näkee 20 viimeisintä, käyttäjä omansa) ja poistetaan
säilytysajan jälkeen. Palvelun käyttöön sovelletaan Anthropicin käyttöehtoja; käyttöönottaja vastaa siitä, ettei
apurille syötetä henkilötietoja tai liikesalaisuuksia, joita ei saa siirtää palveluntarjoajalle. Apurin voi jättää pois
käytöstä antamatta avainta.

## Tekijä ja lisenssi

Kehittänyt Bluugo Oy Food Data in Action 2026 -kilpailussa. Lisenssi: MIT (`LICENSE`, kilpailun ehtojen
liite 2, kohta 3). Jokaisen lähdetiedoston alussa on tekijänoikeusilmoitus ja tunniste
`SPDX-License-Identifier: MIT`.

Ratkaisussa ei ole taustaoikeuksia (kilpailun ehtojen liite 2, kohdat 3.2 ja 3.5): kaikki tämän
koodivaraston aines on syntynyt kilpailun aikana ja on MIT-lisenssin alaista, lukuun ottamatta alla
lueteltuja kolmannen osapuolen komponentteja ja tavaramerkkejä.

Kolmannen osapuolen komponentit ja niiden lisenssit
(kohta 3.5); kaikki ovat MIT-lisenssin kanssa yhteensopivia sallivia lisenssejä:

| Komponentti | Lisenssi | Missä |
|---|---|---|
| Django 5.2 | BSD-3-Clause | requirements.txt |
| whitenoise | MIT | requirements.txt |
| gunicorn | MIT | requirements.txt |
| anthropic (Anthropic Python SDK) | MIT | requirements.txt |
| qrcode | BSD-3-Clause | requirements.txt |
| cryptography | Apache-2.0 tai BSD-3-Clause (valittavissa; käytetään BSD-3-Clause) | requirements.txt |
| htmx 2.0.7 | 0BSD | static/vendor/htmx.min.js (static/vendor/LICENSE-htmx) |
| Chart.js 4.4.4 | MIT | static/vendor/chart.umd.js (static/vendor/LICENSE-chartjs) |
| Tabler Icons 3.19.0 | MIT | static/vendor/tabler-icons/ (LICENSE mukana) |
| Leaflet 1.9.4 | BSD-2-Clause | static/vendor/leaflet/ (LICENSE mukana) |

**Karttatiilet.** Sijainnin alueen piirtokartta hakee taustakartan selaimeen osoitteesta `BEPCIS_MAP_TILES`
(oletus OpenStreetMapin tiilet `https://tile.openstreetmap.org/{z}/{x}/{y}.png`). Karttatiedot © OpenStreetMap-tekijät,
lisenssi ODbL; lähde näkyy kartan kulmassa (`BEPCIS_MAP_ATTRIBUTION`). OSM:n tiilipalvelun käyttöehdot (tile usage policy)
sallivat kevyen käytön; laajassa tuotantokäytössä vaihda `BEPCIS_MAP_TILES` omaan tai kaupalliseen tiilipalveluun
(esim. Maanmittauslaitoksen avoin rajapinta API-avaimella). Tyhjä `BEPCIS_MAP_TILES` poistaa kartan: alue annetaan
silloin vain tekstinä. Karttatiiliä ei tallenneta eikä jaeta ohjelmiston mukana.

Python-pakettien omat alariippuvuudet asentuvat kontin buildissa eivätkä ole osa lähdekoodia.
**Tavaramerkit.** Bluugo-nimi ja -logo ovat Bluugo Oy:n tavaramerkkejä. MIT-lisenssi koskee koodia ja dokumentaatiota,
mutta ei anna oikeutta käyttää Bluugo-nimeä tai -logoa (`static/img/bluugo-logo.*`, `static/img/logo-*.png`)
toisen tuotteen nimenä, tunnuksena tai markkinoinnissa. Jatkokehittäjä voi vaihtaa logon omaansa.
GS1, GS1 Digital Link ja EPCIS ovat GS1 AISBL:n tavaramerkkejä tai standardeja; ratkaisu ei ole GS1:n tuote.
