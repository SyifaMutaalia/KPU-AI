import hashlib
import math
import hmac
import json
import logging
import secrets
import smtplib
import ssl
from datetime import date, datetime, time, timedelta, timezone
from email.message import EmailMessage
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.admin_security import (
    ADMIN_COOKIE,
    ADMIN_CSRF_COOKIE,
    clear_admin_cookie,
    consume_rate_limit,
    ensure_below_limit,
    get_admin_context,
    hash_password,
    request_client_key,
    require_admin,
    require_admin_csrf,
    require_guest_csrf,
    require_password_change_csrf,
    session_expiration,
    set_admin_cookie,
    verify_password,
)
from app.core.config import get_settings
from app.db.models import (
    AdminAuditLog,
    ChatIssueLog,
    AdminSession,
    AdminUser,
    IngestionDocument,
    IngestionErrorLog,
    IngestionRun,
    PasswordResetToken,
    utcnow,
)
from app.db.session import get_db
from app.schemas.admin import (
    AdminCsrfOut,
    ChatIssueOut,
    ChatIssuesOut,
    AdminDocumentOut,
    AdminDocumentsOut,
    AdminErrorOut,
    AdminErrorsOut,
    AdminGoogleConfigOut,
    AdminGoogleLoginIn,
    AdminLoginIn,
    AdminLoginOut,
    AdminMessageOut,
    AdminN8nMonitorOut,
    AdminSummaryOut,
    AdminUserOut,
    ChangePasswordIn,
    ForgotPasswordIn,
    IngestionCallbackIn,
    IngestionCallbackOut,
    IngestionErrorCallbackIn,
    IngestionErrorCallbackOut,
    IngestionRunIn,
    IngestionRunOut,
    ResetPasswordIn,
    RetryOut,
)
from app.core.safety import is_approved_source
from app.services.n8n_monitor import N8nMonitorError, get_n8n_monitoring

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _audit(
    db: Session,
    actor: str | None,
    action: str,
    target_type: str,
    target_id: str,
    details: dict | None = None,
) -> None:
    db.add(
        AdminAuditLog(
            actor_user_id=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=json.dumps(
                details or {}, separators=(",", ":"), ensure_ascii=False
            ),
        )
    )


def _code_digest(user_id: str, code: str) -> str:
    # Kode 6 digit diikat ke akun agar kode yang sama milik akun lain tidak berlaku.
    return _token_digest(f"code:{user_id}:{code}")


def _send_reset_email(email: str, token: str, code: str) -> None:
    settings = get_settings()
    if not (settings.smtp_host and settings.smtp_from_email):
        raise RuntimeError("SMTP reset belum dikonfigurasi")
    link = f"{settings.admin_reset_url}#token={quote(token)}"
    message = EmailMessage()
    message["Subject"] = "Atur ulang kata sandi Admin KPU"
    message["From"] = settings.smtp_from_email
    message["To"] = email
    message.set_content(
        f"Kode verifikasi Anda: {code}\n"
        "Masukkan kode ini di halaman Atur Kata Sandi (berlaku 15 menit, sekali pakai).\n\n"
        "Atau gunakan tautan berikut (berlaku 30 menit, sekali pakai):\n"
        + link
        + "\n\nJangan bagikan kode ini kepada siapa pun. Jika Anda tidak meminta reset, abaikan email ini."
    )
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
        if settings.smtp_use_tls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password)
        smtp.send_message(message)


WIB = timezone(timedelta(hours=7))  # zona waktu Indonesia Barat untuk filter tanggal

