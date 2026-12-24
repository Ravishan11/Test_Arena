"""BDD features and automation scripts built from a finished run (the BDD / Automation scripts tabs)."""
import json

import pytest

from testarena.export import LANGUAGES, export_run, scenarios
from testarena.testcases import compile_case

URL = "https://shop.example.com/login"
SECRET_USER, SECRET_PW = "real.person@corp.com", "S3cret-Pa55"


def _result(cid, name, kind, data, status="PASS", steps=None, expected="-"):
    return {"case": {"id": cid, "name": name, "expected": expected, "kind": kind, "page_url": URL,
                     "page_type": "login", "depth": "main", "source": "pack", "data": data},
            "status": status, "actual": "", "steps": steps or [f"Opened {URL} (HTTP 200)"]}


def _auto_report():
    return {"meta": {"run_id": "r1", "start_url": URL}, "results": [
        _result("P1-G01", "The page opens without a server error", "check", {"check": "status"}),
        _result("P1-TC01", "Login with the correct username and password", "login",
                {"mode": "valid", "user": "***", "pw": "***", "real_user": True}),
        _result("P1-TC02", "Login with a wrong password", "login", {"mode": "negative", "user": "***", "pw": "***"}),
        _result("P1-TC10", "Login with special characters", "login", {"mode": "negative", "user": "x", "pw": "***"}),
        _result("P1-SEC01", "The login page uses HTTPS", "check", {"check": "https"}),
        _result("P1-G04", "Links on this page are not broken", "check", {"check": "links"}),
        _result("P1-TC08", "Login with only spaces", "login", {"mode": "negative", "user": "   ", "pw": "***"}),
        _result("P1-LL01", "Empty login shows Required", "consultant",
                {"item": {"id": "LL01", "action": "click", "target": "Login", "value": "",
                          "check": {"type": "text_appears", "value": "Required"}}}),
    ]}


def test_one_feature_per_kind_of_testing():
    out = scenarios(_auto_report())
    suites = [s.suite for s in out]
    assert suites == sorted(suites, key=["basic", "functional", "security", "links", "edge", "ai", "user"].index)
    from testarena.export import bdd_features
    feats = {f["title"]: f for f in bdd_features(out, {"run_id": "r1", "start_url": URL})}
    assert set(feats) == {"Basic checks", "Main functional testing", "Security checks", "Links and images",
                          "Edge cases", "AI-suggested tests"}
    assert "Scenario: Login with the correct username and password" in feats["Main functional testing"]["text"]
    assert "When I enter the valid username as the username" in feats["Main functional testing"]["text"]
    assert 'Then I should see "Required"' in feats["AI-suggested tests"]["text"]
    assert feats["Security checks"]["filename"] == "security_checks.feature"


def test_scripts_never_contain_credentials_and_use_env(tmp_path):
    (tmp_path / "report.json").write_text(json.dumps(_auto_report()), encoding="utf-8")
    e = export_run(tmp_path)
    assert set(e["scripts"]) == set(LANGUAGES)
    for lang, s in e["scripts"].items():
        assert SECRET_USER not in s["text"] and SECRET_PW not in s["text"]
        assert "TEST_USERNAME" in s["text"] and "TEST_PASSWORD" in s["text"], lang


def test_python_script_compiles_and_has_a_test_per_result(tmp_path):
    (tmp_path / "report.json").write_text(json.dumps(_auto_report()), encoding="utf-8")
    src = export_run(tmp_path)["scripts"]["python"]["text"]
    compile(src, "test_testarena.py", "exec")
    assert src.count("\ndef test_") == len(_auto_report()["results"])
    assert 'fill_username(page, "   ")' in src                   # edge case keeps its exact input
    assert "expect_no_popup(page)" in src                       # injection test checks for a pop-up


def test_javascript_gets_real_functions_for_page_checks(tmp_path):
    # Node's Playwright only evaluates a string (gives undefined); the other languages call it.
    (tmp_path / "report.json").write_text(json.dumps(_auto_report()), encoding="utf-8")
    scripts = export_run(tmp_path)["scripts"]
    for lang in ("javascript", "typescript"):
        assert 'const ERROR_JS = pageFn("' in scripts[lang]["text"]
        assert "«" not in scripts[lang]["text"]
    assert "const pageFn = (source: string)" in scripts["typescript"]["text"]
    assert 'static final String ERROR_JS = "' in scripts["java"]["text"]


