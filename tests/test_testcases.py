import io
import zipfile

import pytest

from testarena.ai_writer import parse_cases
from testarena.confluence import ConfluenceError, html_to_text, page_ref
from testarena.testcases import (PASSWORD, USERNAME, WRONG_PASSWORD, cases_from_rows, compile_case, parse_expectation,
                                 parse_file, parse_step, parse_text)


def steps(line):
    return [(a["do"], a["target"], a["value"]) for a in parse_step(line)]


@pytest.mark.parametrize("line,want", [
    ("1. Launch the application", [("goto", "", "")]),
    ("Open https://x.com/login", [("goto", "", "https://x.com/login")]),
    ("Navigate to the login page", [("open_page", "login", "")]),
    ("Click on Sign In button", [("click", "Sign In", "")]),
    ("Click the 'Register' link", [("click", "Register", "")]),
    ('Enter "a@b.com" in the Email field', [("fill", "username", "a@b.com")]),
    ("Enter Password as Test@123", [("fill", "password", "Test@123")]),
    ("Enter valid username and password", [("fill", "username", USERNAME), ("fill", "password", PASSWORD)]),
    ("Type invalid password", [("fill", "password", WRONG_PASSWORD)]),
    ("Leave the password field empty", [("fill", "password", "")]),
    ("Select 'India' from the Country dropdown", [("select", "Country", "India")]),
    ("Check the Remember me checkbox", [("check", "Remember me", "")]),
    ("Press Enter", [("press", "", "Enter")]),
    ("Login with valid credentials", [("login", "", "valid")]),
    ("Login with invalid password", [("login", "", "invalid")]),
    ("Go to Contact Us", [("open_page", "Contact Us", "")]),
])
def test_steps_understood(line, want):
    assert steps(line) == want


def test_unclear_step_is_not_guessed():
    assert parse_step("Do the thing with the about stuff") is None


@pytest.mark.parametrize("line,want", [
    ("Dashboard page is displayed", [("verify_page", "Dashboard", "", False)]),
    ("User should be logged in successfully", [("verify_logged_in", "", "", False)]),
    ("User should not be able to login", [("verify_logged_in", "", "", True)]),
    ("Error message 'Invalid credentials' is displayed", [("verify_text", "", "Invalid credentials", False)]),
    ("An error message should be displayed", [("verify_error", "", "", False)]),
    ("URL should contain /dashboard", [("verify_url", "", "/dashboard", False)]),
    ("Login button should be disabled", [("verify_enabled", "Login", "", True)]),
    ('User is logged in and "Hello demo" is displayed',
     [("verify_logged_in", "", "", False), ("verify_text", "", "Hello demo", False)]),
    ('"Terms and conditions" is displayed', [("verify_text", "", "Terms and conditions", False)]),
])
def test_expectations(line, want):
    assert [(a["do"], a["target"], a["value"], a["negate"]) for a in parse_expectation(line)] == want


def test_vague_expectation_goes_to_a_human():
    c = compile_case({"id": "X", "title": "t", "steps": ["Click Login"], "expected": ["The system behaves correctly"]})
    assert c["checks"][0]["do"] == "manual" and not c["not_understood"]


def test_logged_in_precondition_adds_a_login():
    c = compile_case({"id": "X", "title": "t", "precondition": "User is logged in", "steps": ["Click Candidates"],
                      "expected": []})
    assert [a["do"] for a in c["actions"]] == ["login", "click"]


def test_pasted_blocks():
    got = parse_text("TC01: Login\nSteps:\n1. Open the login page\n2. Click Login\nExpected: User is logged in\n\n"
                     "TC02 - Wrong\nSteps: 1. Enter \"x\" in \"Email\" 2. Click Login\nExpected result: An error message is displayed")
    assert [(c["id"], c["title"], len(c["steps"]), len(c["expected"])) for c in got] == \
        [("TC01", "Login", 2, 1), ("TC02", "Wrong", 2, 1)]