@router.get("/auth/csrf", response_model=AdminCsrfOut)
def csrf_bootstrap(request: Request, response: Response, db: Session = Depends(get_db)):
    token = secrets.token_urlsafe(32)
    raw_session = request.cookies.get(ADMIN_COOKIE, "")
    if raw_session and len(raw_session) <= 128:
        session = db.get(
            AdminSession,
            hmac.new(
                get_settings().session_secret.encode(),
                raw_session.encode(),
                hashlib.sha256,
            ).hexdigest(),
        )
        if (
            session
            and session.expires_at.replace(
                tzinfo=session.expires_at.tzinfo or utcnow().tzinfo
            )
            > utcnow()
        ):
            session.csrf_hash = hmac.new(
                get_settings().session_secret.encode(),
                token.encode(),
                hashlib.sha256,
            ).hexdigest()
    if db.dirty:
        db.commit()
    settings = get_settings()
    response.set_cookie(
        ADMIN_CSRF_COOKIE,
        token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=600,
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return AdminCsrfOut(csrf_token=token)


@router.post("/auth/login", response_model=AdminLoginOut)
def login(
    payload: AdminLoginIn,
    request: Request,
    response: Response,
    _csrf: None = Depends(require_guest_csrf),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    consume_rate_limit(
        db, "login", request_client_key(request), settings.admin_login_rate_limit
    )
    account = str(payload.email).strip().lower()
    # Batas per akun dihitung dari percobaan GAGAL saja, sehingga tebakan dari banyak IP tetap terhenti,
    # sedangkan admin yang memasukkan sandi benar tidak ikut terkunci oleh percobaan yang berhasil.
    ensure_below_limit(db, "login_fail", account, settings.admin_login_fail_per_account, 900)
    user = db.scalar(select(AdminUser).where(AdminUser.email == payload.email))
    if (
        not user
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        consume_rate_limit(db, "login_fail", account, 10**6, 900)
        raise HTTPException(
            status_code=401, detail="Email atau kata sandi tidak valid."
        )

    return _start_admin_session(db, user, response, "admin.login")


def _start_admin_session(db: Session, user: AdminUser, response: Response, action: str) -> AdminLoginOut:
    """Buat sesi admin (cookie HttpOnly + token CSRF) setelah identitas admin terbukti."""
    settings = get_settings()
    raw_session = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    expires_at, max_age = session_expiration()
    db.add(
        AdminSession(
            id=hmac.new(
                settings.session_secret.encode(), raw_session.encode(), hashlib.sha256
            ).hexdigest(),
            user_id=user.id,
            csrf_hash=hmac.new(
                settings.session_secret.encode(), csrf.encode(), hashlib.sha256
            ).hexdigest(),
            expires_at=expires_at,
        )
    )
    _audit(db, user.id, action, "admin_user", user.id)
    db.commit()
    set_admin_cookie(response, raw_session, max_age)
    response.delete_cookie(
        ADMIN_CSRF_COOKIE, path="/", secure=settings.cookie_secure, samesite="strict"
    )
    return AdminLoginOut(
        csrf_token=csrf,
        user=AdminUserOut(
            id=user.id,
            email=user.email,
            must_change_password=user.must_change_password,
        ),
    )


GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


def _verify_google_credential(credential: str, client_id: str) -> str:
    """Periksa ID token Google lewat endpoint tokeninfo; kembalikan email yang sudah diverifikasi Google."""
    try:
        reply = httpx.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"id_token": credential},
            timeout=10,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Google tidak dapat dihubungi. Coba lagi.") from exc
    if reply.status_code != 200:
        raise HTTPException(status_code=401, detail="Login Google tidak valid atau sudah kedaluwarsa.")
    info = reply.json()
    if (
        info.get("aud") != client_id
        or info.get("iss") not in GOOGLE_ISSUERS
        or str(info.get("email_verified")).lower() != "true"
        or int(info.get("exp") or 0) < int(utcnow().timestamp())
        or not info.get("email")
    ):
        raise HTTPException(status_code=401, detail="Login Google tidak valid atau sudah kedaluwarsa.")
    return str(info["email"]).strip().lower()


@router.get("/auth/google/config", response_model=AdminGoogleConfigOut)
def google_login_config():
    client_id = get_settings().google_client_id.strip()
    return AdminGoogleConfigOut(enabled=bool(client_id), client_id=client_id)


@router.post("/auth/google", response_model=AdminLoginOut)
def google_login(
    payload: AdminGoogleLoginIn,
    request: Request,
    response: Response,
    _csrf: None = Depends(require_guest_csrf),
    db: Session = Depends(get_db),
):
    """Masuk dengan Google. Tidak ada pendaftaran: email Google harus sama dengan akun admin yang aktif."""
    settings = get_settings()
    client_id = settings.google_client_id.strip()
    if not client_id:
        raise HTTPException(status_code=503, detail="Login Google belum dikonfigurasi.")
    consume_rate_limit(db, "login", request_client_key(request), settings.admin_login_rate_limit)
    email = _verify_google_credential(payload.credential, client_id)
    user = db.scalar(select(AdminUser).where(AdminUser.email == email))
    if not user or not user.is_active:
        raise HTTPException(status_code=403, detail="Akun Google ini tidak terdaftar sebagai admin.")
    return _start_admin_session(db, user, response, "admin.login_google")


@router.get("/auth/me", response_model=AdminUserOut)
def current_admin(context=Depends(get_admin_context)):
    user = context[0]
    return AdminUserOut(
        id=user.id, email=user.email, must_change_password=user.must_change_password
    )


@router.post("/auth/logout", status_code=204)
def logout(
    response: Response,
    context=Depends(get_admin_context),
    _user: AdminUser = Depends(require_password_change_csrf),
    db: Session = Depends(get_db),
):
    user, session = context
    db.delete(session)
    _audit(db, user.id, "admin.logout", "admin_user", user.id)
    db.commit()
    clear_admin_cookie(response)
    response.status_code = 204
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/auth/forgot-password", response_model=AdminMessageOut)
def forgot_password(
    payload: ForgotPasswordIn,
    request: Request,
    _csrf: None = Depends(require_guest_csrf),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    consume_rate_limit(
        db, "reset", request_client_key(request), settings.admin_reset_rate_limit
    )
    user = db.scalar(select(AdminUser).where(AdminUser.email == payload.email))
    if user and user.is_active:
        token = secrets.token_urlsafe(32)
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        ).update({PasswordResetToken.used_at: utcnow()}, synchronize_session=False)
        code = f"{secrets.randbelow(1_000_000):06d}"
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=_token_digest(token),
                expires_at=utcnow() + timedelta(minutes=30),
            )
        )
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=_code_digest(user.id, code),
                expires_at=utcnow() + timedelta(minutes=15),
            )
        )
        db.commit()
        try:
            _send_reset_email(user.email, token, code)
        except (OSError, smtplib.SMTPException, RuntimeError):
            logger.exception(
                "Pengiriman email reset admin gagal untuk akun yang cocok; token tidak dicatat."
            )
    return AdminMessageOut(
        message="Jika akun cocok, kode verifikasi dan tautan reset dikirim ke email terdaftar."
    )