def test_my_test_cases_become_given_when_then_and_scripts(tmp_path):
    case = {"id": "TC01", "title": "Login with valid details",
            "steps": ["I am on the login page", "I enter valid username and password", 'I click "Log in"'],
            "expected": ["I should be logged in", 'I should see "Dashboard"']}
    report = {"meta": {"run_id": "r2", "start_url": URL}, "results": [{
        "case": {"id": "TC01", "name": case["title"], "expected": "; ".join(case["expected"]), "kind": "scripted",
                 "page_url": URL, "page_type": "test case", "source": "user", "data": {"steps": case["steps"]}},
        "status": "PASS", "actual": "", "steps": []}]}
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    (tmp_path / "cases.json").write_text(json.dumps([compile_case(case)]), encoding="utf-8")
    e = export_run(tmp_path)
    text = e["features"][0]["text"]
    assert e["features"][0]["title"] == "My test cases"
    assert "    Given I am on the login page\n    When I enter valid username and password\n    And I click" in text
    assert "    Then I should be logged in\n    And I should see \"Dashboard\"" in text
    py = e["scripts"]["python"]["text"]
    assert 'go_to_page(page, "login")' in py                    # "I am on the login page": only clicks if not there
    assert 'fill_username(page, env("TEST_USERNAME"))' in py
    assert 'expect_text(page, "Dashboard", True)' in py


def test_unreadable_step_is_skipped_not_silently_passed(tmp_path):
    case = {"id": "TC09", "title": "Odd", "steps": ["Do the frobnication dance"], "expected": ["it works"]}
    report = {"meta": {"run_id": "r3", "start_url": URL}, "results": [{
        "case": {"id": "TC09", "name": "Odd", "expected": "it works", "kind": "scripted", "page_url": URL,
                 "page_type": "test case", "source": "user", "data": {"steps": case["steps"]}},
        "status": "SKIPPED", "actual": "", "steps": []}]}
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    (tmp_path / "cases.json").write_text(json.dumps([compile_case(case)]), encoding="utf-8")
    py = export_run(tmp_path)["scripts"]["python"]["text"]
    assert "pytest.skip(" in py and "frobnication" in py


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "RUNS_DIR", tmp_path)
    (tmp_path / "r1").mkdir()
    (tmp_path / "r1" / "report.json").write_text(json.dumps(_auto_report()), encoding="utf-8")
    return app_module.app.test_client()


def test_export_endpoint(client):
    j = client.get("/api/run/r1/export").get_json()
    assert j["tests"] == 8 and len(j["features"]) == 6 and j["scripts"]["java"]["filename"] == "TestArenaTest.java"
    assert client.get("/api/run/missing/export").status_code == 404
    assert client.get("/api/run/..%2Fx/export").status_code == 404


def test_generated_bdd_reads_back_in_tab_2(tmp_path):
    """Every step of the exported features is understood by the tab 2 reader, with the same values."""
    from testarena.testcases import parse_text
    rep = _auto_report()
    rep["results"].append(_result("P1-S03", "Search with special characters", "search", {"term": "x"}))
    (tmp_path / "report.json").write_text(json.dumps(rep), encoding="utf-8")
    text = "\n".join(f["text"] for f in export_run(tmp_path)["features"])
    cases = [compile_case(c) for c in parse_text(text)]
    assert cases and not [c["id"] for c in cases if c["not_understood"]]
    acts = [(a["do"], a["target"], a["value"]) for c in cases for a in c["actions"]]
    assert ("search", "", "<>\"'%;()&+") in acts
    assert ("fill", "username", "   ") in acts and ("fill", "password", "Wrong_Pass_93!") in acts


def test_click_prefers_buttons_over_text(tmp_path):
    # A "Login" heading above a "Login" button: the button must be clicked, in every language.
    (tmp_path / "report.json").write_text(json.dumps(_auto_report()), encoding="utf-8")
    scripts = export_run(tmp_path)["scripts"]
    assert "for loc in kinds:" in scripts["python"]["text"]
    assert "for (const loc of kinds)" in scripts["javascript"]["text"]
    assert "for (Locator loc : kinds)" in scripts["java"]["text"]
    assert "foreach (var loc in kinds)" in scripts["csharp"]["text"]
