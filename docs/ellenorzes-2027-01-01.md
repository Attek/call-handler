# call-handler – ellenőrzési jelentés

Dátum: 2027-01-01. Vizsgált változat: a `call-handler-main` mappa (0.1.0). A programkódot nem módosítottam, csak ez a fájl került a projektbe.

## 1. Összefoglaló

A kód áttekinthető, jól tagolt, és mind a 34 tesztje lefut. **Éles hívásra viszont még nem alkalmas.** A tesztek az egyes részeket külön nézik, a hibák pedig ott vannak, ahol a részek találkoznak: a Telnyx, a Pipecat és a hívás életciklusa határán.

A legfontosabb öt hiba:

1. **A hívó valószínűleg semmit nem hall.** A Telnyxnek adott válaszból hiányzik a kétirányú hang beállítása (H-01).
2. **Az asszisztens nem köszön.** Megvárja, amíg a hívó megszólal, így a kötelezőnek szánt tájékoztatás (AI, naplózás) is elmarad (H-02).
3. **Az „átkapcsolás emberhez” hibás.** A bot a hívásban marad, tovább hallgatja, leiratozza és meg is szólalhat, később pedig bonthatja a hívást (H-03).
4. **Ha hívás közben kiesik az LLM, néma csend következik.** Nincs bocsánatkérés, nincs átkapcsolás, és a naplóban sincs nyoma (H-04).
5. **Egy rendelés kétszer is leadható**, ha a hívó közbeszól, vagy ha a pizzéria rendszere lassan válaszol (H-05).

| Súlyosság | Darab | Jelentése |
|---|---|---|
| Kritikus | 5 | éles hívás előtt javítandó |
| Magas | 7 | a pilot előtt javítandó |
| Közepes | 11 | a pilot alatt pótolható |
| Alacsony | 8 | rendbetétel |

## 2. Mit és hogyan ellenőriztem

- A teljes forráskódot, a teszteket, a konfigurációt és a dokumentációt elolvastam, és összevetettem a saját specifikációval.
- A lockfile pontos verzióival (Pipecat 1.19.0, FastAPI 0.170.8) elkülönített másolatban futtattam, PostgreSQL 16 mellett.
- **Hívásszimulációt** írtam: valódi szerver, valódi Pipecat-pipeline és adatbázis, hamis Telnyx-klienssel, STT-vel, TTS-sel és helyi ál-LLM-mel. 13 forgatókönyvet futtattam le, ezek közül három a javasolt javításokat próbálta ki.
- A Telnyx és a Pipecat dokumentációjával is egyeztettem.

A találatoknál jelölöm a bizonyíték fajtáját:

- **[Reprodukálva]**: futtatással előidéztem.
- **[Dokumentáció]**: a kód ellentmond a gyártói leírásnak.
- **[Kódolvasás]**: a kódból következik, külön nem futtattam.

**Nem ellenőriztem:** élő Telnyx-hívást, valódi Deepgram-, ElevenLabs-, Azure-, Claude- és OpenAI-hívást, a magyar beszédfelismerés minőségét, a Docker-képet (a gépen nincs Docker) és a terhelést. Az ál-LLM válaszai előre megírtak voltak, tehát a szimuláció a rendszer viselkedését mutatja, nem a modellét.

## 3. Kritikus hibák

### H-01 – Hiányzik a `bidirectionalMode="rtp"`, a hívó nem hallja a botot
**Hely:** `src/callhandler/app.py:46` · **[Dokumentáció]**

A válasz jelenleg `<Connect><Stream url="..."/></Connect>`. A Telnyx leírása szerint a `bidirectionalMode` alapértéke `mp3`, a program viszont nyers PCMU hangot küld vissza. A Pipecat saját Telnyx-példája is kiírja a `bidirectionalMode="rtp"` értéket. A `test_app.py` csak az URL-t nézi, ezért a teszt zöld.

**Javítás** (a bejövő kodeket is rögzíti, lásd H-06):
```python
f'<Connect><Stream url={url} bidirectionalMode="rtp" '
f'bidirectionalCodec="PCMU" codec="PCMU"/></Connect>'
```

### H-02 – Az asszisztens nem szólal meg a hívás elején
**Hely:** `src/callhandler/pipeline.py:180` (nincs `on_client_connected` kezelő) · **[Reprodukálva]**

