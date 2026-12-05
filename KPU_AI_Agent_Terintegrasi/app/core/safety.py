"""Conservative data-minimization and source URL allowlisting.

Regexes are a baseline only; do NOT treat them as a complete DLP solution.
"""
import re
from urllib.parse import urlsplit

_EMAIL = re.compile(r"\b[\w.+-]+\s*(?:@|\(at\)|\[at\]|\s+at\s+)\s*[\w-]+(?:\s*(?:\.|\(dot\)|\[dot\]|\s+dot\s+)\s*[\w-]+)+\b",
                    re.IGNORECASE)
# 16 digit (NIK / No. KK), termasuk yang ditulis berkelompok dengan spasi, titik, atau tanda hubung.
_NIK = re.compile(r"(?<![\d.-])\d(?:[\s.-]?\d){15}(?![\d])")
# Nomor seluler Indonesia: 08.., 628.., +62 8.., (+62) 8.., boleh berspasi/titik/hubung.
_PHONE = re.compile(r"(?<![\d])(?:\(?\+?62\)?[\s.-]?|0)8(?:[\s.-]?\d){7,12}(?![\d])")
_PATTERNS = (_EMAIL, _NIK, _PHONE)


def contains_sensitive_identifiers(text: str) -> bool:
    return any(pattern.search(text) for pattern in _PATTERNS)


def redact_sensitive(text: str) -> str:
    """Samarkan NIK/No. KK, nomor telepon, dan email (lapis kedua sebelum teks disimpan di log)."""
    for pattern, label in ((_EMAIL, "[email]"), (_NIK, "[nomor identitas]"), (_PHONE, "[nomor telepon]")):
        text = pattern.sub(label, text)
    return text


def is_approved_source(url: str, allowed_hosts: list[str]) -> bool:
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname is not None
            and parsed.hostname.lower() in allowed_hosts
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
        )
    except ValueError:
        return False
