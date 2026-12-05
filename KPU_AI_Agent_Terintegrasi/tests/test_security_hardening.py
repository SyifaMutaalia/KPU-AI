"""Patch 41: akses hanya lewat BFF, batas per-IP + kuota harian, batas gagal login/kode reset per akun, redaksi PII."""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core.safety import contains_sensitive_identifiers, redact_sensitive
from app.db.session import get_engine

SECRET = "bff-secret-for-tests-0123456789abcdef"


def _settings(monkeypatch, tmp_path, **extra):
    monkeypatch.setenv("SESSION_SECRET", "test-secret-that-is-more-than-thirty-two-characters-long")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:3000"]')
    monkeypatch.setenv("COOKIE_SECURE", "false")
    for key, value in extra.items():
        monkeypatch.setenv(key, str(value))
    from app.core.config import get_settings
    get_settings.cache_clear()
    get_engine.cache_clear()


@pytest.fixture
def bff_client(tmp_path, monkeypatch):
    _settings(monkeypatch, tmp_path, BFF_SHARED_SECRET=SECRET)
    from app.main import create_app
    with TestClient(create_app()) as client:
        yield client
    get_engine().dispose()
    get_engine.cache_clear()


def _request(headers: dict[str, str], host: str = "10.0.0.9") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "POST", "path": "/", "headers": raw, "client": (host, 1234)})


def test_direct_api_access_is_blocked_when_bff_secret_is_set(bff_client):
    assert bff_client.get("/api/v1/session").status_code == 403
    assert bff_client.get("/api/v1/session", headers={"X-KPU-BFF-Secret": "salah"}).status_code == 403
    assert bff_client.get("/api/v1/session", headers={"X-KPU-BFF-Secret": SECRET}).status_code == 200
    assert bff_client.get("/health").status_code == 200
    # Callback n8n tidak lewat BFF: tidak diblokir middleware (tetap diperiksa secret callback-nya sendiri).
    callback = bff_client.post("/api/v1/admin/ingestion/callback", json={})
    assert callback.json().get("detail") != "Akses langsung ke API tidak diizinkan."


def test_client_ip_header_is_trusted_only_with_valid_secret(bff_client):
    from app.core.security import client_ip, ip_is_trusted
    spoofed = _request({"X-KPU-Client-IP": "1.2.3.4", "X-Real-IP": "5.6.7.8"})
    assert client_ip(spoofed) == "5.6.7.8" and not ip_is_trusted(spoofed)
    genuine = _request({"X-KPU-Client-IP": "1.2.3.4", "X-KPU-BFF-Secret": SECRET})
    assert client_ip(genuine) == "1.2.3.4" and ip_is_trusted(genuine)


def test_per_ip_limit_and_global_daily_quota(tmp_path, monkeypatch):
    _settings(monkeypatch, tmp_path, BFF_SHARED_SECRET=SECRET, IP_CHAT_PER_MINUTE=2, GLOBAL_CHAT_PER_DAY=3)
    from app.core.security import enforce_public_quota
    from app.db.models import Base
    Base.metadata.create_all(bind=get_engine())
    user_a = _request({"X-KPU-BFF-Secret": SECRET, "X-KPU-Client-IP": "1.1.1.1"})
    user_b = _request({"X-KPU-BFF-Secret": SECRET, "X-KPU-Client-IP": "2.2.2.2"})
    with Session(get_engine()) as db:
        enforce_public_quota(db, user_a, "chat")
        enforce_public_quota(db, user_a, "chat")
        with pytest.raises(HTTPException) as blocked:
            enforce_public_quota(db, user_a, "chat")  # IP A melebihi 2/menit
        assert blocked.value.status_code == 429
        enforce_public_quota(db, user_b, "chat")  # IP lain tidak ikut terblokir
        with pytest.raises(HTTPException) as quota:
            enforce_public_quota(db, user_b, "chat")  # permintaan ke-4 yang lolos batas IP melebihi kuota global 3
        assert "kuota harian" in quota.value.detail
    get_engine().dispose()
    get_engine.cache_clear()


def test_without_bff_secret_per_ip_limit_is_skipped_but_global_quota_applies(tmp_path, monkeypatch):
    _settings(monkeypatch, tmp_path, IP_CHAT_PER_MINUTE=1, GLOBAL_CHAT_PER_DAY=3)
    from app.core.security import enforce_public_quota
    from app.db.models import Base
    Base.metadata.create_all(bind=get_engine())
    same_server = _request({})  # semua pengguna tampak dari IP server Next.js yang sama
    with Session(get_engine()) as db:
        for _ in range(3):
            enforce_public_quota(db, same_server, "chat")
        with pytest.raises(HTTPException):
            enforce_public_quota(db, same_server, "chat")
    get_engine().dispose()
    get_engine.cache_clear()


def test_admin_login_locks_account_after_failed_attempts_from_any_ip(tmp_path, monkeypatch):
    _settings(monkeypatch, tmp_path, ADMIN_LOGIN_FAIL_PER_ACCOUNT=3, ADMIN_LOGIN_RATE_LIMIT=60)
    from app.main import create_app
    from tests.test_admin_monitoring import INITIAL_PASSWORD, create_admin, login
    with TestClient(create_app()) as client:
        create_admin()
        for _ in range(3):
            assert login(client, password="salah-sandi-123").status_code == 401
        # Sandi benar pun ditolak selama akun terkunci 15 menit.
        assert login(client, password=INITIAL_PASSWORD).status_code == 429
        # Akun lain tidak terpengaruh.
        create_admin(email="lain@example.org")
        assert login(client, email="lain@example.org").status_code == 200
    get_engine().dispose()
    get_engine.cache_clear()


def test_successful_logins_do_not_count_toward_account_lockout(tmp_path, monkeypatch):
    _settings(monkeypatch, tmp_path, ADMIN_LOGIN_FAIL_PER_ACCOUNT=2, ADMIN_LOGIN_RATE_LIMIT=60)
    from app.main import create_app
    from tests.test_admin_monitoring import create_admin, login
    with TestClient(create_app()) as client:
        create_admin()
        for _ in range(4):
            assert login(client).status_code == 200
    get_engine().dispose()
    get_engine.cache_clear()


@pytest.mark.parametrize("text", [
    "NIK saya 3213012345678901", "No KK 3213 0123 4567 8901", "hubungi 0812-3456-7890",
    "WA +62 812 3456 7890", "(+62)81234567890", "email budi@gmail.com", "budi [at] gmail [dot] com",
])
def test_sensitive_identifiers_are_detected_and_redacted(text):
    assert contains_sensitive_identifiers(text)
    redacted = redact_sensitive(text)
    assert not contains_sensitive_identifiers(redacted)
    assert "[" in redacted


@pytest.mark.parametrize("text", [
    "PKPU Nomor 7 Tahun 2023", "Pasal 414 ayat (1) UU 7/2017", "DPT 1.234.567 pemilih",
    "pemilu 14 Februari 2024 pukul 07.00", "hasil 52.345 suara dari 1.205.678", "tahun 2024 2025 2026",
])
def test_election_numbers_are_not_flagged_as_personal_data(text):
    assert not contains_sensitive_identifiers(text)
    assert redact_sensitive(text) == text
