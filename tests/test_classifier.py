from testarena.classifier import classify
from testarena.page_inspector import PageInfo


def el(kind, **kw):
    return {"kind": kind, "tag": "input", "type": kind, "name": kw.get("name", ""), "id": "",
            "placeholder": kw.get("placeholder", ""), "label": kw.get("label", ""), "text": kw.get("text", ""),
            "href": kw.get("href", ""), "options": []}


def page(elements, url="https://ex.com/signin", title="Sign in", body=""):
    return PageInfo.from_raw({"url": url, "title": title, "elements": elements, "forms": 1,
                              "tables": 0, "modals": 0, "bodyText": body})


def test_login():
    assert classify(page([el("text", label="Username"), el("password"), el("button", text="Sign in")])) == "login"


def test_register():
    assert classify(page([el("email"), el("password"), el("password")], url="https://ex.com/register")) == "register"


def test_search():
    assert classify(page([el("search", placeholder="Search")], url="https://ex.com/", title="Home")) == "search"


def test_challenge():
    assert classify(page([], title="Just a moment...", body="Checking your browser")) == "challenge"


def test_fingerprint_is_stable():
    a = page([el("password")])
    b = page([el("password")])
    assert a.fingerprint == b.fingerprint
