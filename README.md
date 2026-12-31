# call-handler

Általános, többbérlős (multi-tenant) AI telefonos híváskezelő backend. A bejövő hívást a Telnyx WebSocket média-streamen keresztül fogadja, a hangot szöveggé alakítja (STT), egy LLM értelmezi és válaszol, a választ hanggá alakítja (TTS), és a hívónak visszajátssza. Az üzleti műveleteket (pl. étlap lekérdezés, rendelés leadás) a bérlő (tenant) saját alkalmazása végzi HTTP webhookokon keresztül. Az első bérlő a pizzéria rendelésfelvétel.

Technológia: Python 3.12, [Pipecat](https://github.com/pipecat-ai/pipecat), FastAPI/uvicorn, PostgreSQL, Docker.

## Működés

```
Hívó ──PSTN──▶ Telnyx szám ──TeXML webhook──▶ POST /telnyx/voice
                    │                              │ (bérlő keresése a hívott szám alapján,
                    │                              │  hívás naplózása, <Connect><Stream> válasz)
                    └──WebSocket média-stream──▶ /telnyx/stream/{CallSid}
                                                   │
                       Telnyx serializer (PCMU 8 kHz)
                                                   ▼
                   STT ─▶ felhasználói aggregátor ─▶ LLM ─▶ TTS ─▶ Telnyx (hang vissza)
                                                   │
                                     tool call ◀───┘
                                        │
              beépített: transfer_to_human, end_call
              bérlői:    HTTP POST + HMAC aláírás ─▶ a bérlő alkalmazása
```

### Egy hívás lépései

1. A Telnyx a bejövő hívásnál `POST /telnyx/voice`-t hív (TeXML, form mezők: `To`, `From`, `CallSid`).
2. A szolgáltatás a `To` szám alapján (normalizálva) megkeresi a bérlőt. Ha nincs ilyen, magyarul bocsánatot kér és bontja a hívást.
3. A hívás bekerül a `calls` táblába, a válasz egy `<Connect><Stream>` TeXML, amely a `wss://<PUBLIC_BASE_URL host>/telnyx/stream/{CallSid}` címre irányítja a hangot.
4. A WebSocketen elindul a Pipecat pipeline (`transport.input → STT → user aggregator → LLM → TTS → transport.output → assistant aggregator`), a bérlő saját STT/TTS/LLM beállításaival és rendszerpromptjával.
5. Az LLM függvényhívásai (tool call) a `tools.py`-ban kerülnek kiosztásra:
   - `transfer_to_human`: a Telnyx API-n át átkapcsolja a hívót a bérlő `transfer_number`-ére,
   - `end_call`: befejezi a hívást,
   - bérlői tool: aláírt HTTP POST a tool `webhook_url`-jére (lásd lent).
6. A hívás végén a `calls.ended_at` és `end_reason` kitöltődik.
7. Pipeline hiba esetén a rendszer megpróbálja a hívót a `transfer_number`-re kapcsolni, és naplózza a hibát. Ha az átkapcsolás sem sikerül, ezt is naplózza (`caller not transferred`).

### Webhook (bérlői tool) szerződés

`POST <webhook_url>`, JSON törzs:

```json
{"tenant_id": "pizza", "call_id": "...", "tool": "place_order", "arguments": {"items": ["margherita"]}}
```

Fejlécek: `X-Timestamp` (unix másodperc) és `X-Signature` = `HMAC-SHA256(webhook_secret, "<timestamp>.<nyers törzs>")` hexben. A fogadó oldalnak ellenőriznie kell az aláírást és az időbélyeg frissességét (a példában ±300 s).

Válasz: 2xx és JSON **objektum**; ezt kapja meg az LLM tool-eredményként. Szabályok:
- 5xx vagy hálózati hiba: egyszer újrapróbálja (összesen 2 kísérlet),
- 4xx: nincs újrapróbálás, hibát kap az LLM,
- 64 KiB-nál nagyobb vagy nem JSON-objektum válasz hibának számít,
- időkorlát: `WEBHOOK_TIMEOUT_S` (alap 5 s).

### Naplózás és adatvédelem

A rendszer **hangot nem tárol**. Naplózza: a hívás metaadatait (`calls`), a beszélgetés átiratát, a tool hívásokat, az időzítéseket (user→bot késleltetés) és a hibákat (`call_events`). A `purge-logs` parancs a `LOG_RETENTION_DAYS`-nál régebbi hívásokat törli. A rendszerpromptban érdemes jelezni a hívónak, hogy AI-val beszél és a hívás naplózott (lásd `examples/tenant.example.json`).

## Kódszerkezet

| Fájl | Szerep |
|---|---|
| `src/callhandler/app.py` | FastAPI app: `/healthz`, `/telnyx/voice`, `/telnyx/stream/{call_id}` |
| `src/callhandler/pipeline.py` | Pipecat pipeline egy híváshoz, tool-hívások és naplózás bekötése |
| `src/callhandler/providers.py` | STT/TTS/LLM szolgáltató regiszterek (új szolgáltató = egy sor) |
| `src/callhandler/tools.py` | tool definíciók, beépített tool-ok, dispatch |
| `src/callhandler/webhook.py` | aláírt webhook hívás újrapróbálással |
| `src/callhandler/tenants.py` | bérlő modell és tárolás (Postgres, JSONB) |
| `src/callhandler/calllog.py` | hívásnapló, retention |
| `src/callhandler/telnyx.py` | Telnyx REST (átkapcsolás) |
| `src/callhandler/settings.py` | környezeti változók (pydantic-settings) |
| `src/callhandler/db.py`, `schema.sql` | kapcsolatpool, séma (indításkor automatikusan létrejön) |
| `src/callhandler/cli.py` | `callhandler` parancs |
| `examples/` | bérlő JSON példa, stub bérlői alkalmazás |
| `scripts/stt_tts_spike.py` | STT/TTS összehasonlító mérőszkript |
| `docs/deploy.md` | éles telepítés (VPS, TLS, Telnyx, mentés) |

## Konfiguráció

### Környezeti változók (`.env`, minta: `.env.example`)

| Változó | Kötelező | Leírás |
|---|---|---|
| `DATABASE_URL` | igen | pl. `postgresql://callhandler:callhandler@localhost:5432/callhandler` (Docker Compose-ban automatikusan beállítva) |
| `PUBLIC_BASE_URL` | igen | a szolgáltatás nyilvános HTTPS címe, innen készül a `wss://` stream URL |
| `TELNYX_API_KEY` | igen | az átkapcsoláshoz és a hívás bontásához (üres érték esetén az átkapcsolás nem működik) |
| `WEBHOOK_TIMEOUT_S` | nem | webhook időkorlát, alap `5.0` |
| `LOG_RETENTION_DAYS` | nem | napló megőrzés, alap `30` |
| `POSTGRES_PASSWORD` | Compose-hoz | az adatbázis jelszava |
| `DEEPGRAM_API_KEY` | ha `stt=deepgram` | STT |
| `ELEVENLABS_API_KEY` | ha `tts=elevenlabs` | TTS (a hang a bérlő `tts_voice` mezője) |
| `AZURE_SPEECH_API_KEY`, `AZURE_SPEECH_REGION` | ha `tts=azure` | TTS |
| `ANTHROPIC_API_KEY` | ha `llm=claude` | LLM |
| `OPENAI_API_KEY` | ha `llm=openai` | LLM |

Szolgáltatói kulcsra csak akkor van szükség, ha valamelyik bérlő használja az adott szolgáltatót. Hiányzó kulcs a hívás elején hibát ad (átkapcsolási próbával).

### Bérlő (tenant) konfiguráció

A bérlőt JSON fájl írja le (példa: `examples/tenant.example.json`), minden mező kötelező:

| Mező | Leírás |
|---|---|
| `id` | egyedi azonosító |
| `phone_number` | a hívott Telnyx szám, E.164 (a rendszer normalizálja, pl. `0036...` → `+36...`) |
| `system_prompt` | az LLM rendszerpromptja |
| `language` | nyelvkód STT/TTS-hez (`hu`) |
| `stt` | `deepgram` |
| `tts` | `elevenlabs` vagy `azure` |
| `tts_voice` | a TTS hang azonosítója |
| `llm` | `claude` vagy `openai` |
| `webhook_secret` | HMAC titok a webhook aláíráshoz |
| `transfer_number` | átkapcsolási szám |
| `tools` | lista: `name`, `description`, `parameters` (JSON Schema), `webhook_url` |

A `transfer_to_human` és `end_call` nevek foglaltak. Új szolgáltató felvétele: egy sor az `STT_REGISTRY` / `TTS_REGISTRY` / `LLM_REGISTRY`-ben (`providers.py`).

### CLI

```bash
uv run callhandler tenants add examples/tenant.example.json   # bérlő létrehozása / frissítése (upsert)
uv run callhandler tenants list                               # bérlők listája
uv run callhandler serve [--host 0.0.0.0] [--port 8000]       # szerver indítása
uv run callhandler purge-logs                                 # régi naplók törlése
```

A séma minden parancs indulásakor automatikusan létrejön.

## Futtatás lokálisan

Előfeltétel: [uv](https://docs.astral.sh/uv/) és Docker.

```bash
uv sync                                                  # függőségek (a Python 3.12-t az uv hozza)
docker compose -f docker-compose.dev.yml up -d --wait    # fejlesztői Postgres, localhost:55432
cp .env.example .env
```

A `.env`-ben állítsd be (lokálisan a Compose nem adja a `DATABASE_URL`-t):

```
DATABASE_URL=postgresql://callhandler:callhandler@localhost:55432/callhandler_test
PUBLIC_BASE_URL=https://<tunnel-cím>
TELNYX_API_KEY=<kulcs>
```

valamint a választott szolgáltatók kulcsait. Ezután:

```bash
# 1) stub bérlői alkalmazás (étlap + rendelés, aláírás-ellenőrzéssel), külön terminálban
WEBHOOK_SECRET=change-me uv run python examples/stub_app/server.py     # http://localhost:9000

# 2) bérlő felvétele (előbb a JSON-ban állítsd be a phone_number, tts_voice értékeket)
uv run callhandler tenants add examples/tenant.example.json

# 3) szerver
uv run callhandler serve --port 8000
curl localhost:8000/healthz                              # {"status":"ok"}
```

Valódi hívás teszteléséhez a Telnyx-nek el kell érnie a gépedet: indíts HTTPS tunnelt (pl. `ngrok http 8000`), a címét add meg `PUBLIC_BASE_URL`-ként, a Telnyx TeXML alkalmazás voice URL-je pedig legyen `https://<cím>/telnyx/voice` (részletek: `docs/deploy.md`).

### Futtatás Dockerrel (éles jellegű)

```bash
cp .env.example .env      # töltsd ki, a POSTGRES_PASSWORD kötelező
docker compose up -d --build --wait
docker compose exec -T app callhandler tenants add /dev/stdin < examples/tenant.example.json
curl localhost:8000/healthz
```

Figyelem: a `docker-compose.yml` és a `docker-compose.dev.yml` azonos alapértelmezett projektnevet használ, ezért az egyik `down` parancsa a másik adatbázisát is leállíthatja. Az egyikhez használj `-p <név>` kapcsolót.

Éles telepítés (VPS, Caddy TLS, Telnyx beállítás, cron mentés, első tesztcsengetés ellenőrzőlista): `docs/deploy.md`.

## Tesztek

A tesztek valódi PostgreSQL-t használnak (mindegyik külön, eldobható sémában), a külső szolgáltatások (STT/TTS/LLM/Telnyx/webhook) fake-ek vagy `respx` mockok, ezért API kulcs és internet nem kell.

```bash
docker compose -f docker-compose.dev.yml up -d --wait   # tesztadatbázis (localhost:55432)
uv run pytest -q                                        # teljes suite (jelenleg 34 teszt)
uv run pytest tests/test_webhook.py -q                  # egy fájl
uv run pytest -k transfer -q                            # név szerint
```

Másik adatbázishoz: `TEST_DATABASE_URL=postgresql://user:pass@host:port/db uv run pytest`. A `pytest-asyncio` `auto` módban fut.

Lefedettség: bérlő tárolás és számnormalizálás, webhook aláírás/újrapróbálás/hibák, tool dispatch, hívásnapló és retention, szolgáltató regiszter, a FastAPI végpontok (TeXML válasz, ismeretlen szám, stream hibakezelés/átkapcsolás) és egy szöveges end-to-end tool-hívási forgatókönyv.

## STT/TTS mérés

A magyar nyelvi minőség és a késleltetés összehasonlításához: `scripts/stt_tts_spike.py` (kulcsok a környezetben; a szkript az `AZURE_SPEECH_KEY` nevet használja, a szolgáltatás `AZURE_SPEECH_API_KEY`-t). Eredmények helye: `docs/stt-tts-comparison.md`. A mérés valódi kulcsokkal még nem készült el.

## Ismert korlátok / nem ellenőrzött

- A Telnyx `CallSid` azonos a `call_control_id`-val: az átkapcsolás erre épít, az első éles hívásnál ellenőrizni kell (`docs/deploy.md` checklist).
- Hiba esetén a hívó nem kap hangos bocsánatkérést, csak átkapcsolási kísérlet történik.
- Élő Telnyx hívás, valódi szolgáltatói hívások és éles telepítés még nem lett kipróbálva.
- A webhook és a stream közötti bérlő-hozzárendelés memóriában él, ezért egyetlen app példánnyal működik.
