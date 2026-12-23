"""The brain must learn: ask the LLM once per kind of page, reuse what fits, borrow across sites,
keep what works and forget what never fits."""
from testarena.consultant import Consultant, fits, signature
from testarena.knowledge import Brain
from tests.test_classifier import el, page

ITEMS = [
    {"name": "Open the forgot link", "action": "click", "target": "Forgot your password?",
     "check": {"type": "url_contains", "value": "forgot"}},
    {"name": "Type a username", "action": "fill", "target": "Username", "value": "x",
     "check": {"type": "field_value", "value": "x"}},
    {"name": "Click Login empty", "action": "click", "target": "Login", "check": {"type": "stays_responsive"}},
    {"name": "Click Help", "action": "click", "target": "Help", "check": {"type": "stays_responsive"}},
]


class FakeLLM:
    name = "fake"

    def __init__(self):
        self.calls = 0

    def ask(self, system, user):
        self.calls += 1
        import json
        return json.dumps(ITEMS)

    def close(self):
        pass


def login(url="https://a.com/login", extra=()):
    return page([el("text", label="Username"), el("password"), el("button", text="Login"), *extra],
                url=url, body="Login\nForgot your password?")


def consultant(tmp_path):
    c = Consultant(Brain(root=tmp_path), "cli", lambda: None, lambda m: None)
    c.transport = FakeLLM()
    return c


def test_fits_uses_labels_and_clickable_text():
    info = login()
    assert fits(ITEMS[0], info)            # plain clickable text in the page body
    assert fits(ITEMS[1], info) and fits(ITEMS[2], info)
    assert not fits(ITEMS[3], info)        # no 'Help' on this page


def test_same_kind_of_page_is_asked_only_once(tmp_path):
    c = consultant(tmp_path)
    items1, src1, _ = c.plan(login(), "login", False)
    # another login page on the same site with an extra element type: still the same kind of page
    items2, src2, _ = c.plan(login("https://a.com/admin/login", extra=[el("checkbox", label="Remember")]),
                             "login", False)
    assert (src1, src2) == ("llm", "brain") and c.transport.calls == 1
    assert len(items2) == 3                 # only the tests that fit; 'Help' is not on the page


def test_signature_ignores_element_details():
    a = login()
    b = login(extra=[el("date", label="When"), el("checkbox", label="Remember")])
    assert signature(a, "login") == signature(b, "login")


def test_new_answers_are_added_not_replaced(tmp_path):
    b = Brain(root=tmp_path)
    b.merge_consultant_plan("s", ITEMS[:2], {"page_type": "login"})
    b.merge_consultant_plan("s", ITEMS[1:], {"page_type": "login"})
    assert [i["name"] for i in b.get_consultant_plan("s")["items"]] == [i["name"] for i in ITEMS]


def test_borrows_from_another_site(tmp_path):
    c = consultant(tmp_path)
    c.plan(login("https://a.com/login"), "login", False)
    items, src, _ = c.plan(login("https://b.com/signin"), "login", False)
    assert src == "brain" and c.transport.calls == 1 and len(items) == 3


def test_asks_again_when_too_few_remembered_tests_fit(tmp_path):
    c = consultant(tmp_path)
    c.plan(login(), "login", False)
    other = page([el("password"), el("button", text="Continue")], url="https://a.com/login2",
                 title="Sign in", body="")
    c.plan(other, "login", False)
    assert c.transport.calls == 2


def test_tests_that_never_fit_are_dropped_and_working_ones_move_up(tmp_path):
    b = Brain(root=tmp_path)
    b.merge_consultant_plan("s", ITEMS, {"page_type": "login"})
    for _ in range(3):
        b.record_item_results("s", [(ITEMS[3], "SKIPPED"), (ITEMS[2], "PASS")])
    names = [i["name"] for i in b.get_consultant_plan("s")["items"]]
    assert "Click Help" not in names and names[0] == "Click Login empty"
