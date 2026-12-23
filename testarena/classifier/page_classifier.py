"""Module 3 - Page Classifier: names the page type from the inspector's signals."""
import re
from urllib.parse import urlparse

from ..page_inspector import TEXT_KINDS, PageInfo

CHALLENGE_RE = re.compile(
    r"verify (you are|you're) (a )?human|are you a robot|captcha|just a moment|"
    r"checking your browser|access denied|attention required|security checkpoint|"
    r"(failed to |verifying |verify )(verify )?your browser|ddos protection|bot protection|"
    r"request (has been )?blocked|please enable (javascript and )?cookies", re.I)


def classify(info: PageInfo) -> str:
    if CHALLENGE_RE.search(f"{info.title}\n{info.body_text[:1500]}") and len(info.elements) < 15:
        return "challenge"
    f = info.flags
    path = urlparse(info.url).path.lower()
    if f.get("has_register"):
        return "register"
    if info.of_kind("password"):
        return "login"
    if re.search(r"forgot|reset|recover", f"{path} {info.title.lower()}") and f.get("has_email_field"):
        return "password_reset"
    if f.get("has_search"):
        return "search"
    if f.get("has_auth_marker") or re.search(r"dashboard|/account|/profile", path):
        return "dashboard"
    if info.forms and len(info.of_kind(*TEXT_KINDS)) >= 2:
        return "form"
    return "content" if info.elements else "unknown"
