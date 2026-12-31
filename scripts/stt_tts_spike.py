"""Magyar STT/TTS spike: TTS kimenetek mentése, majd STT átirat + WER + késleltetés.

Használat: uv run python scripts/stt_tts_spike.py [--out out/spike]
Kulcsok (env): DEEPGRAM_API_KEY, ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID,
AZURE_SPEECH_KEY, AZURE_SPEECH_REGION. Amelyik hiányzik, kimarad.
A kimeneti fájlokat (mp3) meg kell hallgatni.
"""
import argparse
import os
import re
import time
from pathlib import Path

import httpx

SENTENCES = [
    "Szeretnék rendelni két nagy sonkás pizzát.",
    "A címem Budapest, Petőfi Sándor utca tizenhárom, harmadik emelet nyolcas ajtó.",
    "Egy családi Hawaii, egy kicsi margaréta extra sajttal, és három kólát kérek.",
    "A telefonszámom nulla hat húsz háromszázkilencvenkettő negyvenöt tizenhét.",
    "Az összeg négyezer-nyolcszázötven forint, a kiszállítás körülbelül negyven perc.",
]


def wer(ref: str, hyp: str) -> float:
    norm = lambda s: re.sub(r"[^\w\s]", "", s.lower()).split()
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i, rw in enumerate(r, 1):
        prev, d[0] = d[0], i
        for j, hw in enumerate(h, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (rw != hw))
    return d[len(h)] / max(len(r), 1)


def tts_elevenlabs(text: str) -> bytes | None:
    key, voice = os.environ.get("ELEVENLABS_API_KEY"), os.environ.get("ELEVENLABS_VOICE_ID")
    if not (key and voice):
        return None
    r = httpx.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
        headers={"xi-api-key": key},
        json={"text": text, "model_id": "eleven_multilingual_v2"},
        timeout=30,
    )
    r.raise_for_status()
    return r.content


def tts_azure(text: str) -> bytes | None:
    key, region = os.environ.get("AZURE_SPEECH_KEY"), os.environ.get("AZURE_SPEECH_REGION")
    if not (key and region):
        return None
    ssml = (
        "<speak version='1.0' xml:lang='hu-HU'><voice name='hu-HU-NoemiNeural'>"
        f"{text}</voice></speak>"
    )
    r = httpx.post(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
        headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "audio-16khz-128kbitrate-mono-mp3",
        },
        content=ssml.encode(),
        timeout=30,
    )
    r.raise_for_status()
    return r.content


def stt_deepgram(audio: bytes) -> str | None:
    key = os.environ.get("DEEPGRAM_API_KEY")
    if not key:
        return None
    r = httpx.post(
        "https://api.deepgram.com/v1/listen?model=nova-2&language=hu&smart_format=true",
        headers={"Authorization": f"Token {key}", "Content-Type": "audio/mpeg"},
        content=audio,
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]


def stt_azure(audio: bytes) -> str | None:
    key, region = os.environ.get("AZURE_SPEECH_KEY"), os.environ.get("AZURE_SPEECH_REGION")
    if not (key and region):
        return None
    r = httpx.post(
        f"https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/"
        "cognitiveservices/v1?language=hu-HU",
        headers={"Ocp-Apim-Subscription-Key": key, "Content-Type": "audio/mpeg"},
        content=audio,
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("DisplayText", "")


TTS = {"elevenlabs": tts_elevenlabs, "azure": tts_azure}
STT = {"deepgram": stt_deepgram, "azure": stt_azure}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/spike")
    out = Path(ap.parse_args().out)
    out.mkdir(parents=True, exist_ok=True)
    print("tts\tstt\tWER\ttts_ms\tstt_ms\ttranscript")
    for tname, tts in TTS.items():
        for i, text in enumerate(SENTENCES):
            t0 = time.perf_counter()
            audio = tts(text)
            if audio is None:
                print(f"{tname}\t-\t-\t-\t-\t(kulcs hiányzik)")
                break
            tts_ms = (time.perf_counter() - t0) * 1000
            (out / f"{tname}_{i}.mp3").write_bytes(audio)
            for sname, stt in STT.items():
                t1 = time.perf_counter()
                hyp = stt(audio)
                if hyp is None:
                    continue
                stt_ms = (time.perf_counter() - t1) * 1000
                print(f"{tname}\t{sname}\t{wer(text, hyp):.2f}\t{tts_ms:.0f}\t{stt_ms:.0f}\t{hyp}")


if __name__ == "__main__":
    main()