def test_csv_and_continuation_rows():
    csv = ("Test Case ID,Title,Steps,Expected Result,Actual Result\n"
           "TC1,Login,\"1. Open the login page\n2. Click Login\",User is logged in,\n"
           ",,3. Click Candidates,Candidates page is displayed,\n")
    got = parse_file("cases.csv", csv.encode())
    assert len(got) == 1 and len(got[0]["steps"]) == 3 and len(got[0]["expected"]) == 2


def test_xlsx_without_extra_library():
    shared = ["ID", "Scenario", "Test Steps", "Expected Result", "X1", "Open", "Click Login", "User is logged in"]
    sst = "".join(f"<si><t>{s}</t></si>" for s in shared)
    cell = lambda ref, i: f'<c r="{ref}" t="s"><v>{i}</v></c>'
    sheet = (f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
             f'<row r="1">{cell("A1", 0)}{cell("B1", 1)}{cell("C1", 2)}{cell("D1", 3)}</row>'
             f'<row r="2">{cell("A2", 4)}{cell("B2", 5)}{cell("C2", 6)}{cell("D2", 7)}</row></sheetData></worksheet>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">{sst}</sst>')
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    got = parse_file("t.xlsx", buf.getvalue())
    assert got[0]["id"] == "X1" and got[0]["steps"] == ["Click Login"] and got[0]["expected"] == ["User is logged in"]


def test_confluence_links():
    assert page_ref("https://a.atlassian.net/wiki/spaces/QA/pages/123/Login")[:2] == ("https://a.atlassian.net/wiki", "123")
    assert page_ref("https://wiki.corp/pages/viewpage.action?pageId=77")[1] == "77"
    assert page_ref("https://wiki.corp/display/QA/Login+page")[2:] == ("QA", "Login page")
    with pytest.raises(ConfluenceError):
        page_ref("https://a.atlassian.net/wiki/x/AbCd")


def test_confluence_table_becomes_test_cases():
    text, tables = html_to_text("<h2>Cases</h2><table><tr><th>ID</th><th>Steps</th><th>Expected Result</th></tr>"
                                "<tr><td>C1</td><td><p>1. Open the login page</p><p>2. Click Login</p></td>"
                                "<td>User is logged in</td></tr></table>")
    got = cases_from_rows(tables[0])
    assert got[0]["id"] == "C1" and got[0]["steps"] == ["Open the login page", "Click Login"]
    assert "Cases" in text


def test_ai_cases_drop_risky_ones():
    got = parse_cases('```json\n[{"id": "A", "title": "ok", "steps": ["Click Login"], "expected": []},'
                      '{"id": "B", "title": "bad", "steps": ["Click Delete account"], "expected": []}]\n```')
    assert [c["id"] for c in got] == ["A"]


# ----- BDD written by the export reads back as the same test (pasted into tab 2) ------------------------
@pytest.mark.parametrize("line,want", [
    ('I search for "test"', [("search", "", "test")]),
    ("I search with the box left empty", [("search", "", "")]),
    ("I search for a 500-character text", [("search", "", "a" * 500)]),
    ('the user searches for “<>"\'%;()&+”', [("search", "", "<>\"'%;()&+")]),
    ('I enter "abc@x.com" as the username', [("fill", "username", "abc@x.com")]),
    ('I enter “<script>alert(1)</script>\'"--” as the username',
     [("fill", "username", "<script>alert(1)</script>'\"--")]),
    ("I enter nothing as the password", [("fill", "password", "")]),
    ("I enter only spaces as the username", [("fill", "username", "   ")]),
    ("I enter the valid username as the username", [("fill", "username", USERNAME)]),
    ("Enter username as admin", [("fill", "username", "admin")]),          # field first still works
])
def test_exported_steps_read_back(line, want):
    assert steps(line) == want


def test_bot_only_checks_go_to_a_person_not_a_fake_element_check():
    for line in ["no JavaScript errors appear while the page loads", "every link on the page opens a real page",
                 "the typed characters show as dots", "the page keeps working and no pop-up appears"]:
        assert parse_expectation(line) is None, line
    assert parse_step("I choose an option in each dropdown") is None
    assert [(a["do"], a["value"]) for a in parse_expectation('the page address starts with "https://"')] == \
        [("verify_url", "https://")]
