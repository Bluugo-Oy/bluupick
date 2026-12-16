# Bluupick – UML-dokumentaatio

Bluupick on EPCIS 2.0 -tapahtumavarasto ja jäljitysportaali marjojen alkuperän todentamiseen GS1-standardeilla.
Tämä dokumentti kuvaa järjestelmän rakenteen ja keskeiset toiminnot UML-kaavioina.
Kaaviot ovat [Mermaid](https://mermaid.js.org/)-muodossa, ja GitLab ja GitHub piirtävät ne suoraan.

Sisältö:

1. [Käyttötapaukset](#1-käyttötapaukset)
2. [Komponentit](#2-komponentit)
3. [Tietomalli (luokkakaaviot)](#3-tietomalli-luokkakaaviot)
4. [Sekvenssikaaviot](#4-sekvenssikaaviot)
5. [Tilakaaviot](#5-tilakaaviot)
6. [Käyttöönotto](#6-käyttöönotto)
7. [Hakemistorakenne](#7-hakemistorakenne)

Termit:

| Termi | Merkitys |
|---|---|
| Toimija (Party) | Ketjun yritys tai toimipaikka, tunnisteena osapuolen GLN (AI 417) |
| Sijainti (Location) | Paikka, tunnisteena sijainnin GLN (AI 414) ja laajennus (AI 254), esim. peltolohko tai varasto |
| Tuote (TradeItem) | Kauppatavara, tunnisteena GTIN |
| Erä | GTIN + eränumero (lot). Kuluttajaerä on se erä, jonka kuluttaja skannaa |
| Lava | Logistinen yksikkö, tunnisteena SSCC |
| Tapahtuma (Event) | EPCIS 2.0 -tapahtuma (Object-, Aggregation-, Transformation-, Association- tai TransactionEvent) |
| Prosessimalli | Ketjun vaiheet, toimijat, reitit ja tarkistukset tuotteelle |
| Marjapassi | Kuluttajanäkymä, joka avautuu pakkauksen GS1 Digital Link -koodista |

---

## 1. Käyttötapaukset

Käyttäjät ja heidän tärkeimmät toimintonsa. Valikot ja oikeudet annetaan rooleittain (Rooli → valikkokohdat).

```mermaid
flowchart LR
  admin(["👤 Pääkäyttäjä"])
  actor(["👤 Ketjun toimija<br/>(viljelijä, tukku, terminaali, kauppa)"])
  consumer(["👤 Kuluttaja"])
  ext(["🖥️ EPCIS-kyvykäs järjestelmä"])
  peer(["🖥️ Toinen Bluupick"])
  ai(["☁️ Claude API"])

  subgraph Bluupick
    UC1([Ylläpidä toimijat, sijainnit ja tuotteet])
    UC2([Rakenna prosessimalli ja tarkistukset])
    UC3([Rakenna mobiilinäytöt rooleille])
    UC4([Ylläpidä roolit, valikot ja käyttäjät])
    UC5([Kirjaa tapahtuma mobiililla])
    UC6([Kirjaa tai liitä EPCIS-dokumentti])
    UC7([Seuraa tapahtumia EPCIS-monitorissa])
    UC8([Tarkastele erän prosessia ja todennusta])
    UC9([Tee erälle takaisinveto])
    UC10([Ylläpidä marjapassia])
    UC11([Kysy AI-apurilta])
    UC12([Avaa marjapassi 2D-koodista])
    UC13([Lähetä tapahtumia REST-rajapintaan])
    UC14([Vastaanota uudet tapahtumat tilauksena])
    UC15([Synkronoi ketju toisen Bluupickin kanssa])
  end

  admin --> UC1 & UC2 & UC3 & UC4 & UC9 & UC10
  actor --> UC5 & UC6 & UC7 & UC8 & UC11
  admin --> UC7 & UC8 & UC11
  consumer --> UC12
  ext --> UC13
  ext --> UC14
  peer <--> UC15
  UC11 -.-> ai
```

| Käyttötapaus | Kuvaus | Toteutus |
|---|---|---|
| Ylläpidä perustiedot | Toimijat (GLN, vaihe, kaupunki, sertifikaatit), sijainnit (GLN + laajennus, geoalue) ja tuotteet (GTIN, pakkaustaso). Käytössä olevaa tietoa ei poisteta, vaan se merkitään ei-aktiiviseksi | `core/masterdata.py` |
| Rakenna prosessimalli | Vaiheet (toimija, bizStep, seuraavat vaiheet eli reitit) ja tarkistukset (11 sääntötyyppiä) | `chain/views.py`, `chain/rules.py` |
| Rakenna mobiilinäytöt | Roolin näytöt kentistä raahaamalla. Näyttö sidotaan mallin vaiheeseen, josta tapahtumatyyppi ja bizStep tulevat | `mobile/views.py`, `mobile/fields.py` |
| Kirjaa mobiililla | Lomake muodostaa EPCIS 2.0 -tapahtuman. SSCC luodaan automaattisesti, ja saldo tarkistetaan | `mobile/fields.py` → `epcis/capture.py` |
| Kirjaa EPCIS-dokumentti | EPCIS 2.0 JSON-LD, EPCIS 2.0 XML tai EPCIS 1.2 XML liittämällä, tiedostona tai REST-rajapintaan | `epcis/capture.py`, `epcis/xmlio.py` |
| Prosessi ja todennus | Erän tapahtumat kohdistetaan mallin vaiheisiin, ja tarkistukset ajetaan | `epcis/trace.py`, `chain/engine.py` |
| Takaisinveto | Takaisinveto tallentuu EPCIS-tapahtumaksi (disposition `recalled`), ja erää ei voi enää kirjata | `epcis/views.py`, `epcis/capture.py` |
| Marjapassi | GS1 Digital Link `/01/{GTIN}/10/{erä}` avaa kuluttajanäkymän. Skannaus kirjataan ilman henkilötietoja | `passport/views.py` |
| AI-apuri | Claude vastaa kysymyksiin työkaluilla, jotka lukevat tapahtumia käyttäjän oikeuksin | `assistant/engine.py` |
| Rajapinnat | EPCIS 2.0 REST (capture, events, tilaukset) ja Bluupick-järjestelmien välinen synkronointi | `epcis/views.py`, `epcis/subscriptions.py`, `epcis/peers.py` |

---

## 2. Komponentit

Järjestelmä on yksi Django-sovellus, joka koostuu kuudesta sovellusmoduulista. Tietokantana on SQLite.

```mermaid
flowchart TB
  subgraph Clients["Asiakkaat"]
    browser["Selain<br/>(portaali)"]
    phone["Puhelin<br/>(mobiilikirjaus /m/app/)"]
    scan["Kuluttajan puhelin<br/>(2D-koodi)"]
    epcisSys["EPCIS-kyvykäs järjestelmä"]
    peerSys["Toinen Bluupick"]
  end

  subgraph App["Bluupick (Django 5, gunicorn)"]
    core["core<br/>perustiedot, roolit, valikot,<br/>GS1-tunnisteet, CBV"]
    epcis["epcis<br/>vastaanotto, tapahtumavarasto,<br/>jäljitys, monitori, REST-API,<br/>tilaukset, Bluupick-yhteydet"]
    chain["chain<br/>prosessimallit, vaiheet,<br/>tarkistussäännöt"]
    mobile["mobile<br/>mobiilinäytöt ja -kirjaus,<br/>näyttörakentaja"]
    passport["passport<br/>marjapassi,<br/>Digital Link -resolveri"]
    assistant["assistant<br/>AI-apuri"]
  end

  db[("SQLite<br/>data/bepcis.sqlite3")]
  claude["Claude API"]
  osm["OpenStreetMap-tiilet"]

  browser --> core & epcis & chain & mobile & passport & assistant
  phone --> mobile
  scan --> passport
  epcisSys -- "EPCIS 2.0 REST<br/>Bearer-token" --> epcis
  epcis -- "tilaus (webhook push)" --> epcisSys
  epcis <-- "/epcis/2.0/bluugo/*" --> peerSys

  mobile --> epcis
  mobile --> chain
  epcis --> chain
  epcis --> core
  chain --> core
  passport --> epcis
  passport --> chain
  assistant --> epcis
  assistant --> claude
  browser -. kartta .-> osm

  core & epcis & chain & mobile & passport & assistant --> db
```

| Moduuli | Keskeiset tiedostot | Vastuu |
|---|---|---|
| `core` | `models.py`, `masterdata.py`, `roles.py`, `access.py`, `menu.py`, `gs1.py`, `cbv.py`, `geo.py`, `crypto.py`, `setup.py` | Toimijat, sijainnit, tuotteet, roolit ja profiilit, valikko-oikeudet, GS1-tunnisteiden tarkistus ja muunnos (EPC URN ↔ Digital Link), CBV 2.0 -sanasto, salaisuuksien salaus |
| `epcis` | `capture.py`, `xmlio.py`, `models.py`, `trace.py`, `present.py`, `query.py`, `stock.py`, `subscriptions.py`, `peers.py`, `examples.py`, `views.py` | Sanomien vastaanotto ja validointi, tapahtumien tallennus ja tunnisteindeksi, erän jäljitys, saldo, takaisinveto, REST-rajapinta, tilaukset, Bluupick-yhteydet |
| `chain` | `models.py`, `engine.py`, `rules.py`, `exchange.py`, `views.py` | Prosessimallit, tapahtumien kohdistus vaiheisiin, reitit, tarkistukset ja kokonaistila, mallien välitys |
| `mobile` | `models.py`, `fields.py`, `steps.py`, `views.py` | Roolikohtaiset näytöt, kenttätyypit, EPCIS-tapahtuman muodostus lomakkeesta, näyttörakentaja |
| `passport` | `models.py`, `views.py` | Marjapassin osiot, kuluttajanäkymä, QR-koodi, skannausten kirjaus |
| `assistant` | `models.py`, `engine.py`, `views.py` | Claude-yhteys, työkalut tapahtumien lukemiseen, kyselyloki |

---

## 3. Tietomalli (luokkakaaviot)

### 3.1 Perustiedot ja käyttäjät (`core`)

```mermaid
classDiagram
  direction LR
  class Party {
    name
    gln : GLN 13, uniikki
    gcp : GS1-yritystunniste
    stage : producer|packer|wholesale|retail|consumer|authority|network
    city, region, lat, lon
    business_id
    certifications : JSON
    public : näkyy kuluttajalle
    active
    pgln() AI 417 URI
  }
  class Location {
    gln : GLN 13
    ext : GLN-laajennus (AI 254)
    name : fi/en/sv/de
    kind : farm|field|packing|dc|store|shelf|...
    lat, lon
    area : GeoJSON (esim. peltolohko)
    active
    uri() AI 414 URI
    by_uri(uri)$
  }
  class TradeItem {
    gtin : GTIN 14, uniikki
    name : fi/en/sv/de
    brand
    level : bulk|consumer|case
    berry : tuoteryhmä
    contains_qty
    net_g
    temp_class : fresh|frozen|unknown
    shelf_days
    active
  }
  class Role {
    code
    names : fi/en/sv/de
    stage
    steps : ["malli/vaihe", ...]
    sees_all
    active
  }
  class Group {
    <<Django>>
    permissions : core.menu_*
  }
  class User {
    <<Django>>
    username
    is_superuser
  }
  class Profile {
    theme
  }
  class MenuAccess {
    <<oikeuksien kantaja, ei taulua>>
    menu_monitor, menu_process, menu_capture, ...
  }

  Party "1" *-- "0..*" Location : locations
  Party "1" o-- "0..*" TradeItem : owner
  TradeItem "0..1" <-- "0..*" TradeItem : contains
  Role "1" -- "1" Group
  User "1" -- "1" Profile
  User "0..*" -- "0..*" Group : groups
  Profile "0..*" --> "0..1" Party : party
  Profile "0..*" --> "0..*" Party : parties
  Profile "0..*" --> "0..*" Location : locations
  Group ..> MenuAccess : oikeudet
```

### 3.2 Tapahtumavarasto ja integraatiot (`epcis`)

```mermaid
classDiagram
  direction LR
  class CaptureJob {
    created
    via : api|mobile|upload|ui|peer
    fmt : json|xml|xml12
    status : done|partial|failed
    n_events, n_failed
    errors, warnings : JSON
  }
  class Event {
    event_id : eventID, uniikki
    event_type
    action : ADD|OBSERVE|DELETE
    event_time, tz_offset, record_time
    biz_step, disposition : CBV
    read_point, biz_location
    stage
    source_gln, dest_gln
    doc : EPCIS 2.0 JSON-LD
    content_hash : SHA-256
    via
    has_sensor, temp_alert
    summary : JSON
  }
  class EventKey {
    key : EPC / epcClass URI
    role : epc|parent|child|input|output|quantity
    kind : sscc|sgtin|lgtin|...
    lot_key : GTIN|erä
    qty, uom
  }
  class LotRecall {
    lot_key : uniikki
    gtin, lot
    reason
    created
  }
  class ApiKey {
    name
    prefix
    hashed : SHA-256
    last_used
    active
    make(party, name)$
    lookup(raw)$
  }
  class Subscription {
    name
    url
    query : JSON
    fmt : json|xml
    secret_enc : HMAC-salaisuus salattuna
    active
  }
  class Delivery {
    created
    n_events
    status
    ok
    error
  }
  class Peer {
    url
    token_enc : salattu
    active
    last_sync, last_ok, last_error
    models_sig
  }
  class PeerEvent {
    direction : in|out
  }
  class PeerLog {
    created
    direction
    n_events, n_models, n_master
    ok, error
  }
  class Party {
    <<core>>
  }
  class User {
    <<Django>>
  }

  CaptureJob "0..1" o-- "0..*" Event : events
  Event "1" *-- "1..*" EventKey : keys
  Event "0..*" --> "0..1" Party : party
  CaptureJob --> Party
  CaptureJob --> User
  LotRecall --> User
  ApiKey "0..*" --> "1" Party
  Subscription "0..*" --> "1" Party
  Subscription "1" *-- "0..*" Delivery
  Peer "0..*" --> "1" Party
  Peer "1" *-- "0..*" PeerEvent : known
  PeerEvent "0..*" --> "1" Event
  Peer "1" *-- "0..*" PeerLog : log
  LotRecall ..> EventKey : lot_key
```

`EventKey` on tunnisteindeksi: jokainen tapahtuman EPC, lava (SSCC) ja määräluokka (GTIN + erä) on oma rivinsä.
Jäljitys kulkee näitä avaimia pitkin, eikä aikaleimoista päätellä mitään.

### 3.3 Prosessimallit, mobiilinäytöt, marjapassi ja AI-apuri

```mermaid
classDiagram
  direction LR
  class ProcessModel {
    code
    version
    name, description : fi/en/sv/de
    status : active|retired
    participants : GLN-lista
    origin : local|imported
    updated
  }
  class Step {
    key
    order
    name : fi/en/sv/de
    kind
    icon, color
    party : toimijan GLN
    biz_steps : CBV bizStep
    next : seuraavat vaiheet (haarat)
    next_colors
    event_types
    required
    consumer_visible, consumer_label
  }
  class Rule {
    key
    rule_type
    params : JSON
    severity : warn|fail
    public : näkyy marjapassissa
    order
  }
  class Screen {
    title, help : fi/en/sv/de
    icon, color
    event_type, action
    biz_step, disposition
    fields : JSON
    model_code, step_key
    order
    active
  }
  class Passport {
    sections : JSON
    story, tips : fi/en/sv/de
    published
    accent
  }
  class Scan {
    created
    gtin, lot
    lang, city
    source : qr|web
  }
  class AiSettings {
    model
    key_enc : salattu API-avain
    effort
    enabled
    get()$
  }
  class ChatLog {
    created
    question, answer
    tools : JSON
    ok
    page
  }
  class TradeItem {
    <<core>>
  }
  class Role {
    <<core>>
  }
  class User {
    <<Django>>
  }

  ProcessModel "1" *-- "1..*" Step : steps
  ProcessModel "1" *-- "0..*" Rule : rules
  ProcessModel "0..*" -- "0..*" TradeItem : items
  Screen "0..*" --> "1" Role : role
  Screen ..> Step : model_code + step_key
  Passport "0..1" -- "1" TradeItem : item
  Scan ..> TradeItem : gtin
  ChatLog --> User
```

Tarkistusten sääntötyypit (`chain/rules.py`):

| `rule_type` | Nimi | Tarkistaa |
|---|---|---|
| `origin` | Alkuperätapahtuma | Erällä on sadonkorjuu, jossa on vaaditut erätiedot ja jonka on kirjannut rekisteröity tuottaja |
| `parties_identified` | Toimijat tunnistettu GLN:llä | Jokainen tapahtuma tulee GLN-rekisterin sijainnista |
| `mass_balance` | Massatase | Pakattu paino ei ylitä raaka-aine-erien painoa |
| `handover` | Katkeamaton ketju | Jokaisella lähetetyllä SSCC:llä on vastaanotto. Avoin lähetys on tila, ei poikkeama |
| `temperature` | Kylmäketju | Anturiarvot pysyvät tuotteen lämpötilarajan alla |
| `integrity` | Tapahtumien eheys | Sisältötiiviste vastaa tallennettua |
| `certification` | Sertifiointi | Vaiheen toimijalla on vaadittu sertifikaatti |
| `required_ilmd` | Pakollinen erätieto | Vaiheen tapahtumissa on vaaditut ILMD-kentät |
| `step_before` | Pakollinen edeltävä vaihe | Kun vaihe B on kirjattu, ketjusta löytyy vaihe A |
| `route` | Reitti mallin mukainen | Lähetys menee seuraavan vaiheen toimijalle, ja lavan vastaanottaa se, jolle lähettäjä sen lähetti |
| `quantity_balance` | Määrätase | Vaiheesta ei lähde enempää kuin siihen tuli |

---

## 4. Sekvenssikaaviot

### 4.1 Mobiilikirjaus

```mermaid
sequenceDiagram
  autonumber
  actor U as Toimija (puhelin)
  participant M as mobile.views
  participant F as mobile.fields
  participant S as epcis.stock
  participant C as epcis.capture
  participant DB as SQLite
  participant N as epcis.subscriptions / peers

  U->>M: GET /m/app/ (roolin näytöt)
  M-->>U: näytöt, joiden vaihe kuuluu käyttäjän toimijalle
  U->>M: GET screen/{id}/options/
  M->>S: saldot, saapuvat lavat (SSCC)
  M-->>U: valinnat (erät, saapuvat lavat, vastaanottajat = seuraavan vaiheen toimijat)
  U->>M: POST screen/{id}/submit/ (lomakkeen arvot)
  M->>F: build_events(näyttö, arvot, toimija)
  F-->>M: EPCIS 2.0 -tapahtumat (tarvittaessa uusi SSCC ja AggregationEvent)
  M->>C: validate_event(normalize_event(ev))
  alt virheitä
    M-->>U: 400 + virheet
  else kunnossa
    M->>C: capture(document(evs), via="mobile")
    C->>DB: CaptureJob, Event, EventKey (atominen)
    C->>N: notify(job)
    N-->>N: push_all() taustalla + tilaukset on_commit
    M-->>U: 200 + tapahtuma + varoitukset
  end
```

### 4.2 Sanoman vastaanotto (`capture` / `store_event`)

Sama polku palvelee mobiilia, liittämistä, tiedostoa, REST-rajapintaa ja Bluupick-yhteyksiä.

```mermaid
sequenceDiagram
  autonumber
  participant Src as Lähde (API / UI / mobiili / peer)
  participant C as capture()
  participant X as xmlio.parse_xml
  participant St as store_event()
  participant K as stock (takaisinvedot)
  participant DB as SQLite
  participant N as notify()

  Src->>C: raw (JSON-LD tai XML), via, party, user
  alt alkaa merkillä "<"
    C->>X: EPCIS 2.0 tai 1.2 XML
    X-->>C: tapahtumat JSON-muodossa
  else JSON
    C->>C: extract_events()
  end
  C->>DB: CaptureJob
  loop jokainen tapahtuma (transaction.atomic)
    C->>St: store_event(ev)
    St->>St: normalize_event + validate_event<br/>(tyyppi, aika, GS1-tarkisteet, CBV, GLN)
    St->>DB: onko eventID jo olemassa? (duplikaatti ohitetaan)
    St->>St: toimija sijainnin GLN:stä,<br/>käyttäjä saa kirjata vain omista sijainneistaan
    St->>K: recalled_in(avaimet)
    alt erä on takaisinvedetty (eikä tämä ole takaisinvetosanoma)
      St-->>C: virhe "lot ... has been recalled"
    else
      St->>St: anturit -> temp_alert, yhteenveto
      St->>DB: Event + EventKey-rivit
      opt disposition = recalled
        St->>DB: LotRecall
      end
      St-->>C: tallennettu tapahtuma
    end
  end
  C->>DB: CaptureJob.status = done / partial / failed
  opt tallennettuja > 0 ja via != peer
    C->>N: tilaukset ja Bluupick-yhteydet
  end
  C-->>Src: CaptureJob
```

### 4.3 Erän prosessi ja todennus

```mermaid
sequenceDiagram
  autonumber
  actor U as Käyttäjä
  participant V as epcis.views.process
  participant T as epcis.trace
  participant E as chain.engine
  participant R as chain.rules
  participant Cache as välimuisti

  U->>V: GET /epcis/process/{GTIN}/{erä}/
  V->>T: process(gtin, lot)
  T->>Cache: avain proc:{erä}:{maxid-lkm}:{mallit}:{kieli}
  alt välimuistissa
    Cache-->>T: tulos
  else
    T->>T: sukupuu tunnisteista: kuluttajaerä <- pakkaus <- sadonkorjuuerä,<br/>lavat (SSCC) lähetys -> vastaanotto
    T->>E: model_for(tuote)
    T->>E: assign(malli, tapahtumat) -> vaiheet ja tila<br/>(done / current / pending / optional / skipped)
    T->>E: route() -> kuljettu reitti haaroissa
    T->>E: run_rules(malli, erä)
    loop jokainen tarkistus
      E->>R: evaluate(rule, ctx) -> ok / warn / bad / na
    end
    E-->>T: overall(): ok = Todennettu, warn = Huomio, fail = Ei todennettu
    T->>Cache: tallenna
  end
  T-->>V: erä, vaiheet, tarkistukset, kartta, takaisinveto
  V-->>U: prosessisivu
```

### 4.4 Takaisinveto

```mermaid
sequenceDiagram
  autonumber
  actor A as Pääkäyttäjä
  participant V as epcis.views.process_recall
  participant C as epcis.capture
  participant DB as SQLite

  A->>V: POST /epcis/process/{GTIN}/{erä}/recall/ (syy)
  V->>V: _recall_event(): ObjectEvent OBSERVE,<br/>bizStep holding, disposition recalled, bg:recallReason
  V->>C: store_event(ev)
  C->>DB: Event + EventKey
  C->>DB: LotRecall(erä, syy)
  V-->>A: erä näkyy takaisinvedettynä (prosessit, marjapassi, AI-apuri)
  Note over C,DB: Myöhemmät kirjaukset erälle tai sen sisältävälle lavalle hylätään.<br/>Takaisinvetotapahtuman poisto poistaa myös LotRecallin.
```

### 4.5 Kuluttaja skannaa 2D-koodin

```mermaid
sequenceDiagram
  autonumber
  actor K as Kuluttaja
  participant P as passport.views.resolve
  participant T as epcis.trace
  participant DB as SQLite

  K->>P: GET /01/{GTIN}/10/{erä} (GS1 Digital Link)
  P->>P: kieli ?lang= tai Accept-Language
  P->>T: consumer_context(gtin, lot) -> process()
  T-->>P: alkuperä, reitti, kuluttajalle näkyvät vaiheet ja tarkistukset, takaisinveto
  alt passia ei ole julkaistu
    P-->>K: 404
  else
    opt ei esikatselu, ei saman selaimen toistoa (BEPCIS_SCAN_RATE_SECONDS)
      P->>DB: Scan(gtin, erä, kieli) ilman henkilötietoja
    end
    P-->>K: marjapassi
  end
```

### 4.6 EPCIS-kyvykäs järjestelmä: REST ja tilaukset

```mermaid
sequenceDiagram
  autonumber
  participant X as EPCIS-järjestelmä
  participant API as epcis.views (2.0)
  participant C as capture()
  participant S as subscriptions._send

  X->>API: POST /epcis/2.0/capture<br/>Authorization: Bearer token
  API->>API: ApiKey.lookup(token) -> toimija
  API->>C: capture(body, via="api", party)
  C-->>API: CaptureJob
  API-->>X: 202 + Location /epcis/2.0/capture/{id}
  X->>API: GET /epcis/2.0/capture/{id}
  API-->>X: tila, virheet
  X->>API: GET /epcis/2.0/events?EQ_bizStep=...&MATCH_epc=...
  API-->>X: EPCISQueryDocument (vain toimijan näkemät tapahtumat)
  Note over C,S: Uuden tallennuksen jälkeen
  C->>S: on_commit -> taustasäie
  S->>X: POST tilauksen URL (JSON-LD tai XML),<br/>HMAC-allekirjoitus otsakkeessa GS1-Signature
  S->>S: Delivery(status, ok)
```

### 4.7 Kahden Bluupickin yhteys

```mermaid
sequenceDiagram
  autonumber
  actor AdminA as Pääkäyttäjä (A)
  participant A as Bluupick A
  participant B as Bluupick B
  actor AdminB as Pääkäyttäjä (B)

  AdminB->>B: luo token A:n toimijalle (ApiKey)
  AdminB-->>AdminA: osoite + token
  AdminA->>A: connect(toimija, B:n osoite, token)
  A->>A: url_problem() (vain http(s), ei sisäverkkoa ellei sallittu)
  A->>A: ApiKey "Bluupick" B:n käyttöön (paluutoken)
  A->>B: POST /epcis/2.0/bluugo/hello {url, token}
  B->>B: Peer(A) = vastayhteys
  B-->>A: {you: name}

  Note over A,B: Jokaisen kirjauksen jälkeen ja "Synkronoi nyt"
  A->>A: push(peer): scope_ids(toimija) = toimijan omat +<br/>sen erien ketjut ylä- ja alavirtaan, miinus jo lähetetyt
  A->>B: POST /epcis/2.0/bluugo/inbox<br/>{masterdata, models, events (kaupalliset viitteet peitetty)}
  B->>B: apply_master() luo vain puuttuvat toimijat, sijainnit, tuotteet
  B->>B: apply_models() (ei kirjoita omaa mallia yli)
  B->>B: capture(via="peer") + PeerEvent(in) + PeerLog
  B->>B: push_all(): välitys eteenpäin muille yhteyksille,<br/>ei takaisin lähettäjälle
  B-->>A: {eventsCaptured, masterCreated, modelsImported, ...}
  A->>A: PeerEvent(out), PeerLog
```

### 4.8 AI-apuri

```mermaid
sequenceDiagram
  autonumber
  actor U as Käyttäjä
  participant V as assistant.views.ask
  participant E as assistant.engine
  participant Cl as Claude API
  participant DB as SQLite

  U->>V: POST /ai/ask/ (kysymys, sivu)
  V->>E: ask(user, kysymys, historia)
  E->>E: get_key(): .env ANTHROPIC_API_KEY tai AiSettings.key_enc
  loop kunnes vastaus valmis
    E->>Cl: messages + työkalut
    Cl-->>E: tool_use (chain_overview, list_lots, trace_lot,<br/>search_events, get_event, gs1_code)
    E->>DB: run_tool(): tapahtumat käyttäjän näkyvyysoikeuksin
    E->>Cl: tool_result
  end
  Cl-->>E: vastaus
  E->>DB: ChatLog
  E-->>V: vastaus
  V-->>U: vastaus
```

---

## 5. Tilakaaviot

### 5.1 Prosessin vaihe erällä (`chain.engine.assign`)

```mermaid
stateDiagram-v2
  [*] --> pending : pakollinen vaihe,<br/>ei tapahtumia
  [*] --> optional : valinnainen vaihe,<br/>ei tapahtumia
  [*] --> skipped : haarautuvassa mallissa<br/>vaihe ei ole erän reitillä
  pending --> done : vaiheen tapahtuma kirjattu
  optional --> done : vaiheen tapahtuma kirjattu
  done --> current : viimeisin kirjattu vaihe reitillä
  current --> done : myöhempi vaihe kirjattu
  done --> pending : vaiheen ainoa tapahtuma poistettu
```

Vaiheiden järjestystä ei päätellä aikaleimoista, joten myöhemmän vaiheen voi kirjata ennen aiempaa.
Puuttuva vaihe tarkoittaa "odottaa kirjausta" eikä ole poikkeama.
Puuttuvasta vaiheesta saa hälytyksen säännöllä `step_before` (Pakollinen edeltävä vaihe).

### 5.2 Erän todennuksen tila (`chain.engine.overall`)

```mermaid
stateDiagram-v2
  [*] --> ok
  ok : Todennettu
  warn : Huomio (Todennettu, huomioita)
  fail : Ei todennettu
  ok --> warn : jokin tarkistus = bad,<br/>vakavuus warn
  ok --> fail : jokin tarkistus = bad,<br/>vakavuus fail
  warn --> fail : jokin tarkistus = bad,<br/>vakavuus fail
  warn --> ok : poikkeama korjattu<br/>(esim. puuttuva kirjaus tehty)
  fail --> ok : poikkeama korjattu
```

Takaisinveto ei muuta tarkistusten tulosta. Se näytetään erän erillisenä tilana ja estää uudet kirjaukset.

### 5.3 Vastaanottoerä (`CaptureJob.status`)

```mermaid
stateDiagram-v2
  [*] --> processing : capture()
  processing --> done : kaikki tapahtumat tallennettu<br/>(duplikaatit ohitettu varoituksella)
  processing --> partial : osa hylätty
  processing --> failed : kaikki hylätty
  done --> [*]
  partial --> [*]
  failed --> [*]
```

### 5.4 Perustieto (toimija, sijainti, tuote, rooli)

```mermaid
stateDiagram-v2
  [*] --> active : luotu
  active --> inactive : merkitään ei-aktiiviseksi
  inactive --> active : aktivoidaan
  active --> [*] : poisto vain jos ei käyttöä<br/>(deletable)
  inactive --> [*] : poisto vain jos ei käyttöä
  note right of inactive
    Käytössä olevaa tietoa ei poisteta.
    GLN, GTIN ja koodi lukitaan, kun tietoa on käytetty.
    Sanoma otetaan silti vastaan.
  end note
```

---

## 6. Käyttöönotto

```mermaid
flowchart LR
  subgraph Host["Palvelin (Docker)"]
    subgraph C["Kontti bepcis (python:3.12-slim, käyttäjä bepcis)"]
      ep["entrypoint.sh<br/>migrate → bepcis_init →<br/>bepcis_cleanup → collectstatic"]
      gu["gunicorn<br/>1 worker, 8 säiettä<br/>portti BEPCIS_PORT"]
      ep --> gu
    end
    vol[("./data (volyymi)<br/>bepcis.sqlite3<br/>secret_key<br/>static/")]
    env[".env<br/>BEPCIS_PUBLIC_URL, ALLOWED_HOSTS,<br/>HTTPS, ADMIN_PASSWORD,<br/>ANTHROPIC_API_KEY ..."]
  end
  proxy["HTTPS-proxy<br/>(X-Forwarded-Proto)"]
  user["Selaimet, puhelimet,<br/>EPCIS-järjestelmät"]

  user -- HTTPS --> proxy -- HTTP --> gu
  gu --- vol
  env -. env_file .-> C
```

| Vaihe | Mitä tapahtuu |
|---|---|
| `migrate` | Kannan rakenne ajan tasalle |
| `bepcis_init` | Pääkäyttäjärooli ja ensimmäinen pääkäyttäjä `admin` (vain jos pääkäyttäjää ei ole) |
| `bepcis_cleanup` | Vanhat kuluttajaskannaukset ja AI-lokit pois (`BEPCIS_RETENTION_MONTHS`) |
| `collectstatic` | Staattiset tiedostot `data/static/` |
| `gunicorn` | Sovellus portissa `BEPCIS_PORT` (sama kontissa ja isännässä) |

Ympäristöasetukset on kuvattu tiedostossa `.env.example` ja README:ssä.

---

## 7. Hakemistorakenne

```text
bluupick/
├── bepcis/        Django-projekti: asetukset, URL-reititys (myös Digital Link /01/...), wsgi
├── core/          perustiedot, roolit, valikot, GS1, CBV, salaus, alustuskomennot
├── epcis/         vastaanotto, tapahtumavarasto, jäljitys, monitori, REST-API, tilaukset, yhteydet
├── chain/         prosessimallit, kohdistus, säännöt, mallien välitys
├── mobile/        mobiilinäytöt, kenttätyypit, näyttörakentaja
├── passport/      marjapassi ja resolveri
├── assistant/     AI-apuri
├── templates/     yhteinen pohja (base.html)
├── static/        CSS, JS, kuvat, kolmannen osapuolen kirjastot (vendor/)
├── locale/        käännökset fi, sv, de (lähdekieli en)
├── testdata/      synteettinen testiaineisto automaattitesteille
├── tools/         käännösten poiminta (i18n.py), jakelupaketti (package.py)
├── docs/          tämä dokumentaatio
├── Dockerfile, compose.yml, entrypoint.sh, .env.example
└── README.md, LICENSE (MIT)
```
