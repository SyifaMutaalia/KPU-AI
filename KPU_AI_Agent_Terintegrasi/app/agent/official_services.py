"""Katalog layanan resmi KPU RI, KPU Kabupaten Subang, dan Pemkab Subang.

Dipakai agent (tool official_channels) dan ditambahkan otomatis sebagai tautan
"Layanan resmi" di bawah jawaban bila pertanyaan menyinggung layanan tersebut.
Hanya alamat resmi berdomain kpu.go.id / subang.go.id, ditambah akun media sosial resmi
KPU RI dan KPU Kabupaten Subang (SOCIAL_ACCOUNTS) sebagai kanal informasi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.schemas.chat import Source


@dataclass(frozen=True)
class Service:
    name: str
    url: str
    description: str
    keywords: tuple[str, ...]


SERVICES: tuple[Service, ...] = (
    Service("Cek DPT Online (KPU RI)", "https://cekdptonline.kpu.go.id/",
            "Cek apakah Anda terdaftar sebagai pemilih dan lokasi TPS dengan NIK.",
            (r"cek dpt", r"terdaftar", r"daftar pemilih", r"\bdpt\b", r"lokasi tps", r"tps saya", r"\bnik\b",
             r"syarat (?:jadi |menjadi )?pemilih", r"hak pilih", r"pemilih pemula")),
    Service("Info Pemilu (KPU RI)", "https://infopemilu.kpu.go.id/",
            "Profil peserta pemilu: partai politik, daftar calon, dan daerah pemilihan.",
            (r"\bcalon\b", r"\bcaleg\b", r"profil", r"partai", r"parpol", r"peserta pemilu", r"dapil", r"daerah pemilihan", r"\bdct\b", r"\bdcs\b")),
    Service("Hasil Pemilu 2024 (KPU RI)", "https://pemilu2024.kpu.go.id/",
            "Publikasi hasil penghitungan suara Pemilu 2024 (Sirekap).",
            (r"hasil pemilu", r"hasil suara", r"perolehan suara", r"sirekap", r"rekapitulasi", r"hasil pilpres", r"hasil pileg", r"quick count", r"hitung")),
    Service("Hasil Pilkada 2024 (KPU RI)", "https://pilkada2024.kpu.go.id/",
            "Publikasi hasil penghitungan suara Pilkada Serentak 2024.",
            (r"hasil pilkada", r"hasil pilbup", r"hasil pilgub", r"perolehan suara pilkada")),
    Service("JDIH KPU", "https://jdih.kpu.go.id/",
            "Basis data peraturan dan keputusan KPU (PKPU, Keputusan KPU, keputusan daerah).",
            (r"pkpu", r"peraturan kpu", r"keputusan kpu", r"regulasi", r"\bjdih\b", r"dasar hukum", r"undang-undang",
             r"\buu\b", r"kewenangan", r"wewenang", r"tugas (?:dan )?(?:fungsi|wewenang|kewajiban)?\s*kpu", r"kewajiban kpu")),
    Service("PPID KPU RI", "https://ppid.kpu.go.id/",
            "Layanan permohonan informasi publik tingkat KPU RI.",
            (r"\bppid\b", r"informasi publik", r"permohonan informasi")),
    Service("e-PPID KPU Kabupaten Subang", "https://subangkabppid.kpu.go.id/",
            "Ajukan permohonan informasi publik ke KPU Kabupaten Subang.",
            (r"e-?ppid", r"permohonan informasi", r"minta data", r"meminta data", r"informasi publik")),
    Service("KPU Provinsi Jawa Barat", "https://jabar.kpu.go.id/",
            "Berita, pengumuman, dan informasi kepemiluan KPU Provinsi Jawa Barat.",
            (r"kpu jabar", r"kpu provinsi", r"jawa barat", r"pilgub", r"gubernur jawa barat")),
    Service("KPU Kabupaten Subang", "https://kab-subang.kpu.go.id/",
            "Berita, pengumuman, dan informasi kepemiluan KPU Kabupaten Subang.",
            (r"kpu subang", r"kpu kabupaten subang", r"pengumuman", r"rekrutmen", r"\bpps\b", r"\bppk\b", r"\bkpps\b", r"ad ?hoc")),
    Service("Berita KPU RI", "https://www.kpu.go.id/berita",
            "Berita dan siaran pers terbaru dari KPU RI.",
            (r"berita", r"terbaru", r"siaran pers")),
    Service("JDIH Pemerintah Kabupaten Subang", "https://jdih.subang.go.id/",
            "Peraturan daerah dan peraturan bupati Subang.",
            (r"peraturan bupati", r"\bperbup\b", r"\bperda\b")),
    Service("Pemerintah Kabupaten Subang", "https://subang.go.id/",
            "Portal resmi Pemerintah Kabupaten Subang.",
            (r"pemkab", r"pemerintah kabupaten subang")),
)


def match_services(question: str, limit: int = 3) -> list[Source]:
    """Layanan resmi yang relevan dengan pertanyaan, urut menurut banyaknya kata kunci yang cocok."""
    text = question.lower()
    scored = []
    for order, service in enumerate(SERVICES):
        hits = sum(1 for pattern in service.keywords if re.search(pattern, text))
        if hits:
            scored.append((-hits, order, service))
    return [
        Source(title=service.name, url=service.url, kind="layanan", note=service.description)
        for _, _, service in sorted(scored)[:limit]
    ]


@dataclass(frozen=True)
class SocialAccount:
    owner: str  # "KPU RI" atau "KPU Kabupaten Subang"
    platform: str
    handle: str
    url: str


# Akun media sosial resmi. Hanya akun yang sudah dipastikan; tambahkan akun lain setelah dikonfirmasi
# dari situs resmi atau Keputusan KPU tentang penetapan akun media sosial resmi.
SOCIAL_ACCOUNTS: tuple[SocialAccount, ...] = (
    SocialAccount("KPU RI", "Instagram", "@kpu_ri", "https://www.instagram.com/kpu_ri/"),
    SocialAccount("KPU RI", "Facebook", "KPU Republik Indonesia", "https://www.facebook.com/KPURepublikIndonesia/"),
    SocialAccount("KPU RI", "X (Twitter)", "@KPU_ID", "https://x.com/KPU_ID"),
    SocialAccount("KPU RI", "YouTube", "KPU RI", "https://www.youtube.com/channel/UCVdSz86o9q2cQKvAQ5QhOYg"),
    SocialAccount("KPU RI", "TikTok", "@kpu_ri", "https://www.tiktok.com/@kpu_ri"),
    SocialAccount("KPU Provinsi Jawa Barat", "Instagram", "@kpuprovinsijabar", "https://www.instagram.com/kpuprovinsijabar/"),
    SocialAccount("KPU Provinsi Jawa Barat", "Facebook", "KPU Provinsi Jawa Barat", "https://www.facebook.com/kpuprovjabar/"),
    SocialAccount("KPU Provinsi Jawa Barat", "X (Twitter)", "@kpu_jabarprov", "https://x.com/kpu_jabarprov"),
    SocialAccount("KPU Provinsi Jawa Barat", "YouTube", "KPU Provinsi Jawa Barat", "https://www.youtube.com/@KPUProvinsiJawaBarat"),
    SocialAccount("KPU Provinsi Jawa Barat", "TikTok", "@kpuprovjabar", "https://www.tiktok.com/@kpuprovjabar"),
    SocialAccount("KPU Kabupaten Subang", "Instagram", "@kpu.subang", "https://www.instagram.com/kpu.subang/"),
    SocialAccount("KPU Kabupaten Subang", "Facebook", "KPU Kabupaten Subang", "https://www.facebook.com/kpu.subang/"),
    SocialAccount("KPU Kabupaten Subang", "YouTube", "KPU Kabupaten Subang",
                  "https://www.youtube.com/channel/UC8ehTkYJySWBEWYMulpBu9w"),
)

_PLATFORM_PATTERNS = {
    "Instagram": r"\b(?:instagram|ig|insta)\b",
    "Facebook": r"\b(?:facebook|fb)\b",
    "Threads": r"\bthreads\b",
    "YouTube": r"\b(?:youtube|yt)\b",
    "X (Twitter)": r"\b(?:twitter|twiter|x)\b",
    "TikTok": r"\b(?:tiktok|tik tok)\b",
}
_SOCIAL_QUESTION = re.compile(
    r"\b(?:medsos|media sosial|sosmed|social media|akun resmi|follow|difollow|ikuti akun|instagram|ig|insta|facebook|fb|threads|youtube|"
    r"twitter|tiktok|tik tok)\b",
    re.IGNORECASE,
)


def asks_social_media(question: str) -> bool:
    return bool(_SOCIAL_QUESTION.search(question))


def social_accounts(question: str) -> tuple[list[SocialAccount], list[str]]:
    """Akun yang cocok dengan platform/lembaga yang disebut, serta platform yang ditanya tetapi belum tercatat."""
    text = question.lower()
    platforms = [name for name, pattern in _PLATFORM_PATTERNS.items() if re.search(pattern, text)]
    if platforms == ["X (Twitter)"] and not re.search(r"\b(?:twitter|twiter)\b|\bdi x\b|\bakun x\b|\bx kpu\b", text):
        platforms = []  # huruf "x" saja belum tentu berarti platform X
    wants = set()
    if "subang" in text:
        wants.add("KPU Kabupaten Subang")
    if re.search(r"\bjabar\b|jawa barat|provinsi", text):
        wants.add("KPU Provinsi Jawa Barat")
    if re.search(r"\bkpu ri\b|\bkpu pusat\b|\bri\b|republik indonesia|nasional", text):
        wants.add("KPU RI")
    owners = wants or {"KPU RI", "KPU Provinsi Jawa Barat", "KPU Kabupaten Subang"}
    found = [a for a in SOCIAL_ACCOUNTS if a.owner in owners and (not platforms or a.platform in platforms)]
    missing = [p for p in platforms if not any(a.platform == p for a in found)]
    return found, missing


_HOST_ALIASES = {"twitter.com": "x.com", "threads.net": "threads.com"}


def _account_key(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    for prefix in ("www.", "m.", "mobile.", "web."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    host = _HOST_ALIASES.get(host, host)
    segments = [seg for seg in parts.path.split("/") if seg]
    if host == "youtube.com" and len(segments) >= 2 and segments[0] in ("channel", "c"):
        return host, "/".join(segments[:2]).lower()
    return host, (segments[0].lower() if segments else "")


_ACCOUNT_KEYS = {_account_key(a.url): a for a in SOCIAL_ACCOUNTS}
SOCIAL_SEARCH_DOMAINS = sorted({key[0] for key in _ACCOUNT_KEYS})


def official_social_account(url: str) -> SocialAccount | None:
    """Akun resmi pemilik URL postingan/halaman media sosial; None bila bukan akun resmi yang terdaftar.
    Dicocokkan dari host dan nama akun di path (mis. x.com/KPU_ID/status/..., tiktok.com/@kpu_ri/video/...).
    URL tanpa nama akun (mis. instagram.com/p/..., youtube.com/watch?v=...) tidak bisa dipastikan, jadi ditolak."""
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
            return None
        return _ACCOUNT_KEYS.get(_account_key(url))
    except (ValueError, TypeError):
        return None


def social_sources(accounts: list[SocialAccount]) -> list[Source]:
    return [Source(title=f"{a.platform} {a.owner}" + ("" if a.handle == a.owner else f" ({a.handle})"), url=a.url,
                   kind="layanan",
                   note="Akun media sosial resmi") for a in accounts]


def catalog() -> list[dict[str, str]]:
    services = [{"nama": s.name, "url": s.url, "fungsi": s.description} for s in SERVICES]
    socials = [{"nama": f"{a.platform} {a.owner} ({a.handle})", "url": a.url,
                "fungsi": "Akun media sosial resmi untuk pengumuman dan informasi terbaru"} for a in SOCIAL_ACCOUNTS]
    return services + socials
