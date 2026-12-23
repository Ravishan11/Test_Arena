from testarena.classifier import classify
from testarena.config import SUITES, RunOptions
from testarena.planner import build
from testarena.test_packs import packs_for
from tests.test_classifier import el, page


def codes(cases):
    return {c.id.split("-", 1)[1] for c in cases}


def login_page():
    return page([el("text", label="Username"), el("password"), el("button", text="Sign in"),
                 el("link", text="Forgot password?", href="https://ex.com/forgot")])


def test_every_template_belongs_to_a_known_suite():
    flags = {"has_dropdowns": True, "has_search": True, "has_data_form": True, "has_forgot_link": True}
    for ptype in ("login", "register", "password_reset", "search", "form", "content"):
        for t in packs_for(ptype, flags):
            assert t["suite"] in SUITES, (ptype, t["code"])


def test_only_chosen_suites_run():
    opts = RunOptions(start_url="https://ex.com", suites=frozenset({"basic"}))
    assert codes(build(login_page(), "login", opts, 1)) == {"G01", "G02", "G03"}


def test_correct_login_always_runs_when_credentials_given():
    opts = RunOptions(start_url="https://ex.com", username="u", password="p", suites=frozenset({"basic"}))
    assert "TC01" in codes(build(login_page(), "login", opts, 1))


def test_security_suite_has_injection_mask_and_https():
    opts = RunOptions(start_url="https://ex.com", suites=frozenset({"security"}))
    assert {"TC10", "TC11", "SEC01"} <= codes(build(login_page(), "login", opts, 1))


def test_forgot_password_link_is_tested_on_login_page():
    opts = RunOptions(start_url="https://ex.com", suites=frozenset({"functional"}))
    assert "TC13" in codes(build(login_page(), "login", opts, 1))


def test_search_page_with_contact_form_gets_both_packs():
    info = page([el("search", placeholder="Search"), el("text", name="name"), el("email", name="email")],
                url="https://ex.com/contact", title="Contact")
    opts = RunOptions(start_url="https://ex.com", suites=frozenset({"functional"}))
    got = codes(build(info, classify(info), opts, 1))
    assert {"S01", "F01"} <= got


def test_custom_dropdown_counts_as_dropdown():
    info = page([el("combobox", text="-- Select --")], url="https://ex.com/admin", title="Admin")
    opts = RunOptions(start_url="https://ex.com", suites=frozenset({"functional"}))
    assert "D01" in codes(build(info, classify(info), opts, 1))


def test_clickable_forgot_text_on_login_page_is_tested():
    info = page([el("text", label="Username"), el("password"), el("button", text="Login")],
                body="Login\nForgot your password?")
    opts = RunOptions(start_url="https://ex.com", suites=frozenset({"functional"}))
    assert "TC13" in codes(build(info, "login", opts, 1))


def test_same_sidebar_search_box_has_the_same_key_on_every_page():
    from testarena.agent import search_box_key
    a = page([el("text", placeholder="Search"), el("link", text="Admin")], url="https://ex.com/admin", title="A")
    b = page([el("text", placeholder="Search"), el("select")], url="https://ex.com/pim", title="B")
    c = page([el("text", placeholder="Search"), el("select")], url="https://other.com/pim", title="B")
    assert search_box_key(a) == search_box_key(b) != search_box_key(c)
    assert search_box_key(page([el("text", label="Name")], url="https://ex.com/x", title="X")) is None


def test_vercel_checkpoint_is_a_challenge():
    info = page([], url="https://ex.com/", title="Vercel Security Checkpoint",
                body="Failed to verify your browser\nCode 21")
    assert classify(info) == "challenge"
