# Általános AI hívásokezelő – terv

Megjegyzés: a kód külön új repóba kerül; ez a dokumentum ott is a `docs/superpowers/specs/` alá költözik.

## Cél és indok
Több alkalmazás (első: a pizzás telefonos rendelésfelvevő, lásd `2026-12-31-phone-order-assistant-design.md`) számára közös telefonos réteg. A réteg fogadja a hívást, élőben beszédfelismerést, LLM-et és beszédszintézist futtat, a beszélgetés eszközeit (tool) pedig az egyes alkalmazások adják HTTP webhookon. Így az alkalmazás nem tartalmaz telefonos/hangos logikát, és új ügyfél felvétele konfiguráció, nem fejlesztés.

Az indok: a kész, zárt szolgáltatók (pl. Viptel) nem adnak elég kontrollt az alkalmazáslogikához, és a platformos hangszolgáltatók (Vapi stb.) percdíja és függősége nem kívánatos. A saját réteg újrahasznosítható több projektben.

## Célok
- Bejövő hívás fogadása Telnyx számon, élő kétirányú hangfolyam (WebSocket).
- Folyamatos beszélgetés magyarul: streaming STT, LLM tool-hívásokkal, streaming TTS, közbevágás (barge-in) kezelése.
- Multi-tenant: egy tenant = egy telefonszám + rendszerprompt + hang/nyelv beállítás + tool-lista + webhook URL.
- Az alkalmazás tooljait HTTP webhookon hívja a mag, az alkalmazás válaszol JSON-nal. A mag nem ismeri az alkalmazás logikáját.
- STT, TTS és LLM szolgáltató cserélhető konfigurációból (adapterek), alap LLM: Claude.
- Átadás emberi munkatársnak (hívásátirányítás) és hívás befejezése tool-ként.
- Hívásnapló: átirat, tool-hívások, időzítések, költségadatok, hibák.
- Egy Docker-es üzembe helyezés saját EU szerveren.

## Nem célok (első verzió)
- Kimenő hívások, kampányok.
- Admin felület tenantok kezelésére (első körben fájl/DB konfig és CLI).
- Saját beszédfelismerő vagy hangmodell.
- Alkalmazásspecifikus logika (étlap, árak, rendelés): ez az alkalmazás backendje.
- MCP és plugin alapú tool-csatlakozás (később bővíthető).

## Anti-célok (akkor is kudarc, ha működik)
- A mag az alkalmazás üzleti döntéseit hozza meg (árat számol, rendelést erősít meg a modell helyett a backend).
- Tartós, nem jelezett némaság vagy kilógó hívás: ha a hang- vagy webhook-oldal elromlik, a hívó informálva legyen, vagy átkerüljön emberhez.
- A hívó 1,5 s-nál tovább hallgat a válasz nélkül tipikus esetben.
- A tenantok adatai keverednek.

## Megközelítések
| | Hogyan | Előny | Hátrány |
|---|---|---|---|
| A | Platform (Telnyx AI Assistants, Vapi), mi csak a tool-webhookokat írjuk | Leggyorsabb, legkevesebb üzemeltetés | Percdíj, platformfüggés, kevesebb kontroll |
| **B (választott)** | Telnyx WebSocket stream, Pipecat pipeline (STT, LLM, TTS), saját tenant- és webhookréteg | Teljes kontroll, olcsóbb percdíj, cserélhető szolgáltatók | Több fejlesztés és üzemeltetés, késleltetés finomhangolása |
| C | Saját hangcsővezeték keretrendszer nélkül | Maximális kontroll | Sok munka a közbevágás és időzítés kezelésére |

A B-t választotta a megrendelő, mert hosszabb távon több projektet szolgál ki, és a hangréteget saját kezében akarja tartani. A Pipecat elviszi a közbevágás és a hangfolyam kezelésének nehezét.

## Döntések (a megrendelő döntései)
- Keretrendszer: Pipecat, nyelv: Python.
- Üzemeltetés: saját VPS/szerver az EU-ban, Docker.
- LLM: cserélhető, alap Claude.
- STT/TTS: több szolgáltató kipróbálása, cserélhető. Az első feladat az élő magyar minőségi összehasonlítás.
- Tenant-csatlakozás: HTTP webhook, az alkalmazás saját API-t ad, a mag hívja.
- Külön új repó.
- Az első telepítés pilot: egy pizzéria, a meglévő szám Telnyx számra átirányítva.

