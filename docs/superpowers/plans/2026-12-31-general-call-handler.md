# Általános AI hívásokezelő – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Végrehajtás:** native (subagent nélkül), a feladatok után a kontextus tömörítése (lásd a Végrehajtási szabályok szekciót).

**Goal:** Multi-tenant telefonos hívásokezelő, ami Telnyx hívást fogad, Pipecat pipeline-nal (STT → LLM → TTS) beszélget magyarul, és a tool-okat az alkalmazások HTTP webhookjain hívja.

**Architecture:** FastAPI szerver: Telnyx TeXML/webhook fogadja a hívást, a hívott szám alapján tenantot választ, és WebSocketen kapja a hangfolyamot, amire Pipecat pipeline fut. A tenantok és a hívásnapló PostgreSQL-ben vannak, a tool-hívások aláírt HTTP POST-ok. A szolgáltatók (STT/TTS/LLM) adapter-factory mögött cserélhetők.

**Tech Stack:** Python 3.12, uv, FastAPI/uvicorn, Pipecat (Telnyx serializer), httpx, pydantic, PostgreSQL 16 (`psycopg` 3 + `psycopg_pool`, aszinkron), pytest + pytest-asyncio, respx, Docker.

**Spec:** `docs/superpowers/specs/2026-12-31-general-call-handler-design.md` (a pizza repóban; az új repóba `docs/superpowers/` alá másolandó az 1. feladatban).

## Global Constraints

- Nyelv: Python; Pipecat keretrendszer; külön új repó `/Users/attek/ai/call-handler`.
- Üzemeltetés: Docker, saját EU szerver.
- LLM alap: Claude, cserélhető; STT/TTS cserélhető konfigurációból.
- Tenant = telefonszám + rendszerprompt + nyelv/hang + STT/TTS/LLM választás + tool-lista (név, leírás, JSON-séma, webhook URL) + titkos kulcs + átirányítási szám.
- Tool-hívás: HTTP POST webhook, aláírással; időkorlát alapból 5 s, egy újrapróbálás.
- Beépített tool-ok: átadás emberi munkatársnak, hívás befejezése.
- Hanganyag nem tárolódik; átirat és tool-hívások 30 napig.
- Hiba esetén bocsánatkérő mondat, majd átkapcsolás az átirányítási számra; ha nem veszi fel, a hívás lezárul, és naplózott.
- Cél késleltetés: tipikusan 1,5 s a válasz kezdetéig; a mag nem hoz üzleti döntést (nem számol árat).
- Hívásnapló: átirat, tool-hívások, időzítések (STT/LLM/TTS), költségbecslés, hibák.
- Adattár: PostgreSQL (nem SQLite).
- Pilot méret: 1 tenant, kb. 5 párhuzamos hívás, egy szerver.

## Review Focus

1. Ismeretlen hívott szám érkezik: a hívó udvarias elutasítást kap, nincs kivétel (Task 6 teszt).
2. A webhook lassú vagy 5xx-et ad: a modell hibaüzenetet kap, a beszélgetés nem szakad meg (Task 3 teszt).
3. A webhook válasza nem érvényes JSON vagy hatalmas: a mag levágja/hibaként kezeli (Task 3 teszt).
4. Két párhuzamos hívás két tenanton: adatok nem keverednek (Task 7 teszt).
5. A hívó közben letesz: a pipeline és az erőforrások leállnak, a napló lezárul (Task 6 teszt).

---

### Task 1: Projektváz és konfiguráció

**Files:**
- Create: `/Users/attek/ai/call-handler/docker-compose.dev.yml`, `src/callhandler/db.py`, `src/callhandler/schema.sql`, `tests/conftest.py`, `/Users/attek/ai/call-handler/pyproject.toml`, `src/callhandler/__init__.py`, `src/callhandler/settings.py`, `tests/test_settings.py`, `.gitignore`, `.env.example`, `docs/superpowers/specs/` (spec másolat), `docs/superpowers/plans/` (plan másolat)
- Test: `tests/test_settings.py`

**Interfaces:**
- Produces: `settings.Settings` (pydantic-settings): `database_url: str` (pl. `postgresql://callhandler:...@db:5432/callhandler`), `public_base_url: str`, `telnyx_api_key: str`, `webhook_timeout_s: float = 5.0`, `log_retention_days: int = 30`; `get_settings() -> Settings`.

