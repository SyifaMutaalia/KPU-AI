"""Anonymous sessions, ownership, CSRF and basic per-session request caps.

This is application-level protection, NOT an alternative to an edge/WAF IP limit.
"""
import hashlib
import hmac
import secrets
import time
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import AnonymousSession, UsageWindow, utcnow
from app.db.session import get_db

COOKIE_NAME = "kpu_session"
CSRF_HEADER = "x-csrf-token"


def session_digest(raw: str) -> str:
    return hmac.new(get_settings().session_secret.encode(), raw.encode(), hashlib.sha256).hexdigest()


def csrf_token(raw: str) -> str:
    return hmac.new(get_settings().session_secret.encode(), ("csrf:" + raw).encode(), hashlib.sha256).hexdigest()


def _set_cookie(response: Response, raw: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=COOKIE_NAME,
        value=raw,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.session_ttl_days * 86400,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"


def get_or_create_session(request: Request, response: Response, db: Session = Depends(get_db)) -> str:
    raw = request.cookies.get(COOKIE_NAME, "")
    now = utcnow()
    if raw and len(raw) <= 128:
        record = db.get(AnonymousSession, session_digest(raw))
        if record and record.expires_at.replace(tzinfo=record.expires_at.tzinfo or now.tzinfo) > now:
            request.state.raw_session = raw
            return record.id
    raw = secrets.token_urlsafe(32)
    digest = session_digest(raw)
    record = AnonymousSession(id=digest, expires_at=now + timedelta(days=get_settings().session_ttl_days))
    db.add(record)
    db.commit()
    _set_cookie(response, raw)
    request.state.raw_session = raw
    return digest


def require_csrf(request: Request, session_id: str = Depends(get_or_create_session)) -> str:
    origin = request.headers.get("origin")
    settings = get_settings()
    if origin and origin not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Origin tidak diizinkan.")
    raw = request.cookies.get(COOKIE_NAME, "")
    if not raw or session_digest(raw) != session_id:
        raise HTTPException(status_code=403, detail="Inisialisasi session terlebih dahulu.")
    incoming = request.headers.get(CSRF_HEADER, "")
    if not incoming or not hmac.compare_digest(incoming, csrf_token(raw)):
        raise HTTPException(status_code=403, detail="CSRF token tidak valid.")
    return session_id


def check_rate_limit(db: Session, session_id: str) -> None:
    minute = int(time.time() // 60)
    maximum = get_settings().chat_rate_limit_per_minute
    # Single atomic UPDATE for existing window; concurrent new-window collisions
    # are handled by the unique (session_id, minute) composite primary key.
    updated = db.execute(
        update(UsageWindow)
        .where(UsageWindow.session_id == session_id, UsageWindow.minute == minute, UsageWindow.count < maximum)
        .values(count=UsageWindow.count + 1)
    ).rowcount
    if not updated:
        try:
            with db.begin_nested():
                db.add(UsageWindow(session_id=session_id, minute=minute, count=1))
                db.flush()
        except IntegrityError:
            # Could be a concurrent insertion OR an exhausted limit.
            db.rollback()
            raise HTTPException(status_code=429, detail="Batas permintaan tercapai, coba lagi nanti.") from None
    db.commit()


BFF_SECRET_HEADER = "x-kpu-bff-secret"
CLIENT_IP_HEADER = "x-kpu-client-ip"


def bff_verified(request: Request) -> bool:
    """True bila permintaan membawa rahasia BFF yang benar (berasal dari server Next.js kita)."""
    secret = get_settings().bff_shared_secret
    incoming = request.headers.get(BFF_SECRET_HEADER, "")
    return bool(secret) and bool(incoming) and hmac.compare_digest(incoming.encode(), secret.encode())


def client_ip(request: Request) -> str:
    """IP pengguna. Header dari BFF hanya dipercaya bila rahasianya cocok; selain itu pakai IP yang dicatat
    platform (Vercel menimpa x-real-ip/x-forwarded-for sehingga tidak bisa dipalsukan pengirim)."""
    forwarded = request.headers.get(CLIENT_IP_HEADER, "").strip()
    if forwarded and bff_verified(request):
        return forwarded[:64]
    real = (request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]).strip()
    return (real or (request.client.host if request.client else "unknown"))[:64]


def ip_is_trusted(request: Request) -> bool:
    """IP per pengguna hanya bisa dibedakan bila BFF meneruskannya dengan rahasia yang benar. Tanpa rahasia,
    semua permintaan lewat BFF tampak dari IP server Next.js yang sama, jadi batas per-IP tidak dipakai."""
    return bff_verified(request)


_QUOTA = {
    "chat": ("ip_chat_per_minute", "ip_chat_per_day", "global_chat_per_day"),
    "voice": ("ip_voice_per_minute", "ip_voice_per_day", "global_voice_per_day"),
}


def enforce_public_quota(db: Session, request: Request, kind: str) -> None:
    """Batas per-IP (per menit dan per hari) dan kuota harian global untuk fitur yang memakai layanan berbayar."""
    from app.core.admin_security import consume_rate_limit

    per_minute, per_day, global_day = (getattr(get_settings(), name) for name in _QUOTA[kind])
    if ip_is_trusted(request):
        ip = client_ip(request)
        consume_rate_limit(db, f"{kind}_ip_min", ip, per_minute, 60,
                           "Terlalu banyak permintaan dari jaringan Anda. Coba lagi sebentar lagi.")
        consume_rate_limit(db, f"{kind}_ip_day", ip, per_day, 86400,
                           "Batas harian dari jaringan Anda tercapai. Coba lagi besok.")
    consume_rate_limit(db, f"{kind}_global_day", "all", global_day, 86400,
                       "Layanan sedang mencapai kuota harian. Coba lagi besok atau hubungi KPU Kabupaten Subang.")
