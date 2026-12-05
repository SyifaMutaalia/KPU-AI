"""Catat permintaan chat yang tidak bisa dijawab, dengan trace ID, untuk menu Log Chat di dashboard admin.

Yang disimpan hanya data teknis dan ringkasan pertanyaan (maks. 100 karakter). Ringkasan dihapus
otomatis setelah 30 hari (prinsip pembatasan penyimpanan UU PDP); data teknis tetap untuk evaluasi.
"""
from __future__ import annotations

import logging
import secrets
from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.safety import redact_sensitive
from app.db.models import ChatIssueLog, utcnow

logger = logging.getLogger(__name__)
EXCERPT_CHARS = 100
EXCERPT_RETENTION_DAYS = 30


def new_trace_id() -> str:
    return secrets.token_hex(4)


def record_issue(db: Session, *, trace_id: str, kind: str, reason: str, http_status: int,
                 duration_ms: int, question: str) -> None:
    """Simpan satu kejadian; kegagalan mencatat tidak boleh mengganggu jawaban ke warga."""
    try:
        excerpt = redact_sensitive(" ".join(question.split()))[:EXCERPT_CHARS]
        db.add(ChatIssueLog(trace_id=trace_id, kind=kind, reason=reason[:255], http_status=http_status,
                            duration_ms=max(0, duration_ms), question_excerpt=excerpt or None))
        purge_old_excerpts(db)
        db.commit()
        logger.info("Chat issue trace=%s kind=%s status=%s reason=%s", trace_id, kind, http_status, reason[:200])
    except Exception as exc:  # pragma: no cover - log saja
        db.rollback()
        logger.warning("Gagal mencatat chat issue trace=%s: %s", trace_id, type(exc).__name__)


def purge_old_excerpts(db: Session) -> None:
    cutoff = utcnow() - timedelta(days=EXCERPT_RETENTION_DAYS)
    db.execute(update(ChatIssueLog).where(ChatIssueLog.occurred_at < cutoff, ChatIssueLog.question_excerpt.is_not(None))
               .values(question_excerpt=None))