- [ ] **Step 1:** `git init`, `uv init --package`, függőségek: fastapi, uvicorn, pipecat-ai (extras a Telnyx-szel, a kiválasztott STT/TTS/LLM szolgáltatókhoz), httpx, pydantic-settings, `psycopg[binary]`, `psycopg_pool`; dev: pytest, pytest-asyncio, respx. Dev adatbázis: `docker-compose.dev.yml` egy `postgres:16` konténerrel; a tesztek a `TEST_DATABASE_URL`-t használják.
- [ ] **Step 1b:** `src/callhandler/db.py`: `async create_pool(url: str) -> AsyncConnectionPool`, `async apply_schema(pool) -> None` (idempotens `schema.sql`, `CREATE TABLE IF NOT EXISTS`), és `tests/conftest.py` `db_pool` fixture (minden teszthez külön séma, utána törlés). Teszt `test_apply_schema_is_idempotent`.
- [ ] **Step 2: Failing test** `test_defaults`: `Settings(public_base_url="https://x", telnyx_api_key="k")` → `webhook_timeout_s == 5.0`, `log_retention_days == 30`.
- [ ] **Step 3:** Run `uv run pytest tests/test_settings.py -v`, FAIL várt.
- [ ] **Step 4:** Implement `Settings` és `get_settings()`.
- [ ] **Step 5:** Run, PASS. Commit `chore: project scaffold`.

### Task 2: Tenant modell és adattár

**Files:**
- Create: `src/callhandler/tenants.py`, `tests/test_tenants.py`

**Interfaces:**
- Produces: `ToolSpec(name: str, description: str, parameters: dict, webhook_url: str)`; `Tenant(id: str, phone_number: str, system_prompt: str, language: str, stt: str, tts: str, tts_voice: str, llm: str, tools: list[ToolSpec], webhook_secret: str, transfer_number: str)` (pydantic); `TenantStore(pool: AsyncConnectionPool)` aszinkron metódusokkal `async upsert(t: Tenant) -> None`, `async get_by_number(number: str) -> Tenant | None`, `async list() -> list[Tenant]`; telefonszám E.164-re normalizálva.

- [ ] **Step 1: Failing tests:** `test_upsert_and_lookup_by_number` (felvétel után `get_by_number("+3612345678")` visszaadja), `test_lookup_unknown_returns_none`, `test_number_normalization` (szóközök/`00` előtag ugyanarra a tenantra oldódnak).
- [ ] **Step 2:** Run, FAIL.
- [ ] **Step 3:** Implement Postgres táblával (`tenants`: `id text primary key`, `phone_number text unique`, `config jsonb`); a tesztek a `db_pool` fixture-t használják.
- [ ] **Step 4:** Run, PASS. Commit `feat: tenant store`.

### Task 3: Webhook tool kliens

**Files:**
- Create: `src/callhandler/webhook.py`, `tests/test_webhook.py`

**Interfaces:**
- Consumes: `Tenant`, `ToolSpec` (Task 2), `Settings.webhook_timeout_s`.
- Produces: `async call_tool(tenant: Tenant, tool: ToolSpec, call_id: str, arguments: dict, client: httpx.AsyncClient) -> ToolResult`; `ToolResult(ok: bool, data: dict | None, error: str | None)`; `sign(secret: str, timestamp: str, body: bytes) -> str` (HMAC-SHA256 hex). Fejlécek: `X-Signature`, `X-Timestamp`. Törzs: `{"tenant_id","call_id","tool","arguments"}`.

- [ ] **Step 1: Failing tests (respx):** `test_success_returns_json_data`; `test_signature_header_matches_sign()`; `test_timeout_retries_once_then_error` (két kísérlet, `ok=False`); `test_5xx_retries_once`; `test_invalid_json_is_error`; `test_oversized_response_is_error` (>64 KB válasz → `ok=False`).
- [ ] **Step 2:** Run, FAIL.
- [ ] **Step 3:** Implement `call_tool` és `sign`; a hiba nem dob kivételt, hanem `ToolResult(ok=False, error=...)`-t ad.
- [ ] **Step 4:** Run, PASS. Commit `feat: signed webhook tool client`.

### Task 4: Tool-rendszer (tenant tool-ok + beépítettek)

**Files:**
- Create: `src/callhandler/tools.py`, `tests/test_tools.py`

