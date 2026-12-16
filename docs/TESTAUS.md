# Bluupick – testaus

## Testien ajo

```bash
# kontissa (README:n asennuksen jälkeen)
docker compose exec bepcis python manage.py test

# ilman konttia: Python 3.12 ja requirements.txt
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
python manage.py test
```

Testit luovat oman synteettisen aineistonsa (`testdata/`: kuvitteelliset toimijat, tuotteet, mallit ja marjakausi
2026) väliaikaiseen testikantaan. Sovelluksen omaan kantaan (`data/`) ei kosketa, joten testit voi ajaa myös
käytössä olevassa asennuksessa.

Testiajon tulosteessa näkyy rivejä kuten `Forbidden (Permission denied)` ja `Bad Request`. Ne ovat odotettuja: testit
tarkistavat, että luvaton tai virheellinen pyyntö hylätään.

## Mitä testataan

| Alue | Testiluokat | Esimerkkejä |
|---|---|---|
| GS1-tunnisteet | `epcis.tests.Gs1Tests` | tarkistenumerot, GTIN/GLN/SSCC, EPC URN ↔ GS1 Digital Link |
| Vastaanotto ja tarkistukset | `epcis.tests.ChainTests` | koko marjakauden erien tilat, massatase- ja kylmäketjupoikkeamat, JSON-LD ja EPCIS 1.2 XML, virheelliset tunnisteet, liian suuret erät |
| Esimerkkiaineistot | `epcis.tests.ExampleFileTests` | `docs/examples` JSON-LD ja XML tuodaan tyhjään järjestelmään, ja tilat toistuvat |
| **EPCIS 2.0 -rajapinta HTTP:n yli** | `epcis.tests_api.ApiHttpTests` | juuri ja tunnistautuminen, koko ketju toimijakohtaisilla API-avaimilla, XML-lähetys, kysely (JSON-LD, XML, yksittäinen tapahtuma), idempotenssi, hylkäykset |
| XML ↔ JSON-LD | `epcis.tests.XmlRoundTripTests` | sama sisältötiiviste kummastakin muodosta |
| Bluupick-yhteydet | `epcis.tests.PeerTests` | kättely, perustietojen siirto, synkronointi |
| Tietoturva | `epcis.tests.SecurityTests`, `epcis.tests.HardeningTests` | näkyvyys toimijoittain, API-avaimen rajaus omiin sijainteihin, CSRF, XML:n DOCTYPE, tilausten URL:t, sisäverkon osoitteet |
| Saldo, takaisinveto, poisto | `epcis.tests.StockRecallDeleteTests`, `epcis.tests.RecallEventTests` | erän saldo, takaisinveto EPCIS-tapahtumana, poiston vaikutukset |
| Prosessimallit ja reitit | `chain.tests.*` | vaiheiden kohdistus, haarautuvat reitit, reittitarkistus, pakollinen edeltävä vaihe, sadonkorjuu + pakkaus |
| Perustiedot ja roolit | `core.tests.*` | toimijat, sijainnit, tuotteet, roolit, valikko-oikeudet, tyhjä järjestelmä |
| Mobiilikirjaus | `epcis.tests.StepFormTests`, `epcis.tests.StepExampleTests` | vaiheen lomake ja kirjausesimerkki jokaiselle vaiheelle |

## Rajapintatestit (`epcis/tests_api.py`)

Testit käynnistävät Djangon testipalvelimen ja kutsuvat sitä oikeina HTTP-pyyntöinä. Jokainen ketjun toimija saa
oman API-avaimen ja lähettää omat tapahtumansa, kuten toimijoiden järjestelmät tekisivät.

| Testi | Kutsut | Odotettu tulos |
|---|---|---|
| `test_api_root_and_authentication` | `GET /epcis/2.0/`; `POST /capture` ilman avainta; `GET /events` väärällä avaimella | 200, `epcisVersion` 2.0.0, otsake `GS1-EPCIS-Version`; 401; 401 |
| `test_full_chain_json_ld_by_each_party` | `POST /epcis/2.0/capture` (JSON-LD) jokaiselta toimijalta, `GET /capture/{id}`, sama lähetys uudelleen | 202 + `Location`, kaikki 56 tapahtumaa tallennettu; tila `success`; toisto tallentaa 0 (idempotentti); erä *Todennettu* |
| `test_xml_capture_and_deviation` | `POST /capture` (EPCIS 2.0 XML) jokaiselta toimijalta | 202; kylmäketjuerä saa tilan *Huomio* |
| `test_query_interface` | `GET /events?EQ_bizStep=shipping` (JSON-LD ja XML), `GET /events/{eventID}`, `GET /events?perPage=abc` | 200 ja vain lähetykset; XML:ssä sama määrä; yksittäinen tapahtuma; 400 |
| `test_rejections` | toisen toimijan sijainnista kirjaus, virheellinen SSCC-tarkiste, rikkinäinen JSON | 400 ja `eventsFailed` 1; 400 ja virhe SSCC:stä; 400; mitään ei tallennu |

## Testiajo puhtaasta paketista 15.12.2026

Paketti asennettiin ja testattiin erillään pilottiympäristöstä. Täysi loki: [testiajo_20261215.log](testiajo_20261215.log).

| Vaihe | Tulos |
|---|---|
| Jakelupaketti `tools/package.py` | 214 tiedostoa; ei `.env`-tiedostoja, tietokantaa eikä git-historiaa |
| Purku tyhjään kansioon, uusi Python 3.12 -ympäristö, `requirements.txt` | Django 5.2.18, whitenoise 6.12.0, gunicorn 26.2.0, anthropic 1.8.0, qrcode 8.2, cryptography 50.0.1 |
| Käynnistyksen vaiheet kuten `entrypoint.sh` | `check` ok, `migrate` ok, `bepcis_init` ok, `bepcis_cleanup` ok, `collectstatic` ok; järjestelmä tyhjä (käyttäjä `admin`, 0 toimijaa, 0 tapahtumaa) |
| Käännökset | 944 tekstiä käännetty suomeksi, ruotsiksi ja saksaksi |
| Automaattitestit | **118 testiä, OK** |
| Esimerkkiaineistojen uudelleenluonti | samat erät, tapahtumamäärät ja tarkistustulokset kuin paketissa |
| Palvelin gunicornilla, HTTP-kutsut | `/login/` 200, `/epcis/2.0/` 200, `/epcis/2.0/events` ilman avainta 401, tuntematon Digital Link 404 |

Ajoympäristö: Linux (aarch64), Python 3.12.3, sama Python-versio kuin kontin `python:3.12-slim`. Ajo tehtiin ilman
Dockeria samoilla vaiheilla kuin `Dockerfile` ja `entrypoint.sh`.
