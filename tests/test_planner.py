from testarena.config import RunOptions
from testarena.planner import build
from tests.test_classifier import el, page


def login_page():
    return page([el("text", label="Username"), el("password"), el("button", text="Sign in")])


def test_no_credentials_skips_happy_path_and_runs_it_first():
    cases = build(login_page(), "login", RunOptions(start_url="https://ex.com"), 1)
    assert cases[0].id == "P1-TC01" and "skip_reason" in cases[0].data


def test_safe_mode_keeps_real_username_out_of_extra_negatives():
    opts = RunOptions(start_url="https://ex.com", username="real@user.com", password="pw")
    cases = {c.id.split("-")[1]: c for c in build(login_page(), "login", opts, 1)}
    assert cases["TC02"].data["user"] == "real@user.com"
    assert cases["TC06"].data["user"] != "real@user.com"


def test_real_username_is_masked_in_report_but_fake_ones_are_not():
    opts = RunOptions(start_url="https://ex.com", username="real@user.com", password="pw")
    cases = {c.id.split("-")[1]: c for c in build(login_page(), "login", opts, 1)}
    assert cases["TC01"].public()["data"]["user"] == "***"
    assert cases["TC01"].data["user"] == "real@user.com"          # still used for the actual login
    assert cases["TC03"].public()["data"]["user"].startswith("ta.nouser.")


def test_main_depth_excludes_extended():
    cases = build(login_page(), "login", RunOptions(start_url="https://ex.com", depth="main"), 1)
    assert all(c.depth == "main" for c in cases)