12 másodpercig hallgató hívónál 0 hangcsomag ment ki, és az LLM sem kapott kérést. A rendszerprompt kéri ugyan az üdvözlést, de semmi nem indítja el. A `docs/deploy.md` ellenőrzőlistája viszont elvárja („az asszisztens köszön magyarul”).

**Javítás:** új bérlői mező, pl. `greeting`, amelyet a program rögtön felolvas:
```python
@transport.event_handler("on_client_connected")
async def on_connected(transport, client):
    await worker.queue_frame(TTSSpeakFrame(tenant.greeting))
```
Kipróbáltam, a köszöntés működik és a naplóba is bekerül. Azért jobb fix szöveggel, mert az AI- és adatkezelési tájékoztatás így mindig, azonos formában elhangzik. Claude-dal valódi kulccsal is ki kell próbálni, mert a beszélgetés ekkor asszisztensi üzenettel kezdődik.

### H-03 – Átkapcsolás után a bot a vonalban marad, majd bonthatja a hívást
**Hely:** `pipeline.py:144-147`, `pipeline.py:102`, `app.py:60-72` · **[Reprodukálva]**, a Telnyx oldali hatás **[Dokumentáció]**

A `transfer()` csak elküldi a Telnyx-parancsot, a pipeline fut tovább. Három következménye van:

- **Lehallgatás.** Az átkapcsolás után elhangzó „Jó napot, a kártyaszámom...” mondatot a rendszer leiratozta, az adatbázisba írta, elküldte az LLM-nek, és a bot rá is szólalt. Ez csak akkor nem fordul elő, ha a Telnyx az átkapcsoláskor magától lezárja a streamet; erről a dokumentáció nem nyilatkozik.
- **Bontás tétlenségnél.** 300 mp tétlenség után a Pipecat leállítja a pipeline-t, és `hangup` parancsot küld ugyanarra a hívásra. Rövidített időkorláttal ez be is következett az átkapcsolás után.
- **Bontás a hibaágon.** Az `app.py` átkapcsol, majd azonnal lezárja a WebSocketet. A `<Connect>` után nincs több utasítás, és a Pipecat leírása szerint ha a dokumentum kifut, a Telnyx a hívást *az átkapcsolt lábbal együtt* bontja. Vagyis a hiba esetére szánt mentőút valószínűleg magát a hívást szakítja meg.

**Javasolt megoldás:** az átkapcsolást ne API-parancs, hanem a TeXML-dokumentum folytatása végezze.
```xml
<Connect><Stream .../></Connect>
<Redirect>https://HOST/telnyx/after/{CallSid}</Redirect>
```
A stream végén a `/telnyx/after` végpont dönt:
- átkapcsolás vagy hiba esetén `<Say>` és `<Dial>transfer_number</Dial>`,
- rendes befejezésnél `<Hangup/>`.

Így megszűnik a lehallgatás, elhangzik a specifikációban előírt bocsánatkérés, a „nem veszi fel” ág is kezelhető, és nem kell a `CallSid` = `call_control_id` feltevésre építeni. Az `auto_hang_up` ilyenkor nem küldhet bontást. Ezt az utat élő hívással kell igazolni.

### H-04 – Hívás közbeni szolgáltatóhiba: néma csend, napló nélkül
**Hely:** `pipeline.py:136-142`, `app.py:57` · **[Reprodukálva]**

Az LLM 401-es hibája után a hívó 14 mp-ig semmit nem hallott, nem történt átkapcsolás, a napló pedig `end_reason = hangup` értékkel, hibabejegyzés nélkül zárult. Az ok: a Pipecat a hibát nem kivételként dobja, hanem `ErrorFrame`-ként jelzi, a program viszont csak a kivételt figyeli. A kezelő valójában csak az indítási hibákat fogja meg, pl. a hiányzó kulcsot. Ugyanez várható STT- és TTS-hibánál.

**Javítás:** az `on_pipeline_error` esemény kezelése:
```python
@worker.event_handler("on_pipeline_error")
async def on_error(worker, frame):
    await calllog.add_error(call_id, str(frame.error))
    if frame.processor and not frame.processor.is_usable:
        ...  # átkapcsolás a H-03 szerint, end_reason="error"
```
Az átmeneti hibákra számláló kell, pl. két egymás utáni sikertelen válasz után átkapcsolás.

