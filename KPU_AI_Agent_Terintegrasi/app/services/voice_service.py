"""Fitur suara lewat ElevenLabs: membacakan jawaban (text-to-speech) dan mengubah suara warga menjadi teks.

Kunci API hanya ada di backend. Teks yang dibacakan dibersihkan dari tanda format dan nomor sitasi
agar enak didengar, misalnya oleh pengguna tunanetra yang memakai fitur ini.
"""
from __future__ import annotations

import re

import httpx

from app.core.config import get_settings

API_BASE = "https://api.elevenlabs.io/v1"
TIMEOUT = httpx.Timeout(60.0, connect=10.0)


class VoiceUnavailable(RuntimeError):
    pass


def voice_enabled() -> bool:
    return bool(get_settings().elevenlabs_api_key)


def clean_for_speech(text: str) -> str:
    """Hapus sitasi [1]/[D1], tanda tebal/miring, tautan, dan penanda daftar supaya jawaban enak dibacakan."""
    text = re.sub(r"\[(?:D)?\d+\]", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)\*(?!\w)", r"\1", text)
    text = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*(\d+)\.\s+", r"\1, ", text, flags=re.M)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([.,;:!?])", r"\1", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()


def _headers() -> dict[str, str]:
    key = get_settings().elevenlabs_api_key
    if not key:
        raise VoiceUnavailable("ElevenLabs belum dikonfigurasi")
    return {"xi-api-key": key}


def synthesize(text: str) -> bytes:
    s = get_settings()
    spoken = clean_for_speech(text)[: s.voice_max_chars]
    if not spoken:
        raise ValueError("Tidak ada teks untuk dibacakan")
    response = httpx.post(
        f"{API_BASE}/text-to-speech/{s.elevenlabs_voice_id}",
        params={"output_format": "mp3_44100_64"},
        headers={**_headers(), "Accept": "audio/mpeg"},
        json={"text": spoken, "model_id": s.elevenlabs_tts_model, "language_code": "id"},
        timeout=TIMEOUT,
    )
    if response.status_code != 200:
        raise VoiceUnavailable(f"ElevenLabs TTS HTTP {response.status_code}")
    return response.content


def transcribe(audio: bytes, content_type: str) -> str:
    s = get_settings()
    extension = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3",
                 "audio/wav": "wav", "audio/x-wav": "wav"}.get(content_type.split(";")[0].strip(), "webm")
    response = httpx.post(
        f"{API_BASE}/speech-to-text",
        headers=_headers(),
        data={"model_id": s.elevenlabs_stt_model, "language_code": "ind", "tag_audio_events": "false"},
        files={"file": (f"suara.{extension}", audio, content_type)},
        timeout=TIMEOUT,
    )
    if response.status_code != 200:
        raise VoiceUnavailable(f"ElevenLabs STT HTTP {response.status_code}")
    return str(response.json().get("text") or "").strip()
