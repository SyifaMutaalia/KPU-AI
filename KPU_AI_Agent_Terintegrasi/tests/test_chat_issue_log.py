from datetime import timedelta

from app.services import ai_service
from app.services.ai_service import AgentResult
from tests.test_admin_monitoring import create_admin, login


def auth(client):
    return {"X-CSRF-Token": client.get("/api/v1/session").json()["csrf_token"]}


def test_abstain_and_error_are_logged_with_trace_id_and_excerpt(client, monkeypatch):
    monkeypatch.setattr("app.services.ai_service.answer_question",
                        lambda m, h: AgentResult(answer=ai_service.ABSTAIN, sources=[], grounded=False, reason="Tidak ada bukti relevan"))
    headers = auth(client)
    question = "Apa syarat menjadi pemilih pemula di Kabupaten Subang? " * 4
    r = client.post("/api/v1/chat", json={"message": question}, headers=headers)
    assert r.status_code == 200 and len(r.json()["trace_id"]) == 8
    trace = r.json()["trace_id"]

    def boom(m, h):
        raise RuntimeError("key expired")
    monkeypatch.setattr("app.services.ai_service.answer_question", boom)
    err = client.post("/api/v1/chat", json={"message": "jadwal pilkada?"}, headers=headers)
    assert err.status_code == 503 and "(ID: " in err.json()["detail"]

    # jawaban normal tidak dicatat dan tidak membawa trace_id
    monkeypatch.setattr("app.services.ai_service.answer_question", lambda m, h: AgentResult(answer="Jawaban [1].", sources=[], grounded=True))
    ok = client.post("/api/v1/chat", json={"message": "syarat pemilih?"}, headers=headers)
    assert ok.status_code == 200 and ok.json()["trace_id"] is None

    assert client.get("/api/v1/admin/dashboard/chat-issues").status_code in (401, 403)
    create_admin(must_change=False)
    login(client)
    data = client.get("/api/v1/admin/dashboard/chat-issues").json()
    assert data["total"] == 2 and data["counts"] == {"abstain": 1, "error": 1}
    abstain = [i for i in data["items"] if i["kind"] == "abstain"][0]
    assert abstain["trace_id"] == trace and abstain["reason"] == "Tidak ada bukti relevan"
    assert len(abstain["question_excerpt"]) <= 100
    found = client.get("/api/v1/admin/dashboard/chat-issues", params={"trace_id": f"ID: {trace}"}).json()
    assert [i["trace_id"] for i in found["items"]] == [trace]
    only_err = client.get("/api/v1/admin/dashboard/chat-issues", params={"kind": "error"}).json()
    assert only_err["total"] == 1 and "RuntimeError" in only_err["items"][0]["reason"]


def test_excerpt_removed_after_30_days(client):
    from app.db.models import ChatIssueLog, utcnow
    from app.db.session import get_engine
    from sqlalchemy.orm import Session
    from app.services.chat_issue_log import purge_old_excerpts

    with Session(get_engine()) as db:
        db.add(ChatIssueLog(trace_id="old00001", kind="abstain", reason="x", question_excerpt="pertanyaan lama",
                            occurred_at=utcnow() - timedelta(days=31)))
        db.add(ChatIssueLog(trace_id="new00001", kind="abstain", reason="x", question_excerpt="pertanyaan baru"))
        db.commit()
        purge_old_excerpts(db)
        db.commit()
        rows = {r.trace_id: r for r in db.query(ChatIssueLog).all()}
        assert rows["old00001"].question_excerpt is None and rows["old00001"].reason == "x"
        assert rows["new00001"].question_excerpt == "pertanyaan baru"


def test_reason_survives_added_service_links(monkeypatch):
    monkeypatch.setattr(ai_service, "_answer_core",
                        lambda m, h: AgentResult(answer=ai_service.ABSTAIN, sources=[], grounded=False, reason="Tidak ada bukti relevan"))
    result = ai_service.answer_question("Siapa ketua KPPS TPS 07 Desa Cibogo?", [])
    assert result.sources and result.reason == "Tidak ada bukti relevan"