### H-05 – Kétszer leadott rendelés
**Hely:** `webhook.py:33-47`, `pipeline.py:164` · **[Reprodukálva]**

Két egymástól független út vezet ide:

1. **Közbeszólás.** Ha a hívó megszólal, amíg a `place_order` fut, a Pipecat megszakítja a hívást, és a modell `CANCELLED` eredményt lát, holott a pizzéria már megkapta a rendelést. Ha a modell ezután újra leadja, a rendelés kettő lesz. A szimulációban 2 rendelés érkezett be, **a naplóban viszont csak 1 szerepelt**. Az újbóli leadást az ál-LLM-nek előre megírtam, de a félrevezető `CANCELLED` miatt egy valódi modelltől is várható.
2. **Időtúllépés.** 5 mp után a program ugyanazt a POST-ot újra elküldi, pedig az első kérés is teljesülhetett. A kérésben nincs olyan azonosító, amelyből a fogadó oldal felismerné az ismétlést.

**Javítás:**
- A bérlői toolok `cancel_on_interruption=False` beállítással fussanak. Kipróbálva: közbeszólás után is 1 rendelés született, a napló teljes volt, és a bot utólag megmondta az eredményt.
- Minden tool-hívás kapjon `X-Idempotency-Key` fejlécet, amely az újrapróbálásnál változatlan. Ezt a webhook-szerződésben (README) is elő kell írni.
- A `ToolSpec` kapjon `retry: bool` mezőt. Lekérdezésnél mehet az újrapróbálás, rendelésnél alapból ne.

## 4. Magas súlyosságú hibák

### H-06 – Nem PCMU/PCMA kodeknél a hívás azonnal megszakad
**Hely:** `pipeline.py:96-103`, `app.py:46` · **[Reprodukálva]**

A Telnyx alapból a hívás saját kodekét továbbítja. G722 kodekkel a stream egy másodpercen belül lezárult, a napló pedig hiba nélkül `hangup`-ot mutatott. **Javítás:** `codec="PCMU"` a `<Stream>`-ben (H-01), valamint az ismeretlen kodek naplózása hibaként.

### H-07 – A `/telnyx/voice` végpont nem ellenőrzi, hogy a kérés a Telnyxtől jön-e
**Hely:** `app.py:35-46` · **[Reprodukálva]**

Aláírás nélküli kérés is 200-as választ kap. Aki ismeri a címet és a pizzéria számát, hívásokat indíthat, a WebSocketre csatlakozva a megrendelő költségére használhatja az STT-t, LLM-et és TTS-t, sőt hamis rendelést is leadhat.

**Javítás:** a Telnyx Ed25519 webhook-aláírásának ellenőrzése a fiók nyilvános kulcsával, időbélyeg-korláttal (a fejlécek pontos nevét a Telnyx aktuális leírásából kell venni). Kiegészítésként a stream URL-be egyszer használható véletlen token kerüljön a `CallSid` helyett.

### H-08 – A `.env`-be írt szolgáltatói kulcsok helyi futtatásnál nem érvényesülnek
**Hely:** `providers.py:13-17`, `settings.py:5` · **[Reprodukálva]**

A `Settings` beolvassa a `.env`-et, a `providers.py` viszont az `os.environ`-ból olvas, ahová a `.env` tartalma nem kerül be. A README szerinti helyi indításnál ezért minden hívás `missing environment variable DEEPGRAM_API_KEY` hibával végződik. Dockerben működik, mert ott az `env_file` valódi környezeti változót ad.

**Javítás:** a kulcsok legyenek a `Settings` mezői. Átmenetileg elég a `uv run --env-file .env callhandler serve`.

### H-09 – Windowson a program el sem indul
**Hely:** `cli.py:78-85` · **[Reprodukálva]**

A psycopg aszinkron módja nem működik a Windows alapértelmezett `ProactorEventLoop`-jával: 30 mp várakozás után `PoolTimeout` jön, és az adatbázist használó tesztek is ezen akadnak el. Linuxon és Dockerben nincs gond. **Javítás:** Windowson `asyncio.run(..., loop_factory=asyncio.SelectorEventLoop)`, a tesztekben hasonlóan; vagy a README mondja ki, hogy csak Linux, macOS és Docker támogatott.

