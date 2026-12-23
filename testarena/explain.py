"""Module 10 - Explainer: one plain-English sentence per result, and whose problem it is."""
from .models import ERROR, FAIL, INCONCLUSIVE, PASS, SKIPPED, SMOKE

BLAME_LABELS = {"none": "", "website": "Website issue", "test_bot": "Test-bot issue",
                "config": "Check your setup / credentials", "needs_review": "Needs a human look"}


def explain(r):
    s, c = r.signals or {}, r.case
    if r.status == PASS:
        return "Worked as expected.", "none"
    if r.status == SMOKE:
        return ("The bot did it and the page kept working, but there was nothing specific to check, "
                "so it is not counted as a pass."), "needs_review"
    if r.status == SKIPPED:
        if s.get("safety_block"):
            return f"Not run on purpose: {r.actual}", "none"
        if s.get("lockout"):
            return f"Not run: {r.actual}", "config"
        if s.get("missing"):
            return f"Not run: {r.actual}", "test_bot"
        return f"Not run: {r.actual}", "none"
    if r.status == INCONCLUSIVE:
        return f"The bot could not tell for sure. {r.actual}", "needs_review"
    if r.status == ERROR:
        return f"The test bot itself had a problem: {r.actual}", "test_bot"
    # FAIL
    if s.get("lockout"):
        return ("The site says the account is locked or there were too many tries. Wait, or use a fresh "
                "test account."), "config"
    if c.kind == "login" and c.data.get("mode") == "valid":
        return ("The site did not accept the username and password you gave. Check them first; if they "
                "are right, the login is broken."), "config"
    if s.get("security"):
        return "Security problem: the site let someone in with wrong details.", "website"
    if s.get("site_problem") or s.get("http_status"):
        return r.actual, "website"
    if s.get("nav_error"):
        return f"The page could not be opened ({s['nav_error'][:100]}).", "needs_review"
    if s.get("missing"):
        return r.actual, "test_bot"
    return r.actual, "needs_review"
