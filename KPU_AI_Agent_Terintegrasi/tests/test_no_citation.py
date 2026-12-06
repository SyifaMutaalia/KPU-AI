"""Bukti perilaku: pertanyaan kepemiluan yang tidak punya sitasi valid tidak dijawab dengan karangan."""
from unittest.mock import patch

from app.agent.official_services import match_services
from app.services import ai_service as service


class Evidence:
    def __init__(self):
        self.sources = []
        self.review_refs = {}
        self.web_briefs = []
        self.retrieved = True
        self.web_searched = True
        self.used_draft_tool = False
        self.used_channels_tool = False


QUESTION = "Berapa jumlah TPS di Desa Cibogo untuk Pemilu 2029?"


def test_answer_without_citation_becomes_abstain():
    # Model menulis angka tanpa rujukan: ditolak, bukan ditampilkan.
    result = service._finalize("Jumlah TPS di Desa Cibogo adalah 12 TPS.", Evidence(), QUESTION)
    assert result.answer == service.ABSTAIN
    assert result.grounded is False
    assert result.sources == []


def test_citation_to_unknown_source_becomes_abstain():
    # Nomor sitasi yang tidak ada di bukti juga ditolak.
    result = service._finalize("Ada 12 TPS [3].", Evidence(), QUESTION)
    assert result.answer == service.ABSTAIN


def test_abstain_still_points_user_to_official_services():
    abstain = service.AgentResult(answer=service.ABSTAIN, sources=[], grounded=False)
    with patch.object(service, "_answer_core", return_value=abstain):
        result = service.answer_question("Di mana lokasi TPS saya? Saya mau cek DPT", [])
    assert result.answer == service.ABSTAIN
    assert result.grounded is False
    urls = [source.url for source in result.sources]
    assert "https://cekdptonline.kpu.go.id/" in urls
    assert all(source.kind == "layanan" for source in result.sources)


def test_out_of_scope_answer_gets_no_service_links():
    refusal = service.AgentResult(answer=service.OUT_OF_SCOPE_ANSWER, sources=[], grounded=False)
    with patch.object(service, "_answer_core", return_value=refusal):
        result = service.answer_question("resep nasi goreng dong", [])
    assert result.sources == []


def test_match_services_pilkades_no_longer_points_anywhere():
    assert match_services("jadwal pilkades subang 2026") == []

def test_event_specific_question_without_year_asks_which_election():
    result = service._answer_core("Siapa ketua KPPS TPS 05 Desa Pagaden?", [])
    assert "tahun berapa" in result.answer
    assert result.sources == []


def test_future_election_data_is_not_available_yet():
    result = service._answer_core("Siapa ketua KPPS TPS 05 Desa Pagaden pada Pemilu 2029?", [])
    assert "2029 belum dilaksanakan" in result.answer


def test_year_check_does_not_block_general_questions():
    for question in ("Apa syarat menjadi anggota KPPS?", "Bagaimana cara cek DPT saya?",
                     "Berapa jumlah pemilih Kabupaten Subang terbaru?"):
        assert not service._needs_election_year(question), question
    assert service._future_year("Kapan jadwal Pemilu 2029?") is None


def test_follow_up_with_year_in_history_is_not_asked_again():
    history = [("user", "Siapa ketua KPPS TPS 05 Desa Pagaden?"), ("assistant", "tahun berapa?"),
               ("user", "Pilkada 2024")]
    assert service._year_in_recent_history(history)


def test_pilkades_is_outside_kpu_authority():
    for q in ("bagaimana cara pemungutan suara digital pilkades?", "kapan pilkades serentak subang?",
              "syarat calon kepala desa apa saja", "cara e-voting pilkades subang", "pemilihan ketua RT gimana"):
        assert service.is_non_kpu_election(q), q
        result = service.answer_question(q, [])
        assert result.answer == service.NON_KPU_ELECTION_ANSWER and result.sources == [], q
    # pertanyaan Pemilu/Pilkada (termasuk e-voting Pemilu) dan pertanyaan campuran tetap ditangani agent
    for q in ("apakah pemilu 2029 pakai e-voting?", "syarat calon bupati", "beda pindah memilih pilkades dan pilkada",
              "apa itu e-voting"):
        assert not service.is_non_kpu_election(q), q
    assert service._ELECTION_TERMS.search("apa itu e-voting")
    assert not service._ELECTION_TERMS.search("kapan pilkades?")

def test_answer_keeps_both_document_and_web_sources_when_both_cited():
    from app.schemas.chat import Source
    evidence = Evidence()
    evidence.sources = [
        Source(title="PKPU 1/2025", url="https://jdih.kpu.go.id/data/data_pkpu/2025pkpu001.pdf", kind="dokumen"),
        Source(title="Berita KPU", url="https://www.kpu.go.id/berita/baca/1", kind="web"),
        Source(title="Tidak dipakai", url="https://www.kpu.go.id/berita/baca/2", kind="web"),
    ]
    result = service._finalize("Syarat pemilih adalah WNI berusia 17 tahun [1][2].", evidence, "Apa syarat menjadi pemilih?")
    assert [s.kind for s in result.sources] == ["dokumen", "web"]
    assert "Tidak dipakai" not in [s.title for s in result.sources]


def test_tidy_answer_drops_status_berlaku_but_keeps_tidak_berlaku():
    text = ("Syarat pemilih adalah WNI berusia 17 tahun [1].\n"
            "Status hukum sumber peraturan: berlaku. [1][2]\n"
            "Ketentuan ada di PKPU 1/2025 Pasal 4; status hukum keduanya berlaku.\n"
            "PKPU lama berstatus hukum tidak berlaku.")
    tidy = service._tidy_answer(text)
    assert "Status hukum sumber" not in tidy
    assert "keduanya berlaku" not in tidy
    assert "Pasal 4." in tidy
    assert "tidak berlaku" in tidy
    assert tidy.startswith("Syarat pemilih adalah WNI berusia 17 tahun [1].")