@router.post("/auth/reset-password", response_model=AdminMessageOut)
def reset_password(
    payload: ResetPasswordIn,
    request: Request,
    _csrf: None = Depends(require_guest_csrf),
    db: Session = Depends(get_db),
):
    now = utcnow()
    if payload.token:
        digest = _token_digest(payload.token)
    else:
        # Kode 6 digit mudah ditebak tanpa pembatas: batasi percobaan per klien.
        consume_rate_limit(
            db, "reset_code", request_client_key(request), get_settings().admin_reset_rate_limit
        )
        email_key = str(payload.email or "").strip().lower()
        # Kode 6 digit: maksimal 10 tebakan salah per akun per 15 menit (dari IP mana pun).
        ensure_below_limit(
            db, "reset_code_fail", email_key, get_settings().admin_reset_code_fail_per_account, 900
        )
        account = db.scalar(select(AdminUser).where(AdminUser.email == payload.email))
        digest = _code_digest(account.id, payload.code) if account else "-"
    user_id = db.scalar(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == digest,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(PasswordResetToken.user_id)
    )
    if not user_id:
        if not payload.token:
            db.rollback()
            consume_rate_limit(db, "reset_code_fail", email_key, 10**6, 900)
        raise HTTPException(
            status_code=400, detail="Token reset tidak valid atau sudah kedaluwarsa."
        )
    user = db.get(AdminUser, user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=400, detail="Token reset tidak valid atau sudah kedaluwarsa."
        )
    user.password_hash = hash_password(payload.password)
    user.must_change_password = False
    user.updated_at = utcnow()
    db.query(AdminSession).filter(AdminSession.user_id == user.id).delete(
        synchronize_session=False
    )
    _audit(db, user.id, "admin.password_reset", "admin_user", user.id)
    db.commit()
    return AdminMessageOut(message="Kata sandi berhasil diubah. Silakan masuk kembali.")


@router.post("/auth/change-password", response_model=AdminLoginOut)
def change_password(
    payload: ChangePasswordIn,
    request: Request,
    response: Response,
    context=Depends(get_admin_context),
    user: AdminUser = Depends(require_password_change_csrf),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Kata sandi saat ini tidak valid.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=422, detail="Kata sandi baru harus berbeda.")
    raw_cookie = request.cookies[ADMIN_COOKIE]
    new_csrf = secrets.token_urlsafe(32)
    session = context[1]
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.updated_at = utcnow()
    session.csrf_hash = hmac.new(
        get_settings().session_secret.encode(), new_csrf.encode(), hashlib.sha256
    ).hexdigest()
    db.query(AdminSession).filter(
        AdminSession.user_id == user.id,
        AdminSession.id != context[1].id,
    ).delete(synchronize_session=False)
    _audit(db, user.id, "admin.password_changed", "admin_user", user.id)
    db.commit()
    _, max_age = session_expiration()
    set_admin_cookie(response, raw_cookie, max_age)
    return AdminLoginOut(
        csrf_token=new_csrf,
        user=AdminUserOut(
            id=user.id,
            email=user.email,
            must_change_password=False,
        ),
    )


