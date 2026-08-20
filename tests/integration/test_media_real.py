"""Real integration tests for media preprocessing.

Validates that OpenRouter can actually describe an image and transcribe
an audio file — no mocks on the AI side, only on media download.

Run with: uv run pytest tests/integration/test_media_real.py -v
"""

import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from dotenv import load_dotenv

from whatsapp_langchain.worker.media import (
    _describe_image,
    _transcribe_audio,
    preprocess_incoming_message,
)

load_dotenv()

ASSETS_DIR = Path(__file__).parent.parent / "assets"


# --- Fixtures ---


@pytest.fixture
def media_api_key():
    """Reads OPENROUTER_API_KEY from the env, skips if absent."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        pytest.skip("OPENROUTER_API_KEY not configured")
    return key


@pytest.fixture
def image_bytes():
    """Reads tests/assets/sample.png as bytes."""
    path = ASSETS_DIR / "sample.png"
    if not path.exists():
        pytest.skip("tests/assets/sample.png not found")
    return path.read_bytes()


@pytest.fixture
def audio_bytes():
    """Reads tests/assets/sample.ogg as bytes."""
    path = ASSETS_DIR / "sample.ogg"
    if not path.exists():
        pytest.skip("tests/assets/sample.ogg not found")
    return path.read_bytes()


# --- Tests ---


class TestMediaReal:
    """Integration tests with real calls to OpenRouter."""

    async def test_describe_image_returns_text(self, media_api_key, image_bytes):
        """Sends a real image to OpenRouter and checks for a non-empty description."""
        result = await _describe_image(image_bytes, "image/png")

        print(f"\n--- Image description ---\n{result}\n---")

        assert isinstance(result, str)
        assert len(result) >= 10, f"Description too short: '{result}'"

    async def test_transcribe_audio_returns_text(self, media_api_key, audio_bytes):
        """Sends real audio to OpenRouter and checks for a non-empty transcription."""
        result = await _transcribe_audio(audio_bytes, "audio/ogg")

        print(f"\n--- Audio transcription ---\n{result}\n---")

        assert isinstance(result, str)
        assert len(result) >= 10, f"Transcription too short: '{result}'"

    async def test_preprocess_image_end_to_end(self, media_api_key, image_bytes):
        """Full image flow: only the download is mocked, the AI call is real."""
        with patch(
            "whatsapp_langchain.worker.media.download_media",
            new=AsyncMock(return_value=image_bytes),
        ):
            result = await preprocess_incoming_message(
                body="Descreva",
                media_url="http://fake/image.png",
                media_type="image/png",
            )

        print(f"\n--- Normalized text (image) ---\n{result.normalized_text}\n---")

        assert result.should_invoke_agent is True
        assert result.media_processing_status == "processed"
        assert "[Descrição de imagem]" in (result.normalized_text or "")

    async def test_preprocess_audio_end_to_end(self, media_api_key, audio_bytes):
        """Full audio flow: only the download is mocked, the AI call is real."""
        with patch(
            "whatsapp_langchain.worker.media.download_media",
            new=AsyncMock(return_value=audio_bytes),
        ):
            result = await preprocess_incoming_message(
                body="Transcreva",
                media_url="http://fake/audio.ogg",
                media_type="audio/ogg",
            )

        print(f"\n--- Normalized text (audio) ---\n{result.normalized_text}\n---")

        assert result.should_invoke_agent is True
        assert result.media_processing_status == "processed"
        assert "[Transcrição de áudio]" in (result.normalized_text or "")
