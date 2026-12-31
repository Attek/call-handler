import os
from collections.abc import Callable
from dataclasses import dataclass

from pipecat.processors.frame_processor import FrameProcessor
from pipecat.services.llm_service import LLMService


class UnknownProviderError(ValueError):
    pass


def _key(var: str) -> str:
    value = os.environ.get(var)
    if not value:
        raise RuntimeError(f"missing environment variable {var}")
    return value


def _deepgram_stt(language: str) -> FrameProcessor:
    from pipecat.services.deepgram.stt import DeepgramSTTService

    return DeepgramSTTService(
        api_key=_key("DEEPGRAM_API_KEY"),
        settings=DeepgramSTTService.Settings(model="nova-3", language=language),
    )


def _elevenlabs_tts(voice: str, language: str) -> FrameProcessor:
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService

    return ElevenLabsTTSService(
        api_key=_key("ELEVENLABS_API_KEY"),
        settings=ElevenLabsTTSService.Settings(voice=voice, language=language),
    )


def _azure_tts(voice: str, language: str) -> FrameProcessor:
    from pipecat.services.azure.tts import AzureTTSService

    return AzureTTSService(
        api_key=_key("AZURE_SPEECH_API_KEY"),
        region=_key("AZURE_SPEECH_REGION"),
        settings=AzureTTSService.Settings(voice=voice, language=language),
    )


def _claude() -> LLMService:
    from pipecat.services.anthropic.llm import AnthropicLLMService

    return AnthropicLLMService(
        api_key=_key("ANTHROPIC_API_KEY"),
        settings=AnthropicLLMService.Settings(model="claude-sonnet-4-5"),
    )


def _openai() -> LLMService:
    from pipecat.services.openai.llm import OpenAILLMService

    return OpenAILLMService(
        api_key=_key("OPENAI_API_KEY"),
        settings=OpenAILLMService.Settings(model="gpt-4.1"),
    )


# Új szolgáltató felvétele: egy sor a megfelelő regiszterben.
STT_REGISTRY: dict[str, Callable[[str], FrameProcessor]] = {
    "deepgram": _deepgram_stt,
}
TTS_REGISTRY: dict[str, Callable[[str, str], FrameProcessor]] = {
    "elevenlabs": _elevenlabs_tts,
    "azure": _azure_tts,
}
LLM_REGISTRY: dict[str, Callable[[], LLMService]] = {
    "claude": _claude,
    "openai": _openai,
}


def _lookup(registry: dict, kind: str, name: str):
    try:
        return registry[name]
    except KeyError:
        raise UnknownProviderError(
            f"unknown {kind} provider: {name!r} (known: {sorted(registry)})"
        ) from None


def make_stt(name: str, language: str) -> FrameProcessor:
    return _lookup(STT_REGISTRY, "stt", name)(language)


def make_tts(name: str, voice: str, language: str) -> FrameProcessor:
    return _lookup(TTS_REGISTRY, "tts", name)(voice, language)


def make_llm(name: str) -> LLMService:
    return _lookup(LLM_REGISTRY, "llm", name)()


@dataclass
class Providers:
    make_stt: Callable[[str, str], FrameProcessor] = make_stt
    make_tts: Callable[[str, str, str], FrameProcessor] = make_tts
    make_llm: Callable[[str], LLMService] = make_llm