@router.get("/dashboard/summary", response_model=AdminSummaryOut)
def dashboard_summary(
    _user: AdminUser = Depends(require_admin), db: Session = Depends(get_db)
):
    grouped = dict(
        db.execute(
            select(IngestionDocument.status, func.count()).group_by(
                IngestionDocument.status
            )
        ).all()
    )
    docs = {
        key: int(grouped.get(key, 0))
        for key in ("success", "pending", "processing", "failed")
    }
    docs["total"] = sum(grouped.values())
    chunks = db.scalar(
        select(func.sum(IngestionDocument.chunks_count)).where(
            IngestionDocument.pinecone_confirmed.is_(True),
            IngestionDocument.chunks_count.is_not(None),
        )
    )
    pasal = db.scalar(
        select(func.sum(IngestionDocument.pasal_count)).where(
            IngestionDocument.pinecone_confirmed.is_(True),
            IngestionDocument.pasal_count.is_not(None),
        )
    )
    last_sync = db.scalar(select(func.max(IngestionDocument.last_processed_at)))
    recent_runs = db.scalars(
        select(IngestionRun)
        .order_by(
            IngestionRun.completed_at.desc().nullslast(),
            IngestionRun.started_at.desc().nullslast(),
        )
        .limit(8)
    ).all()
    recent_errors = db.scalars(
        select(IngestionErrorLog)
        .order_by(
            IngestionErrorLog.occurred_at.desc(),
        )
        .limit(8)
    ).all()
    activities = [
        {
            "type": "run",
            "workflow": run.workflow,
            "status": run.status,
            "at": run.completed_at or run.started_at,
            "execution_id": run.execution_id,
        }
        for run in recent_runs
    ] + [
        {
            "type": "error",
            "workflow": error.workflow,
            "status": error.status,
            "at": error.occurred_at,
            "execution_id": error.execution_id,
        }
        for error in recent_errors
    ]
    activities.sort(
        key=lambda item: (
            item["at"].timestamp() if isinstance(item["at"], datetime) else 0
        ),
        reverse=True,
    )

    open_errors = int(
        db.scalar(
            select(func.count())
            .select_from(IngestionErrorLog)
            .where(IngestionErrorLog.status.in_(("failed", "error", "retry_failed")))
        )
        or 0
    )
    latest_error_at = db.scalar(select(func.max(IngestionErrorLog.occurred_at)))
    workflows: dict[str, dict[str, str | datetime | None]] = {}
    # WF2 tidak membuat run; aktivitasnya adalah error yang ia catat.
    workflows["WF2"] = {
        "status": "failed" if open_errors else ("success" if latest_error_at else "unknown"),
        "last_execution_at": latest_error_at,
    }
    for name in ("WF1",):
        run = db.scalar(
            select(IngestionRun)
            .where(IngestionRun.workflow == name)
            .order_by(
                IngestionRun.completed_at.desc().nullslast(),
                IngestionRun.started_at.desc().nullslast(),
            )
            .limit(1)
        )
        workflows[name] = {
            "status": run.status if run else "unknown",
            "last_execution_at": run.completed_at or run.started_at if run else None,
        }
    return AdminSummaryOut(
        documents=docs,
        indexed_chunks=int(chunks) if chunks is not None else None,
        indexed_pasal=int(pasal) if pasal is not None else None,
        last_sync=last_sync,
        workflows=workflows,
        activities=activities[:10],
        open_errors=open_errors,
        latest_error_at=latest_error_at,
    )


@router.get("/dashboard/workflows", response_model=AdminN8nMonitorOut)
def dashboard_workflows(_user: AdminUser = Depends(require_admin)):
    try:
        return get_n8n_monitoring()
    except N8nMonitorError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.get("/dashboard/documents", response_model=AdminDocumentsOut)
def list_documents(
    status: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=200),
    date_from: date | None = Query(default=None, description="Tanggal awal (WIB), format YYYY-MM-DD"),
    date_to: date | None = Query(default=None, description="Tanggal akhir (WIB), format YYYY-MM-DD"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _user: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if status and status not in {"pending", "processing", "success", "failed"}:
        raise HTTPException(status_code=422, detail="Filter status tidak valid.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Tanggal awal tidak boleh setelah tanggal akhir.")
    query = select(IngestionDocument)
    count_query = select(func.count()).select_from(IngestionDocument)
    if status:
        query = query.where(IngestionDocument.status == status)
        count_query = count_query.where(IngestionDocument.status == status)
    if q:
        term = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        matcher = or_(
            IngestionDocument.title.ilike(f"%{term}%", escape="\\"),
            IngestionDocument.source_url.ilike(f"%{term}%", escape="\\"),
            IngestionDocument.document_number.ilike(f"%{term}%", escape="\\"),
        )
        query = query.where(matcher)
        count_query = count_query.where(matcher)
    # Filter waktu memakai hari kalender WIB (UTC+7) terhadap waktu terakhir diperbarui.
    if date_from:
        start = datetime.combine(date_from, time.min, tzinfo=WIB).astimezone(timezone.utc)
        query = query.where(IngestionDocument.updated_at >= start)
        count_query = count_query.where(IngestionDocument.updated_at >= start)
    if date_to:
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=WIB).astimezone(timezone.utc)
        query = query.where(IngestionDocument.updated_at < end)
        count_query = count_query.where(IngestionDocument.updated_at < end)
    items = db.scalars(
        query.order_by(IngestionDocument.updated_at.desc())
        .offset(
            (page - 1) * page_size,
        )
        .limit(page_size)
    ).all()
    return AdminDocumentsOut(
        items=[
            AdminDocumentOut.model_validate(item, from_attributes=True)
            for item in items
        ],
        page=page,
        page_size=page_size,
        total=int(db.scalar(count_query) or 0),
    )


