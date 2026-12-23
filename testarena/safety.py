"""Safety rules: what the bot must never click, and what it must never send to an LLM."""
import re
from urllib.parse import urlparse

DESTRUCTIVE_RE = re.compile(
    r"\b(delete|remove|erase|log\s*-?\s*out|sign\s*-?\s*out|log\s*off|unsubscribe|deactivate|"
    r"close\s+(my\s+)?account|cancel|pay|payment|purchase|buy|checkout|check\s*out|place\s+order|"
    r"confirm\s+(booking|order|purchase|payment)|book\s+now|reserve|transfer|withdraw|"
    r"send\s+money|donate|subscribe\s+now|reset\s+all)\b", re.I)

DESTRUCTIVE_URL_RE = re.compile(
    r"(log-?out|sign-?out|logoff|delete|remove|unsubscribe|deactivate|checkout|payment|/pay\b|cancel)", re.I)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LONG_NUM_RE = re.compile(r"\b\d[\d\s-]{5,}\d\b")
_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_\-]{24,}\b")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f`]")


def is_destructive(text: str) -> bool:
    return bool(text) and bool(DESTRUCTIVE_RE.search(text))


def is_destructive_url(url: str) -> bool:
    if not url:
        return False
    p = urlparse(url)
    return bool(DESTRUCTIVE_URL_RE.search(f"{p.path}?{p.query}"))


def redact(text: str) -> str:
    text = _EMAIL_RE.sub("[email]", text or "")
    text = _LONG_NUM_RE.sub("[number]", text)
    return _TOKEN_RE.sub("[token]", text)


def clean_for_prompt(text: str, max_len: int = 60) -> str:
    """Make page text safe to put in an LLM prompt: no control chars, no personal data, short."""
    text = _CTRL_RE.sub(" ", text or "")
    text = " ".join(redact(text).split())
    return text[:max_len]