## Architektúra
```
Hívó → PSTN → Telnyx szám → (WebSocket media stream) → Hívásokezelő (Pipecat)
  hang → STT → szöveg → LLM (tool-hívások) → szöveg → TTS → hang → Telnyx → hívó
                              ↓ tool
                  HTTP webhook az alkalmazás backendjére
```
- **Bejövő hívás kezelése:** a Telnyx webhook jelzi a hívást, a mag a hívott szám alapján kikeresi a tenantot, és elindít egy Pipecat pipeline-t a hívás hangfolyamára.
- **Tenant-konfiguráció:** hívott szám, rendszerprompt, nyelv/hang, STT/TTS/LLM választás, tool-lista (név, leírás, JSON-séma, webhook URL), titkos kulcs a webhook aláírásához, átirányítási szám.
- **Tool-hívás:** a mag POST-ot küld a webhookra (tenant azonosító, hívásazonosító, tool neve, paraméterek, aláírás). Az alkalmazás JSON-nal válaszol, amit a modell felhasznál. Időkorlát és egyszeri újrapróbálás van, hiba esetén a modell udvarias hibaüzenetet kap.
- **Beépített tool-ok:** átadás emberi munkatársnak, hívás befejezése.
- **Adattár:** tenantok és hívásnapló (PostgreSQL, a megrendelő döntése).
- **Megfigyelhetőség:** strukturált naplók, hívásonkénti időzítés (STT, LLM, TTS késleltetés) és költségbecslés.

## Korlátok
- Magyar nyelv minősége az STT/TTS szolgáltatótól függ, élő teszt kell.
- Telnyx magyar bejövő percdíj és a +36 szám regisztrációs feltételei még ellenőrizendők. A pilot a pizzéria meglévő számának átirányításával indul.
- Cél késleltetés a hívó mondatának vége és a válasz kezdete között: tipikusan 1,5 s alatt.

## Tervezői döntések (nem a megrendelő döntései, a felülvizsgálat alapján; javíthatók)
- **Pizza mint első tenant:** a pizzás alkalmazás a webhook-API-n keresztül csatlakozik. A pizza backend webhookjai a pizza projekt részei, ebben a projektben csak egy példa tenant (stub webhook-szerver) készül, ami a teljes utat teszteli. A pizza spec "A megközelítés" hangplatform-választását (ElevenLabs/Vapi) ez a terv váltja: a hang itt saját pipeline.
- **STT/TTS összehasonlítás:** az első feladat egy rövid spike, élő magyar hívásokkal (rendeléses mondatok, címek, számok). Jelöltek: Deepgram, Google, Azure STT; ElevenLabs, Azure, Google TTS. A kapu: címek és mennyiségek helyes felismerése, természetes hang. A fő felépítés az adapterekkel párhuzamosan készülhet, de az alapértelmezett szolgáltatót a spike dönti el.
- **Hiba- és átadási út:** hang- vagy webhook-hiba esetén a hívó egy bocsánatkérő mondatot hall, majd a rendszer az átirányítási számra kapcsol (Telnyx transfer). Ha az nem veszi fel, a hívó tájékoztatást kap, és a hívás lezárul. A hívás ténye és időpontja naplózott, hogy visszahívható legyen.
- **Adatkezelés:** hanganyag nem kerül tárolásra. Átirat és tool-hívások 30 napig tárolódnak (a pizza specifikációval egyezően). A hívó tájékoztatása (felvétel, AI) a tenant rendszerpromptjának része (köszöntő mondat).
- **Tool-hívás időzítés:** webhook időkorlát alapból 5 s, egy újrapróbálás. Lassú toolnál a modell rövid kitöltő mondatot mond ("egy pillanat"), a hangfolyam közben nem blokkolódik.
- **Méretezés:** pilot: 1 tenant, legfeljebb kb. 5 párhuzamos hívás, egyetlen szerver. A tervezés tizes nagyságrendű tenantig és tucatnyi párhuzamos hívásig nem igényel átalakítást.

## A builderre bízva
Projektszerkezet, a webhook aláírási séma részletei, naplózási formátum, teszt-stratégia (beleértve a szimulált hívás tesztet hang nélkül), CI.

## Következő lépés
Jóváhagyás után implementációs terv (superpowers:writing-plans).