def test_social_media_questions_list_official_accounts_only():
    result = service.answer_question("apa instagram kpu subang?", [])
    assert [s.url for s in result.sources] == ["https://www.instagram.com/kpu.subang/"]
    result = service.answer_question("akun threads kpu subang?", [])
    assert result.sources == [] and "belum tercatat" in result.answer
    result = service.answer_question("akun tiktok KPU RI apa?", [])
    assert [s.url for s in result.sources] == ["https://www.tiktok.com/@kpu_ri"]
    assert all(s.kind == "layanan" for s in result.sources)
    result = service.answer_question("medsos resmi kpu subang apa saja?", [])
    urls = [s.url for s in result.sources]
    assert "https://www.facebook.com/kpu.subang/" in urls and all("kpu_ri" not in u and "KPURepublik" not in u for u in urls)
    result = service.answer_question("daftar media sosial resmi kpu", [])
    assert len(result.sources) == 13  # 5 KPU RI + 5 KPU Jabar + 3 KPU Subang
    # kata "x" biasa tidak dianggap platform X, dan pertanyaan biasa tidak terpicu
    assert not service._social_media_answer("syarat pemilih pemula?")
    from app.agent.official_services import social_accounts
    assert social_accounts("kpu subang tahap x apa")[1] == []


def test_normalize_citations_fixes_format_and_drops_unknown_numbers():
    from app.schemas.chat import Source
    ev = Evidence()
    ev.sources = [Source(title="PKPU 7/2024", url="https://jdih.kpu.go.id/a.pdf", kind="dokumen"),
                  Source(title="KPU RI", url="https://www.kpu.go.id/berita/1", kind="web")]
    fixed = service._normalize_citations("Syarat pemilih WNI [1, 2]. Usia 17 tahun [1-2]. Lain [7].", ev)
    assert fixed == "Syarat pemilih WNI [1][2]. Usia 17 tahun [1][2]. Lain."
    assert service._citations(fixed, ev)[2]
    # tanpa satu pun sitasi sah, teks tidak diubah dan tetap dianggap tidak sah
    assert not service._citations(service._normalize_citations("Jawaban [9].", ev), ev)[2]
    assert service._normalize_citations("Isi 【1†sumber】.", ev) == "Isi [1]."
    # rincian pasal/halaman di dalam kurung sitasi dirapikan menjadi nomor sumber saja
    assert service._normalize_citations("KPU berwenang menetapkan peserta [1, Pasal 13]. Tugas [2; pasal 12 huruf b].", ev) \
        == "KPU berwenang menetapkan peserta [1]. Tugas [2]."


def test_bpk_copy_is_not_a_kpu_channel(monkeypatch):
    """Sumber web dari peraturan.bpk.go.id tetap diberi tautan kanal resmi KPU; sumber situs KPU tidak."""
    from app.schemas.chat import Source
    bpk = Source(title="UU 7/2017 (BPK)", url="https://peraturan.bpk.go.id/Details/37644", kind="web")
    kpu = Source(title="KPU RI", url="https://www.kpu.go.id/berita/1", kind="web")
    for src, expect_extra in ((bpk, True), (kpu, False)):
        monkeypatch.setattr(service, "_answer_core", lambda m, h, s=src: service.AgentResult(
            answer="KPU berwenang menetapkan peserta pemilu [1].", sources=[s], grounded=True))
        urls = [x.url for x in service.answer_question("apa kewenangan kpu?", []).sources]
        has_kpu = any(service._is_kpu_channel(u) for u in urls[1:])
        assert has_kpu is expect_extra or (not expect_extra and "https://jdih.kpu.go.id/" in urls)
    from app.agent.official_services import match_services
    assert any(s.url == "https://jdih.kpu.go.id/" for s in match_services("apa kewenangan kpu?"))


def test_kpu_jabar_is_official_source():
    from app.agent.official_services import official_social_account, social_accounts
    from app.agent.official_web import is_official_web_url
    assert is_official_web_url("https://jabar.kpu.go.id/berita/baca/1")
    assert official_social_account("https://www.instagram.com/kpuprovinsijabar/p/abc/").owner == "KPU Provinsi Jawa Barat"
    found, missing = social_accounts("instagram kpu jabar apa?")
    assert [a.handle for a in found] == ["@kpuprovinsijabar"] and missing == []


def test_document_only_answer_gets_official_channel_and_scan_titles_cleaned(monkeypatch):
    from app.schemas.chat import Source
    from app.agent.official_web import _clean_title
    doc = Source(title="PKPU 7/2022", url="https://jdih.kpu.go.id/data/data_pkpu/2022pkpu007.pdf", kind="dokumen")
    monkeypatch.setattr(service, "_answer_core", lambda m, h: service.AgentResult(answer="Syarat ... [1]", sources=[doc], grounded=True))
    kinds = [s.kind for s in service.answer_question("Bagaimana ketentuan kampanye di media sosial?", []).sources]
    assert kinds[0] == "dokumen" and "layanan" in kinds
    urls = [s.url for s in service.answer_question("Apa syarat menjadi pemilih?", []).sources]
    assert "https://cekdptonline.kpu.go.id/" in urls
    title = _clean_title("SALINAN PRESIOEN REPUELIK INDONESIA UNDANG-UNDANG REPUBLIK", "https://peraturan.bpk.go.id/Download/1/UU%207%20Tahun%202017.pdf")
    assert title.startswith("Dokumen PDF peraturan.bpk.go.id") and "UU 7 Tahun 2017" in title
