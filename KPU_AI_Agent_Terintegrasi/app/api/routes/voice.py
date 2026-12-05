import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import check_rate_limit, enforce_public_quota, require_csrf
from app.db.models import Conversation, Message
from app.db.session import get_db
from app.services import voice_service

router = APIRouter(prefix="/voice", tags=["voice"])
logger = logging.getLogger(__name__)
AUDIO_TYPES = ("audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav")


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class TranscriptOut(BaseModel):
    text: str


@router.get("/config")
def voice_config():
    return {"enabled": voice_service.voice_enabled()}


@router.post("/tts")
def speak(payload: SpeakRequest, request: Request, db: Session = Depends(get_db), sid: str = Depends(require_csrf)):
    """Bacakan jawaban agent. Hanya jawaban yang memang pernah diberikan ke sesi ini yang boleh dibacakan,
    supaya kuota ElevenLabs tidak dipakai untuk teks sembarang."""
    if not voice_service.voice_enabled():
        raise HTTPException(503, "Fitur suara belum diaktifkan.")
    owned = db.scalar(
        select(Message.id).join(Conversation, Message.conversation_id == Conversation.id)
        .where(Conversation.session_id == sid, Message.role == "assistant", Message.content == payload.text)
        .limit(1)
    )
    if not owned:
        raise HTTPException(404, "Jawaban tidak ditemukan pada sesi ini.")
    check_rate_limit(db, sid)
    enforce_public_quota(db, request, "voice")
    try:
        audio = voice_service.synthesize(payload.text)
    except (voice_service.VoiceUnavailable, ValueError, OSError) as exc:
        logger.warning("TTS gagal: %s", exc)
        raise HTTPException(503, "Suara sedang tidak tersedia. Coba lagi nanti.") from None
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@router.post("/stt", response_model=TranscriptOut)
async def listen(request: Request, db: Session = Depends(get_db), sid: str = Depends(require_csrf)):
    """Ubah rekaman suara warga menjadi teks pertanyaan. Rekaman tidak disimpan."""
    if not voice_service.voice_enabled():
        raise HTTPException(503, "Fitur suara belum diaktifkan.")
    content_type = (request.headers.get("content-type") or "").lower()
    if not content_type.startswith(AUDIO_TYPES):
        raise HTTPException(415, "Format rekaman tidak didukung.")
    audio = await request.body()
    if not audio:
        raise HTTPException(400, "Rekaman kosong.")
    if len(audio) > get_settings().voice_max_audio_bytes:
        raise HTTPException(413, "Rekaman terlalu panjang. Maksimal sekitar 1 menit.")
    check_rate_limit(db, sid)
    enforce_public_quota(db, request, "voice")
    try:
        text = voice_service.transcribe(audio, content_type)
    except (voice_service.VoiceUnavailable, OSError) as exc:
        logger.warning("STT gagal: %s", exc)
        raise HTTPException(503, "Pengenalan suara sedang tidak tersedia. Coba lagi nanti.") from None
    if not text:
        raise HTTPException(422, "Suara tidak terdengar jelas. Coba ulangi.")
    return TranscriptOut(text=text[:2000])