### H-10 – Windowson elromlanak az ékezetek a rendszerpromptban
**Hely:** `cli.py:18`, `db.py:13`, `tests/test_e2e_text.py:31,98` · **[Reprodukálva]**

A `read_text()` kódolás nélkül a rendszer kódlapját (cp1250) használja: „Pizzéria” helyett „PizzĂ©ria” kerül az adatbázisba, hibaüzenet nélkül. **Javítás:** mindenhol `read_text(encoding="utf-8")`.

### H-11 – A hibás bérlő-konfiguráció csak élő hívásnál derül ki
**Hely:** `tenants.py:8-26`, `tools.py:25-28` · **[Reprodukálva]**

A modell elfogadott egy bérlőt ismeretlen STT-vel és LLM-mel, `alma` telefonszámmal, üres aláírótitokkal, `nem-url` webhookcímmel és kétszer szereplő, foglalt nevű toollal. Mindez a hívónál bukna ki. **Javítás:** pydantic-validátorok a `Tenant`-ban és a `ToolSpec`-ben: szolgáltatónév a regiszterből, E.164 telefonszám (a `transfer_number` is, amelyet most semmi nem normalizál), érvényes URL, nem üres titok, egyedi és nem foglalt toolnév.

### H-12 – Személyes adat kerül a konténernaplóba
**Hely:** nincs naplózási beállítás; `docker-compose.yml` · **[Reprodukálva]**

A Pipecat alapból DEBUG szinten ír a kimenetre, és ebben benne van a teljes beszélgetés és a tool-hívások minden adata (név, cím, telefonszám). Ez a Docker-naplóba kerül, amelyre a 30 napos törlés nem vonatkozik, és méretkorlát sincs beállítva. Ellentmond a README adatvédelmi szakaszának.

**Javítás:** induláskor `logger.remove()` és INFO szint, a Compose-ban pedig `max-size` / `max-file` korlát.

## 5. Közepes súlyosságú hibák

| # | Hely | Észrevétel | Javaslat |
|---|---|---|---|
| H-13 | `webhook.py:30`, `app.py:42` | A hívó száma nem jut el a pizzériához. A példa `place_order` csak `items`-et kér, így nincs cím, név, telefonszám, mennyiség és méret. | `from_number` a webhook törzsébe; a példa bővítése; a prompt kérje a rendelés visszaolvasását és megerősítését. |
| H-14 | `pipeline.py:79`, `calllog.py:47` | Az `end_reason` `hangup` lett akkor is, ha a bot fejezte be, átkapcsolt, vagy az LLM esett ki. A napló így kiértékelhetetlen. | Külön okok: `caller_hangup`, `completed`, `transferred`, `error`, `idle_timeout`. |
| H-15 | `telnyx.py:9`, `pipeline.py:70` | Ha a Telnyx API időtúllépés miatt hibázik, a tool-hívás nem kerül a naplóba. | `try/except` a `transfer()`-ben, a `run_tool` pedig hibánál is naplózzon. |
| H-16 | `telnyx.py:14` | A 2xx válasz csak a parancs elfogadását jelenti, azt nem, hogy a munkatárs felvette. A specifikáció „ha nem veszi fel” ága hiányzik. | A H-03 `<Dial>` megoldása `timeout`-tal és követő üzenettel. |
| H-17 | `webhook.py:33-47`, `cli.py:57` | Lassú webhooknál a két kísérlet kb. 10 mp csend. Az 5 mp ráadásul fázisonként értendő (kapcsolódás, olvasás), így több is lehet. | Összesített időkorlát, és egy „egy pillanat türelmet” mondat kb. 1,5 mp után. |
| H-18 | `app.py:29,43` | A `pending` szótár nem ürül, ha a stream nem épül fel: 1000 kérés után 1000 bejegyzés maradt. Az érintett hívás `ended_at` nélkül marad. | Lejárat (pl. 60 mp), és az árva hívások lezárása `no_stream` okkal. |
| H-19 | `pipeline.py:136` | Nincs felső időkorlát és párhuzamossági korlát. A néma hívó 300 mp-ig foglalja a vonalat, rákérdezés nélkül. | Max. hívásidő (pl. 10 perc), `user_idle_timeout` rákérdezéssel, hívásszám-korlát. |
| H-20 | `app.py:31-33` | A `/healthz` adatbázishiba esetén is `ok`-ot ad. Ilyenkor a `/telnyx/voice` 500-zal tér vissza, a hívó pedig nem kap magyar hibaüzenetet. | Külön `/readyz` adatbázis-próbával; a `voice` hibánál is a `SORRY` TeXML menjen vissza. |
| H-21 | `docs/deploy.md:41` | Ha a `pg_dump` hibázik, a `gzip` miatt a parancs sikeresnek látszik: üres mentés készül, és 14 nap alatt az összes jó mentés törlődik. | `set -o pipefail`, ideiglenes fájl és átnevezés; időnként próba-visszaállítás. |
| H-22 | `docs/deploy.md:38-48` | A 30 nap után törölt hívások a mentésekben még 14 napig megvannak, tehát a tényleges megőrzés kb. 44 nap. | A tájékoztatóban ezt kell közölni, vagy a hívásnaplót kihagyni a mentésből. |
| H-23 | `docker-compose.yml:23` | Ha a `POSTGRES_PASSWORD` tartalmaz `@`, `/` vagy `#` jelet, a `DATABASE_URL` szétesik. A `p@ss/w#rd` jelszónál a program az `ss` nevű géphez kapcsolódna. | URL-kódolás, vagy a mintában kikötni a betű-szám jelszót. |

