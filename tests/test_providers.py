import pytest
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.services.llm_service import LLMService

from callhandler.providers import (
    UnknownProviderError,
    make_llm,
    make_stt,
    make_tts,
)


@pytest.fixture(autouse=True)
def api_keys(monkeypatch):
    for k in (
        "DEEPGRAM_API_KEY",
        "ELEVENLABS_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "AZURE_SPEECH_API_KEY",
    ):
        monkeypatch.setenv(k, "test-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "westeurope")


def test_unknown_provider_raises():
    with pytest.raises(UnknownProviderError, match="nope"):
        make_stt("nope", "hu")
    with pytest.raises(UnknownProviderError, match="nope"):
        make_tts("nope", "v", "hu")
    with pytest.raises(UnknownProviderError, match="nope"):
        make_llm("nope")


def test_registry_resolves_configured_names():
    assert isinstance(make_stt("deepgram", "hu"), FrameProcessor)
    assert isinstance(make_tts("elevenlabs", "voice-id", "hu"), FrameProcessor)
    assert isinstance(make_tts("azure", "hu-HU-NoemiNeural", "hu"), FrameProcessor)
    assert isinstance(make_llm("claude"), LLMService)
    assert isinstance(make_llm("openai"), LLMService)
