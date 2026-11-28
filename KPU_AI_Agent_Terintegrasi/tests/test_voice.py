from app.schemas.chat import Source
from app.services import voice_service
from app.services.ai_service import AgentResult

ANSWER = "Anda bisa memilih bila **terdaftar di DPT** [1].\n1. Bawa KTP-el [D1].\n- Lihat https://cekdptonline.kpu.go.id/"


def fake_answer(message, history):
    return AgentResult(answer=ANSWER, sources=[Source(title="PKPU", url="https://jdih.kpu.go.id/")], grounded=True)


def auth(client):
    return {"X-CSRF-Token": client.get("/api/v1/session").json()["csrf_token"]}


def test_clean_for_speech_drops_citations_markup_and_links():
    spoken = voice_service.clean_for_speech(ANSWER)
    assert "[1]" not in spoken and "[D1]" not in spoken and "**" not in spoken and "http" not in spoken
    assert "terdaftar di DPT." in spoken and "1, Bawa KTP-el." in spoken


def test_voice_disabled_without_key(client):
    assert client.get("/api/v1/voice/config").json() == {"enabled": False}
    headers = auth(client)
    assert client.post("/api/v1/voice/tts", json={"text": "halo"}, headers=headers).status_code == 503


def test_tts_only_reads_answers_owned_by_session(client, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "dummy")
    from app.core.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setattr("app.services.ai_service.answer_question", fake_answer)
    monkeypatch.setattr(voice_service, "synthesize", lambda text: b"ID3fake-mp3")
    headers = auth(client)
    assert client.post("/api/v1/voice/tts", json={"text": "teks sembarang"}, headers=headers).status_code == 404
    assert client.post("/api/v1/chat", json={"message": "syarat pemilih?"}, headers=headers).status_code == 200
    spoken = client.post("/api/v1/voice/tts", json={"text": ANSWER}, headers=headers)
    assert spoken.status_code == 200 and spoken.headers["content-type"] == "audio/mpeg" and spoken.content == b"ID3fake-mp3"
    assert client.post("/api/v1/voice/tts", json={"text": ANSWER}).status_code == 403  # tanpa CSRF

    from fastapi.testclient import TestClient
    with TestClient(client.app) as other:  # sesi lain tidak bisa memakai jawaban sesi ini
        assert other.post("/api/v1/voice/tts", json={"text": ANSWER}, headers=auth(other)).status_code == 404


def test_stt_checks_type_and_size(client, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "dummy")
    from app.core.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setattr(voice_service, "transcribe", lambda audio, ctype: "syarat pindah memilih")
    headers = auth(client)
    bad = client.post("/api/v1/voice/stt", content=b"abc", headers={**headers, "Content-Type": "text/plain"})
    assert bad.status_code == 415
    ok = client.post("/api/v1/voice/stt", content=b"webm-bytes", headers={**headers, "Content-Type": "audio/webm;codecs=opus"})
    assert ok.status_code == 200 and ok.json() == {"text": "syarat pindah memilih"}
    big = client.post("/api/v1/voice/stt", content=b"0" * 3_000_001, headers={**headers, "Content-Type": "audio/webm"})
    assert big.status_code == 413
