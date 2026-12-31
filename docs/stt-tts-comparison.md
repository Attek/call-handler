# Magyar STT/TTS összehasonlítás

**Állapot: mérés még NEM történt** (nem álltak rendelkezésre API-kulcsok, és a TTS kimeneteket a megrendelőnek kell meghallgatnia).

## Futtatás
```
export DEEPGRAM_API_KEY=... ELEVENLABS_API_KEY=... ELEVENLABS_VOICE_ID=...
export AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=westeurope
uv run python scripts/stt_tts_spike.py --out out/spike
```
A szkript 5 magyar mondatot (cím, mennyiség, tételek, telefonszám, összeg) szintetizál, a hangot visszaküldi az STT-knek, és kiír WER-t és késleltetést. A hiányzó kulcsú szolgáltatók kimaradnak. A Google (STT/TTS) még nincs a szkriptben, mert a `providers.py` sem támogatja.

Megjegyzés: a TTS→STT körút szintetikus hangot mér, nem valódi telefonos (8 kHz, zajos) beszédet. Élesítés előtt valódi hívásmintával is meg kell ismételni.

## Eredmények (kitöltendő)
| TTS | STT | WER | TTS ms | STT ms | Megjegyzés |
|---|---|---|---|---|---|
| | | | | | |

Hallgatás utáni TTS-értékelés (természetesség, számok/címek kiejtése): _kitöltendő_

## Alapértelmezett választás
Ideiglenes, mérés nélküli: **STT Deepgram, TTS ElevenLabs, LLM Claude** (a példa tenant és a `providers.py` regisztere ezt használja). Az Azure a regisztrált tartalék TTS. A végleges döntés a mérés után itt rögzítendő. Ez kapu a pilot előtt.