**Interfaces:**
- Consumes: Task 2, Task 3.
- Produces: `build_tool_definitions(tenant: Tenant) -> list[dict]` (LLM-kompatibilis függvénysémák, benne a beépített `transfer_to_human` és `end_call`; név-ütközés hibát dob); `async dispatch(tenant, call_ctx: CallContext, name: str, arguments: dict) -> ToolResult` — beépített tool-ok a `call_ctx.transfer()` / `call_ctx.hangup()` callbackeket hívják, a többi `call_tool`-t. `CallContext(call_id: str, transfer: Callable[[], Awaitable[bool]], hangup: Callable[[], Awaitable[None]], client: httpx.AsyncClient)`.

- [ ] **Step 1: Failing tests:** `test_builtin_tools_always_present`; `test_name_collision_raises`; `test_dispatch_routes_custom_tool_to_webhook`; `test_dispatch_transfer_calls_callback`; `test_unknown_tool_returns_error_result`.
- [ ] **Step 2:** Run, FAIL. **Step 3:** Implement. **Step 4:** PASS. Commit `feat: tool registry`.

### Task 5: Hívásnapló és megőrzés

**Files:**
- Create: `src/callhandler/calllog.py`, `tests/test_calllog.py`

**Interfaces:**
- Produces: `CallLog(pool: AsyncConnectionPool)` aszinkron metódusokkal `start(call_id, tenant_id, from_number)`, `add_turn(call_id, role: str, text: str)`, `add_tool_call(call_id, name, args, ok, duration_ms)`, `add_timing(call_id, stage: str, ms: int)`, `add_error(call_id, message)`, `end(call_id, reason: str)` (mind `-> None`), `get(call_id) -> dict`, `purge_older_than(days: int) -> int`. Táblák: `calls`, `call_events` (jsonb adat), a sémát a `db.apply_schema` hozza létre. Hanganyag nem tárolódik.

- [ ] **Step 1: Failing tests:** `test_turns_and_tool_calls_roundtrip`; `test_purge_removes_only_old_calls` (a 31 napos törlődik, a 29 napos marad).
- [ ] **Step 2–4:** Run FAIL, implement, PASS. Commit `feat: call log with retention`.

### Task 6: Szolgáltató-adapterek és pipeline

**Files:**
- Create: `src/callhandler/providers.py`, `src/callhandler/pipeline.py`, `tests/test_providers.py`, `tests/test_pipeline.py`

**Interfaces:**
- Consumes: Task 2, 4, 5.
- Produces: `make_stt(name: str, language: str) -> FrameProcessor`, `make_tts(name: str, voice: str, language: str) -> FrameProcessor`, `make_llm(name: str) -> LLMService` — ismeretlen névre `UnknownProviderError`; regiszter, amibe új szolgáltató egy sorral vehető fel. `async run_call(websocket, tenant: Tenant, call_id: str, deps: CallDeps) -> None` — Pipecat pipeline (Telnyx serializer → STT → LLM+tools → TTS → szerializer), időzítés-mérés a naplóba, tool-hívások `dispatch`-en át, a hívó letevésekor a pipeline leáll és a napló lezárul.

- [ ] **Step 1: Failing tests:** `test_unknown_provider_raises`; `test_registry_resolves_configured_names`; `test_run_call_ends_log_when_socket_closes` (fake websocket és fake szolgáltató-adapterek, a pipeline lefut, a napló `end` okkal lezárul).
- [ ] **Step 2:** Run, FAIL.
- [ ] **Step 3:** Implement. Az LLM rendszerprompt a tenanté, a tool-ok `build_tool_definitions`-ból. Pipecat/Telnyx API részleteit a telepített verzió dokumentációjából ellenőrizd; a közbevágás (interruption) legyen bekapcsolva.
- [ ] **Step 4:** Run, PASS. Commit `feat: provider adapters and call pipeline`.

### Task 7: HTTP szerver, Telnyx bejövő hívás, hibaút