@router.get("/dashboard/errors", response_model=AdminErrorsOut)
def list_errors(
    status: str | None = Query(default=None, max_length=40),
    date_from: date | None = Query(default=None, description="Tanggal awal (WIB), format YYYY-MM-DD"),
    date_to: date | None = Query(default=None, description="Tanggal akhir (WIB), format YYYY-MM-DD"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _user: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Tanggal awal tidak boleh setelah tanggal akhir.")
    query = select(IngestionErrorLog)
    count_query = select(func.count()).select_from(IngestionErrorLog)
    if status:
        query = query.where(IngestionErrorLog.status == status)
        count_query = count_query.where(IngestionErrorLog.status == status)
    # Filter waktu kejadian error menurut hari kalender WIB.
    if date_from:
        start = datetime.combine(date_from, time.min, tzinfo=WIB).astimezone(timezone.utc)
        query = query.where(IngestionErrorLog.occurred_at >= start)
        count_query = count_query.where(IngestionErrorLog.occurred_at >= start)
    if date_to:
        end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=WIB).astimezone(timezone.utc)
        query = query.where(IngestionErrorLog.occurred_at < end)
        count_query = count_query.where(IngestionErrorLog.occurred_at < end)
    rows = db.scalars(
        query.order_by(IngestionErrorLog.occurred_at.desc())
        .offset(
            (page - 1) * page_size,
        )
        .limit(page_size)
    ).all()
    return AdminErrorsOut(
        items=[AdminErrorOut.model_validate(row, from_attributes=True) for row in rows],
        page=page,
        page_size=page_size,
        total=int(db.scalar(count_query) or 0),
    )


@router.get("/dashboard/chat-issues", response_model=ChatIssuesOut)
def list_chat_issues(
    kind: str | None = Query(default=None, pattern="^(error|abstain)$"),
    trace_id: str | None = Query(default=None, max_length=32),
    date_from: date | None = Query(default=None, description="Tanggal awal (WIB), format YYYY-MM-DD"),
    date_to: date | None = Query(default=None, description="Tanggal akhir (WIB), format YYYY-MM-DD"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    _user: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Log Chat: permintaan yang berakhir error atau "belum dapat memastikan", dicari lewat trace ID."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Tanggal awal tidak boleh setelah tanggal akhir.")
    from app.services.chat_issue_log import purge_old_excerpts

    purge_old_excerpts(db)
    db.commit()
    filters = []
    if kind:
        filters.append(ChatIssueLog.kind == kind)
    if trace_id:
        filters.append(ChatIssueLog.trace_id == trace_id.strip().lower().removeprefix("id:").strip())
    if date_from:
        filters.append(ChatIssueLog.occurred_at >= datetime.combine(date_from, time.min, tzinfo=WIB).astimezone(timezone.utc))
    if date_to:
        filters.append(ChatIssueLog.occurred_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=WIB).astimezone(timezone.utc))
    rows = db.scalars(
        select(ChatIssueLog).where(*filters).order_by(ChatIssueLog.occurred_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    counts = {k: int(v) for k, v in db.execute(
        select(ChatIssueLog.kind, func.count()).where(*[f for f in filters if f is not None]).group_by(ChatIssueLog.kind)).all()}
    return ChatIssuesOut(
        items=[ChatIssueOut.model_validate(row, from_attributes=True) for row in rows],
        page=page, page_size=page_size, total=sum(counts.values()) if not kind else counts.get(kind, 0), counts=counts,
    )


@router.post(
    "/dashboard/errors/{error_id}/retry", response_model=RetryOut, status_code=202
)
def retry_error(
    error_id: str,
    request: Request,
    _user: AdminUser = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if not settings.admin_retry_webhook_url or not settings.admin_retry_webhook_secret:
        raise HTTPException(
            status_code=503, detail="Webhook retry n8n belum dikonfigurasi."
        )
    error = db.get(IngestionErrorLog, error_id)
    if not error or error.status not in {"failed", "error"} or error.retry_attempts:
        raise HTTPException(
            status_code=409,
            detail="Error tidak tersedia untuk retry atau sudah pernah dicoba.",
        )
    now = utcnow()
    changed = db.execute(
        update(IngestionErrorLog)
        .where(
            IngestionErrorLog.id == error_id,
            IngestionErrorLog.status.in_(("failed", "error")),
            IngestionErrorLog.retry_attempts == 0,
        )
        .values(
            status="retry_requested",
            retry_attempts=1,
            retry_requested_at=now,
        )
    ).rowcount
    if not changed:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Retry sudah diminta oleh operator lain."
        )
    error.status = "retry_requested"
    error.retry_attempts = 1
    error.retry_requested_at = now
    payload = {
        "error_id": error.id,
        "workflow": error.workflow,
        "execution_id": error.execution_id,
        "node": error.node,
        "requested_at": now.isoformat(),
    }
    _audit(db, _user.id, "ingestion.retry_requested", "ingestion_error", error.id)
    db.commit()
    try:
        with httpx.Client(timeout=10) as client:
            result = client.post(
                settings.admin_retry_webhook_url,
                json=payload,
                headers={
                    "X-Admin-Retry-Secret": settings.admin_retry_webhook_secret,
                    "Idempotency-Key": error.id,
                },
            )
    except httpx.HTTPError as exc:
        logger.error(
            "Webhook retry n8n tidak dapat dikonfirmasi (%s); retry tetap dikunci untuk mencegah duplikasi.",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="Status dispatch belum dapat dipastikan; retry dikunci agar tidak duplikat.",
        ) from None
    if result.status_code < 200 or result.status_code >= 300:
        logger.warning(
            "Webhook retry n8n menolak permintaan, HTTP %s.", result.status_code
        )
        raise HTTPException(
            status_code=502, detail="n8n belum mengonfirmasi penerimaan retry."
        )
    try:
        confirmation = result.json()
    except ValueError:
        confirmation = {}
    if confirmation.get("accepted") is not True:
        raise HTTPException(
            status_code=502, detail="n8n belum mengonfirmasi penerimaan retry."
        )
    execution_id = confirmation.get("execution_id")
    if not isinstance(execution_id, str) or not execution_id or len(execution_id) > 128:
        raise HTTPException(
            status_code=502,
            detail="n8n tidak memberikan ID eksekusi untuk konfirmasi retry.",
        )
    error.retry_execution_id = execution_id
    retry_failure = db.scalar(
        select(IngestionErrorLog.id)
        .where(
            IngestionErrorLog.execution_id == execution_id,
            IngestionErrorLog.status.in_(("failed", "error")),
        )
        .limit(1)
    )
    if retry_failure and error.status == "retry_requested":
        error.status = "retry_failed"
        _audit(
            db,
            None,
            "ingestion.retry_failed",
            "ingestion_error",
            error.id,
            {"execution_id": execution_id},
        )
    db.commit()
    return RetryOut(
        status="accepted",
        message="Retry diterima n8n; hasil menunggu konfirmasi workflow.",
        n8n_execution_id=error.retry_execution_id,
    )


def _require_ingestion_key(x_ingestion_key: str) -> None:
    configured = get_settings().ingestion_callback_secret
    if not configured or not hmac.compare_digest(
        x_ingestion_key.encode(), configured.encode()
    ):
        raise HTTPException(status_code=401, detail="Kunci callback tidak valid.")


_RUN_COOLDOWN = timedelta(minutes=2)


def _ingestion_cooldown_seconds(db: Session, now: datetime) -> int:
    """Sisa detik jeda antar-permintaan ingestion (0 = boleh dijalankan sekarang)."""
    recent = db.scalar(
        select(AdminAuditLog.created_at)
        .where(
            AdminAuditLog.action == "ingestion.run_requested",
            AdminAuditLog.created_at >= now - _RUN_COOLDOWN,
        )
        .order_by(AdminAuditLog.created_at.desc())
        .limit(1)
    )
    if recent is None:
        return 0
    if recent.tzinfo is None:
        recent = recent.replace(tzinfo=timezone.utc)
    return max(0, math.ceil((recent + _RUN_COOLDOWN - now).total_seconds()))


@router.get("/dashboard/ingestion/cooldown")
def ingestion_cooldown(
    _user: AdminUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Berapa detik lagi tombol Pindai / Ingest boleh dipakai (untuk hitung mundur di dashboard)."""
    return {"retry_after_seconds": _ingestion_cooldown_seconds(db, utcnow())}


@router.post(
    "/dashboard/ingestion/run", response_model=IngestionRunOut, status_code=202
)
def run_ingestion(
    payload: IngestionRunIn,
    _user: AdminUser = Depends(require_admin_csrf),
    db: Session = Depends(get_db),
):
    """Admin memicu WF1 lewat webhook terautentikasi yang sama dengan Retry."""
    settings = get_settings()
    if not settings.admin_retry_webhook_url or not settings.admin_retry_webhook_secret:
        raise HTTPException(
            status_code=503, detail="Webhook WF1 n8n belum dikonfigurasi di backend."
        )
    pdf_url = (payload.pdf_url or "").strip() or None
    if pdf_url and (
        not pdf_url.lower().startswith("https://")
        or not is_approved_source(pdf_url, settings.rag_allowed_hosts)
    ):
        raise HTTPException(
            status_code=422,
            detail="URL PDF harus https dan berasal dari situs resmi yang diizinkan.",
        )
    now = utcnow()
    remaining = _ingestion_cooldown_seconds(db, now)
    if remaining:
        raise HTTPException(
            status_code=429,
            detail=f"Ingestion baru saja diminta. Bisa dijalankan lagi dalam {remaining} detik.",
            headers={"Retry-After": str(remaining)},
        )
    request_id = secrets.token_hex(16)
    _audit(
        db,
        _user.id,
        "ingestion.run_requested",
        "ingestion_run",
        request_id,
        {"pdf_url": pdf_url} if pdf_url else {"mode": "scan_jdih"},
    )
    db.commit()
    body = {"source": "Admin", "requested_at": now.isoformat()}
    if pdf_url:
        body["pdf_url"] = pdf_url
        if payload.title:
            body["title"] = payload.title.strip()
    try:
        with httpx.Client(timeout=15) as client:
            result = client.post(
                settings.admin_retry_webhook_url,
                json=body,
                headers={
                    "X-Admin-Retry-Secret": settings.admin_retry_webhook_secret,
                    "Idempotency-Key": request_id,
                },
            )
    except httpx.HTTPError as exc:
        logger.error("Webhook WF1 tidak dapat dihubungi (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=502, detail="n8n tidak dapat dihubungi. Periksa workflow WF1."
        ) from None
    try:
        confirmation = result.json() if result.is_success else {}
    except ValueError:
        confirmation = {}
    execution_id = confirmation.get("execution_id")
    if confirmation.get("accepted") is not True or not isinstance(execution_id, str):
        logger.warning("Webhook WF1 menolak permintaan, HTTP %s", result.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"n8n belum menerima permintaan (HTTP {result.status_code}). Pastikan WF1 aktif.",
        )
    return IngestionRunOut(
        status="accepted",
        message=(
            "WF1 menjalankan ingestion PDF tersebut."
            if pdf_url
            else "WF1 memindai JDIH KPU; dokumen baru akan muncul di halaman Dokumen."
        ),
        n8n_execution_id=execution_id[:128],
    )


@router.post("/ingestion/callback", response_model=IngestionCallbackOut)
def ingestion_callback(
    payload: IngestionCallbackIn,
    x_ingestion_key: str = Header(default="", alias="X-Ingestion-Key"),
    db: Session = Depends(get_db),
):
    _require_ingestion_key(x_ingestion_key)
    if payload.status == "success" and not payload.pinecone_confirmed:
        raise HTTPException(
            status_code=422,
            detail="Status sukses membutuhkan konfirmasi insert Pinecone.",
        )
    now = utcnow()
    document = db.get(IngestionDocument, payload.document_id)
    if payload.status == "pending":
        # "pending" = masuk antrean WF1, belum mulai diunduh. Tidak menimpa dokumen yang
        # sudah sukses atau sedang diproses, dan tidak menghapus metadata yang sudah ada.
        if not document:
            document = IngestionDocument(
                id=payload.document_id,
                source_url=payload.source_url,
                document_type=payload.document_type,
                document_number=payload.document_number,
                title=payload.title,
                year=payload.year,
                status="pending",
            )
            db.add(document)
        elif document.status not in {"success", "processing"}:
            document.status = "pending"
            for field in ("document_type", "document_number", "title", "year"):
                if getattr(payload, field) is not None:
                    setattr(document, field, getattr(payload, field))
        document.updated_at = now
        db.commit()
        return IngestionCallbackOut(status=document.status, document_id=payload.document_id, run_id="")
    if not document:
        document = IngestionDocument(
            id=payload.document_id, source_url=payload.source_url
        )
        db.add(document)
    same_version = document.file_hash == payload.file_hash
    preserve_confirmed = (
        same_version and document.status == "success" and payload.status != "success"
    )
    document.source_url = payload.source_url
    document.document_type = payload.document_type
    document.document_number = payload.document_number
    document.title = payload.title
    document.year = payload.year
    if payload.file_hash is not None:
        document.file_hash = payload.file_hash
    if not preserve_confirmed:
        document.status = payload.status
        document.pinecone_confirmed = (
            payload.pinecone_confirmed if payload.status == "success" else False
        )
        document.namespace = payload.namespace
        document.chunks_count = payload.chunks_count
        document.pasal_count = payload.pasal_count
    elif payload.status == "success":
        document.namespace = payload.namespace
        document.chunks_count = payload.chunks_count
        document.pasal_count = payload.pasal_count
        document.pinecone_confirmed = True
    document.updated_at = now
    if payload.status == "success":
        document.last_processed_at = now

    run = db.scalar(
        select(IngestionRun)
        .where(
            IngestionRun.workflow == payload.workflow,
            IngestionRun.execution_id == payload.execution_id,
        )
        .with_for_update()
    )
    if not run:
        run = IngestionRun(
            workflow=payload.workflow,
            execution_id=payload.execution_id,
            document_id=payload.document_id,
            status=payload.status,
            started_at=now,
            completed_at=now if payload.status != "processing" else None,
        )
        db.add(run)
    elif run.status != "success":
        run.document_id = payload.document_id
        run.status = payload.status
        run.completed_at = now if payload.status != "processing" else None
        run.namespace = payload.namespace
        run.chunks_count = payload.chunks_count
        run.pasal_count = payload.pasal_count
    if payload.retry_error_id and payload.status in {"success", "failed"}:
        retry_status = (
            "retry_succeeded"
            if payload.status == "success" and payload.pinecone_confirmed
            else "retry_failed"
        )
        changed = db.execute(
            update(IngestionErrorLog)
            .where(
                IngestionErrorLog.id == payload.retry_error_id,
                IngestionErrorLog.status == "retry_requested",
                or_(
                    IngestionErrorLog.retry_execution_id.is_(None),
                    IngestionErrorLog.retry_execution_id == payload.execution_id,
                ),
            )
            .values(status=retry_status, retry_execution_id=payload.execution_id)
        ).rowcount
        if changed:
            _audit(
                db,
                None,
                f"ingestion.{retry_status}",
                "ingestion_error",
                payload.retry_error_id,
                {"execution_id": payload.execution_id},
            )
    db.commit()
    return IngestionCallbackOut(
        status=document.status, document_id=payload.document_id, run_id=run.id
    )


_ERROR_MESSAGE_LIMIT = 2000
_ERROR_STACK_LIMIT = 4000


@router.post("/ingestion/error", response_model=IngestionErrorCallbackOut)
def ingestion_error_callback(
    payload: IngestionErrorCallbackIn,
    x_ingestion_key: str = Header(default="", alias="X-Ingestion-Key"),
    db: Session = Depends(get_db),
):
    """Dipanggil WF2 (Error Trigger n8n). Idempotent per workflow/execution/node."""
    _require_ingestion_key(x_ingestion_key)
    node = (payload.node or "").strip()[:255]
    error = db.scalar(
        select(IngestionErrorLog).where(
            IngestionErrorLog.workflow == payload.workflow,
            IngestionErrorLog.execution_id == payload.execution_id,
            IngestionErrorLog.node == node,
        )
    )
    created = error is None
    if created:
        details = {
            key: value
            for key, value in {
                "workflow_id": payload.workflow_id,
                "mode": payload.mode,
                "retry_of": payload.retry_of,
                "execution_url": payload.execution_url,
                "stack": (payload.stack or "")[:_ERROR_STACK_LIMIT] or None,
            }.items()
            if value
        }
        error = IngestionErrorLog(
            workflow=payload.workflow,
            execution_id=payload.execution_id,
            node=node,
            message=payload.message[:_ERROR_MESSAGE_LIMIT],
            status="failed",
            details=json.dumps(details, ensure_ascii=False),
        )
        db.add(error)

    # Eksekusi ini mungkin hasil Retry dari dashboard: tandai error asal gagal.
    originals = db.scalars(
        select(IngestionErrorLog).where(
            IngestionErrorLog.retry_execution_id == payload.execution_id,
            IngestionErrorLog.status == "retry_requested",
        )
    ).all()
    for original in originals:
        original.status = "retry_failed"
        _audit(
            db,
            None,
            "ingestion.retry_failed",
            "ingestion_error",
            original.id,
            {"execution_id": payload.execution_id},
        )

    # WF1 mencatat run dengan nama pendek ("WF1"), WF2 mengirim nama workflow n8n.
    for run in db.scalars(
        select(IngestionRun).where(
            IngestionRun.execution_id == payload.execution_id,
            IngestionRun.status == "processing",
        )
    ).all():
        run.status = "failed"
        run.completed_at = utcnow()
    db.commit()
    return IngestionErrorCallbackOut(
        error_id=error.id,
        status=error.status,
        created=created,
        retry_marked_failed=len(originals),
    )