## 6. Alacsony súlyosságú észrevételek

| # | Hely | Észrevétel |
|---|---|---|
| H-24 | `db.py:12-15` | A séma első létrehozása ütközik, ha két folyamat egyszerre indul (`UniqueViolation`, reprodukálva). Advisory lock megoldja. |
| H-25 | `pipeline.py:84`, `app.py:58` | Az indítási hiba kétszer kerül a naplóba (reprodukálva). |
| H-26 | `tenants.py:29-33` | A `06 1 ...` és a `+` nélküli `36...` alakot nem alakítja E.164-re; a `+36(0)1...` alakból hibás szám lesz. |
| H-27 | `webhook.py:48-58` | A 3xx választ sikernek veszi, ha JSON objektum van benne (reprodukálva). Csak a 2xx legyen siker, ahogy a README írja. |
| H-28 | `pipeline.py:118-121` | A `system` szerepű üzenet a Pipecat 1.9 óta elavult, a 2.0 kiveszi. A `pyproject.toml` `>=1.19.0` feltétele a 2.0-t is engedi: kell egy `<2` felső korlát. |
| H-29 | `providers.py:53,62` | A modellnevek a kódba vannak írva (`claude-sonnet-4-5`, `gpt-4.1`), azóta vannak újabbak. Legyen bérlői vagy környezeti beállítás; telefonnál a válaszidő miatt egy gyorsabb modellt is érdemes mérni. |
| H-30 | `scripts/stt_tts_spike.py` | A mérés `nova-2`-t használ, az éles kód `nova-3`-at, tehát nem azt méri, ami futni fog. Az Azure STT-nek mp3-at küld, ennek támogatottságát ellenőrizni kell. Egyetlen HTTP-hiba az egész mérést leállítja. |
| H-31 | több helyen | A `__init__.py` `main()` függvénye, a `google` extra és a `.env.example` `ELEVENLABS_VOICE_ID` sora a szolgáltatásban nem használt. A mintából hiányzik a `DATABASE_URL`. Az `.idea/` mappa a tárban van. A Docker-kép rootként fut, és az `uv:latest` nincs verzióhoz kötve. |

## 7. Működési logika: eltérés a saját specifikációtól

