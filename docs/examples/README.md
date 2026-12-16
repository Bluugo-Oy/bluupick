# Synteettiset EPCIS 2.0 -esimerkkiaineistot

Kaikki toimijat, sijainnit, tuotteet, GLN-, GTIN- ja SSCC-tunnisteet sekä erät ovat keksittyjä. Aineisto ei sisällä
pilottiyritysten tietoja eikä henkilötietoja.

| Tiedosto | Erä | Tapahtumia | Tila | Mitä näyttää |
|---|---|---|---|---|
| `01_mansikka_ketju.jsonld` / `.xml` | mansikka 500 g, erä 260629MA | 56 | Todennettu | Koko ketju: sadonkorjuu (ILMD), pakkaus (TransformationEvent), lavat ja rullakot (AggregationEvent), lähetykset ja vastaanotot, kylmävarasto, kuljetuksen anturitiedot, hyllytys ja myynti |
| `02_kylmaketju_poikkeama.jsonld` / `.xml` | mansikka 500 g, erä 260813MA | 55 | Huomio | Kuljetuksen anturi raportoi 11,8 °C, raja tuoreelle on 8 °C: kylmäketjun tarkistus |
| `03_massatase_poikkeama.jsonld` / `.xml` | luomumetsämustikka 250 g, erä 260820MU | 49 | Ei todennettu | Sadonkorjuuerästä pakattiin 214 kg, vaikka korjattiin 182 kg: massataseen tarkistus |
| `index.json` | | | | Tiedostojen erät, tapahtumamäärät ja jokaisen tarkistuksen odotettu tulos |

Jokainen tiedosto sisältää erän koko ketjun, myös sadonkorjuuerät ja lavat, joilla erä kulki. Siksi mukana on myös
saman lavan muiden erien tapahtumia.

## Käyttö

- **Käyttöliittymä:** Kirjaukset → Kirjaa tapahtumia → Tiedosto. Pääkäyttäjä voi tuoda koko tiedoston.
- **Rajapinta:** `POST /epcis/2.0/capture` toimijan API-avaimella. Toimijan avaimella voi kirjata vain toimijan omista
  sijainneista, joten koko ketju lähetetään toimijoittain (ks. `epcis/tests_api.py`).
- **Tarkistukset** tarvitsevat perustiedot (toimijat, sijainnit, tuotteet) ja prosessimallin. Ne ovat testiaineistossa
  (`testdata/`). Tapahtumat tallentuvat myös ilman perustietoja, mutta silloin tunnistamattomat GLN:t näkyvät
  poikkeamina.

## Tiedostojen luonti ja tarkistus

```bash
python3 tools/make_examples.py            # luo tiedostot testiaineistosta väliaikaiseen testikantaan
python manage.py test epcis.tests.ExampleFileTests epcis.tests_api
```

`ExampleFileTests` tuo jokaisen tiedoston (JSON-LD ja XML) järjestelmään, jossa on vain perustiedot ja mallit, ja
tarkistaa, että jokainen tapahtuma tallentuu ja erä saa täsmälleen `index.json`:n tarkistustulokset.
`tests_api` lähettää samat tiedostot HTTP-rajapintaan toimijakohtaisilla API-avaimilla.
