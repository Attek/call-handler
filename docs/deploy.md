# Üzembe helyezés

## 1. VPS (EU)
- Egy EU-s VPS (pl. Hetzner/Contabo, 2 vCPU / 4 GB elég pilotnak), Ubuntu LTS, Docker + compose plugin.
- Tűzfal: csak 22, 80, 443 nyitva. Az app a `127.0.0.1:8000`-en figyel, kívülről csak a reverse proxyn át érhető el.

## 2. Konfiguráció
```bash
git clone <repo> && cd call-handler
cp .env.example .env   # töltsd ki: POSTGRES_PASSWORD, PUBLIC_BASE_URL, API kulcsok
docker compose up -d --build
curl localhost:8000/healthz   # {"status":"ok"}
```
A séma induláskor automatikusan alkalmazódik (idempotens).

## 3. TLS (reverse proxy)
A Telnyx csak `https`/`wss` címet fogad. Példa Caddy-vel (`/etc/caddy/Caddyfile`), a WebSocket automatikusan átmegy:
```
calls.example.com {
    reverse_proxy 127.0.0.1:8000
}
```
A `PUBLIC_BASE_URL` legyen `https://calls.example.com`.

## 4. Tenant felvétele
```bash
docker compose exec app callhandler tenants add --help
docker compose exec app callhandler tenants list
```
Lásd `examples/` a tenant-konfigurációhoz és a stub appot.

## 5. Telnyx
1. Telnyx fiókban magyar (vagy EU) telefonszám vásárlása.
2. TeXML alkalmazás létrehozása: Voice URL = `https://<host>/telnyx/voice` (POST), a számot rendeld hozzá.
3. API kulcs a `.env`-be (`TELNYX_API_KEY`), majd `docker compose up -d`.
4. A pizzéria meglévő számának átirányítása (feltétel nélküli hívásátirányítás a szolgáltatónál) a Telnyx számra. Pilotnál érdemes először csak a saját mobilról hívni a Telnyx számot.

## 6. Mentés és naplók
Napi `pg_dump` (cron, pl. 03:00):
```
0 3 * * * cd /opt/call-handler && docker compose exec -T db pg_dump -U callhandler callhandler | gzip > backups/callhandler-$(date +\%F).sql.gz && find backups -mtime +14 -delete
```
Visszaállítás: `gunzip -c backups/X.sql.gz | docker compose exec -T db psql -U callhandler callhandler`.

A 30 napnál régebbi híváslogok törlése napi cronnal:
```
30 3 * * * cd /opt/call-handler && docker compose exec -T app callhandler purge-logs
```
Hang nem kerül tárolásra.

## 7. Első teszthívás ellenőrzőlistája
- [ ] `/healthz` elérhető a publikus https címen
- [ ] Tenant felvéve, a stub/valódi webhook elérhető a szerverről
- [ ] Hívás a Telnyx számra: az asszisztens köszön magyarul
- [ ] Rendelés/adatfelvétel tool hívás megjelenik a tenant webhookján (aláírás ellenőrizve)
- [ ] Közbevágás működik (beszélj rá az asszisztensre)
- [ ] Munkatársra kapcsolás működik (ellenőrizd a `CallSid` = `call_control_id` feltevést!)
- [ ] Hívás utáni napló (átirat, tool hívások) olvasható az adatbázisban
- [ ] Késleltetés kb. 1,5 s alatt marad
- [ ] Hibaút: állítsd le a tenant webhookot, a hívó átadást kap