| Elvárás | Állapot |
|---|---|
| Ismeretlen szám udvarias elutasítása | Teljesül |
| Bérlők adatai nem keverednek | Teljesül (teszt is fedi) |
| Aláírt webhook, 64 KiB korlát, hibás JSON kezelése | Teljesül |
| Közbevágás | A hang leáll, de a futó rendelést is megszakítja (H-05) |
| Befejezéskor a búcsúmondat végigmegy | Teljesül (szimulációban igazolva) |
| A hívó tájékoztatása: AI, naplózás | Nem teljesül, amíg a hívó meg nem szólal (H-02) |
| „Tartós, nem jelezett némaság” kizárása | Nem teljesül (H-02, H-04, H-17) |
| Bocsánatkérés, majd átkapcsolás hiba esetén | Csak az átkapcsolási kísérlet van meg, az is bizonytalan (H-03, H-04) |
| Ha a munkatárs nem veszi fel: tájékoztatás, lezárás | Hiányzik (H-16) |
| Lassú toolnál kitöltő mondat | Hiányzik (H-17) |
| STT-, LLM- és TTS-időzítés, költségbecslés | Hiányzik, csak a teljes késleltetés mérődik |
| STT/TTS összehasonlító mérés (kapu a pilot előtt) | Nem készült el, a projekt dokumentációja is jelzi |
| Válasz 1,5 s alatt | Valódi szolgáltatókkal nem mérhető még |

Egy dokumentációs hiba is ide tartozik. A `docs/deploy.md` ellenőrzőlistája szerint a webhook leállításakor „a hívó átadást kap”. Ez nincs megvalósítva: a modell csak egy hibaüzenetet kap, és rajta múlik, mit tesz.

A másik: a példa bérlő `http://localhost:9000` webhookcíme Dockerben magára a konténerre mutat, így a README Dockeres menetével a toolok nem működnek.

## 8. A tesztek hiányosságai

A 34 teszt zöld, de egyik sem fogja meg a fenti öt kritikus hibát. Ezeket érdemes felvenni:

1. A TeXML-válasz attribútumai (`bidirectionalMode`, `codec`).
2. Csatlakozás után a hívó beszéde nélkül is megszólal a bot.
3. Átkapcsolás után nincs több leirat, LLM-kérés és `hangup`.
4. `ErrorFrame` esetén hibabejegyzés és átkapcsolás történik.
5. Közbeszólás futó `place_order` alatt: pontosan egy rendelés, teljes napló.
6. Aláírás nélküli Telnyx-kérés elutasítása.
7. Hibás bérlő-JSON elutasítása felvételkor.

A `test_e2e_text.py` „szkriptelt LLM” tesztje valójában közvetlenül hívja a `run_tool`-t, a pipeline-t nem érinti. A `test_pipeline.py` pedig rögtön lezárja a kapcsolatot, tehát beszélgetés egyik tesztben sincs.

## 9. Javasolt sorrend

1. **Megszólaljon és köszönjön:** H-01, H-06, H-02, H-08. Ezek kis módosítások, és nélkülük nincs értelme élő próbának.
2. **Első élő próbahívás** saját telefonról. Itt dől el a kodek, a `CallSid` = `call_control_id` feltevés és az, hogy mit tesz a stream átkapcsoláskor.
3. **Hibautak és átkapcsolás:** H-03, H-04, H-14, H-15, H-16 együtt, mert ugyanazt a részt érintik.
4. **Rendelés biztonsága:** H-05, H-13, H-17.
5. **Védelem és adatkezelés:** H-07, H-11, H-12, H-21, H-22. A nyilvános cím élesítése előtt kötelező.
6. **STT/TTS mérés**, valódi telefonos hanggal (előtte H-30).
7. A többi pont a pilot alatt.

## 10. Ami jó

- Rövid, jól tagolt modulok, a függőségek kívülről adhatók be, ezért a szimulációt a kód átírása nélkül el lehetett készíteni.
- A kimenő webhookok HMAC-aláírása időbélyeggel helyes, a példa fogadóoldal pedig állandó idejű összehasonlítást használ.
- Az SQL mindenhol paraméterezett, a séma ismételten lefuttatható.
- Az app és az adatbázis nincs közvetlenül kitéve az internetre.
- A README őszintén felsorolja a még nem kipróbált részeket.

## Források

- [Telnyx: TeXML Stream](https://developers.telnyx.com/docs/voice/programmable-voice/texml-verbs/stream)
- [Telnyx: Transfer call](https://developers.telnyx.com/api-reference/call-commands/transfer-call)
- [Pipecat: Telnyx WebSocket](https://docs.pipecat.ai/pipecat/telephony/telnyx-websockets)
- [Deepgram: Nova-3 magyar támogatás](https://deepgram.com/learn/deepgram-expands-nova-3-with-11-new-languages-across-europe-and-asia)