**Files:**
- Create: `src/callhandler/app.py`, `src/callhandler/telnyx.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: Task 1, 2, 5, 6.
- Produces: `create_app(settings, tenants: TenantStore, calllog: CallLog, run_call=run_call) -> FastAPI`; `POST /telnyx/voice` (TeXML válasz: `<Connect><Stream url="wss://{public_base_url}/telnyx/stream/{call_id}"/></Connect>`, ismeretlen szám esetén `<Say>` bocsánatkérés + `<Hangup/>`); `WS /telnyx/stream/{call_id}`; `GET /healthz`. `telnyx.transfer(call_control_id: str, to: str) -> bool` a Telnyx API-n át. Hibaút: a pipeline kivételére a hívó bocsánatkérést kap, `transfer` próbálkozik, a hiba naplózott.

- [ ] **Step 1: Failing tests (FastAPI TestClient, `run_call` kicserélve fake-re):** `test_voice_webhook_returns_stream_twiml_for_known_number`; `test_voice_webhook_unknown_number_says_sorry_and_hangs_up`; `test_stream_dispatches_to_correct_tenant` (két tenant, két hívás, a fake `run_call` a megfelelő tenantot kapja); `test_pipeline_exception_triggers_transfer_and_logs_error`; `test_healthz`.
- [ ] **Step 2:** Run, FAIL. **Step 3:** Implement. **Step 4:** PASS. Commit `feat: telnyx call entrypoints`.

### Task 8: CLI és példa tenant (stub alkalmazás)

**Files:**
- Create: `src/callhandler/cli.py`, `examples/stub_app/server.py`, `examples/tenant.example.json`, `tests/test_e2e_text.py`

**Interfaces:**
- Produces: `callhandler tenants add <file.json>`, `callhandler tenants list`, `callhandler serve`, `callhandler purge-logs`; a stub szerver egy `lookup_menu` és egy `place_order` tool webhookot ad aláírás-ellenőrzéssel.
- Consumes: minden korábbi feladat.

- [ ] **Step 1: Failing test** `test_e2e_text_mode_tool_roundtrip`: szöveges (hang nélküli) harness, amiben egy szkriptelt LLM kéri a `place_order` tool-t a stub szerveren; a napló tartalmazza a tool-hívást és az átiratot.
- [ ] **Step 2–4:** FAIL, implement (a stub használja `sign` ellenőrzést), PASS. Commit `feat: cli and stub tenant app`.

### Task 9: STT/TTS spike (magyar)

**Files:**
- Create: `scripts/stt_tts_spike.py`, `docs/stt-tts-comparison.md`

**Interfaces:**
- Consumes: `providers.make_stt/make_tts`.

- [ ] **Step 1:** A szkript egy rögzített mondatlistát (címek, mennyiségek, tételek, számok magyarul) futtat át a jelölt STT-ken (Deepgram, Google, Azure) és TTS-eken (ElevenLabs, Azure, Google), kiírja az átiratot, a hibaarányt és a késleltetést, a TTS kimeneteket fájlba menti meghallgatásra.
- [ ] **Step 2:** Futtasd élesben, a megrendelő is hallgassa meg; az eredményt és az alapértelmezett választást írd a `docs/stt-tts-comparison.md`-be. Commit `docs: stt/tts comparison`. (Kapu: az alapértelmezett szolgáltató itt dől el.)

### Task 10: Docker, üzembe helyezés, Telnyx beállítás

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `docs/deploy.md`

- [ ] **Step 1:** Dockerfile (python:3.12-slim, uv), compose (a szolgáltatás és `postgres:16` kötettel, `.env`, a szolgáltatás a `db` healthcheck után indul, séma automatikusan alkalmazva induláskor), napi mentés (`pg_dump`) leírása a `docs/deploy.md`-ben, healthcheck a `/healthz`-re.
- [ ] **Step 2:** `docker compose up -d` után `curl localhost:8000/healthz` → `ok`.
- [ ] **Step 3:** `docs/deploy.md`: VPS beállítás (EU), TLS (reverse proxy), Telnyx szám vásárlás, TeXML alkalmazás `https://<host>/telnyx/voice`-ra, a pizzéria meglévő számának átirányítása a Telnyx számra, első teszthívás ellenőrzőlistája.
- [ ] **Step 4:** Commit `chore: docker and deploy docs`.

---

## Self-Review

- Spec lefedés: tenantok (T2), webhook tool (T3–4), beépített tool-ok (T4), napló + 30 nap (T5), cserélhető szolgáltatók és közbevágás (T6), Telnyx be/ki + hibaút + átadás (T7), CLI/stub tenant (T8), STT/TTS spike (T9), Docker/EU (T10).
- Nyitott pont a builder számára: a Telnyx TeXML/Call Control és a Pipecat-szerializer pontos API-ja a telepített verzióból ellenőrizendő.

## Végrehajtási szabályok

- Végrehajtás: native, `superpowers:executing-plans`, subagent nélkül.
- Minden feladat végén: tesztek zöldek, commit, a haladás rögzítése a `docs/progress.md`-ben (kész feladatok, interfészek eltérései, nyitott pontok), majd **kontextus-tömörítés (`/compact`)** a következő feladat előtt, hogy a következő feladat a plan és a progress fájl alapján induljon.
- Az adatbázis tesztekhez a dev Postgres fut (`docker compose -f docker-compose.dev.yml up -d`).
