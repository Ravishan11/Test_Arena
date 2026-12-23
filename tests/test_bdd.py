from testarena.confluence import html_to_text
from testarena.testcases import (PASSWORD, USERNAME, cases_from_rows, compile_case, looks_gherkin, parse_file,
                                 parse_step, parse_text)

FEATURE = '''Feature: Login
  Background:
    Given the user is on the login page

  @TC01
  Scenario: Successful login
    Given I am a registered user
    When I enter valid username and password
    And I click on the "Sign in" button
    Then I should be logged in
    And I should see "Hello demo"

  Scenario Outline: Invalid login
    When the user enters username "<user>" and password "<pass>"
    And clicks the "Sign in" button
    Then the user should see the error message "Invalid username or password"
    But the user should not be logged in

    Examples:
      | user  | pass |
      | demo  | nope |
      | ghost | x1   |
'''


def acts(c):
    return [(a["do"], a["target"], a["value"]) for a in c["actions"]]


def test_feature_file_background_tags_and_outline():
    cases = [compile_case(c) for c in parse_text(FEATURE)]
    assert [c["id"] for c in cases] == ["TC01", "SC02.1", "SC02.2"]
    assert all(not c["not_understood"] for c in cases)
    assert acts(cases[0]) == [("open_page", "login", ""), ("note", "", ""), ("fill", "username", USERNAME),
                              ("fill", "password", PASSWORD), ("click", "Sign in", "")]
    assert [(a["do"], a["value"], a["negate"]) for a in cases[0]["checks"]] == \
        [("verify_logged_in", "", False), ("verify_text", "Hello demo", False)]
    assert acts(cases[2])[1:3] == [("fill", "username", "ghost"), ("fill", "password", "x1")]
    assert cases[2]["title"] == "Invalid login [user=ghost, pass=x1]"
    assert cases[2]["checks"][-1]["do"] == "verify_logged_in" and cases[2]["checks"][-1]["negate"]


def test_then_in_the_middle_is_checked_in_place():
    c = compile_case(parse_text("Scenario: s\nGiven I am on the login page\nWhen I click \"Forgot\"\n"
                                "Then I should be on the forgot page\nWhen I press Enter\nThen I should see an error message")[0])
    assert [a["do"] for a in c["actions"]] == ["open_page", "click", "verify_page", "press"]
    assert [a["do"] for a in c["checks"]] == ["verify_error"]


def test_bdd_wording():
    assert [a["do"] for a in parse_step("Given I am logged in as admin")] == ["login"]
    assert [a["do"] for a in parse_step("Given the application is up")] == ["note"]
    assert [(a["do"], a["target"]) for a in parse_step("When the user clicks the \"Save\" button")] == [("click", "Save")]
    assert [(a["do"], a["value"]) for a in parse_step("And I have entered \"abc\" in the \"Search\" field")] == [("fill", "abc")]
    assert [(a["do"], a["negate"]) for a in parse_step("Then I should not see \"Admin\"")] == [("verify_text", True)]
    assert [(a["do"], a["target"]) for a in parse_step("Then I should see the dashboard page")] == [("verify_page", "dashboard")]


def test_excel_given_when_then_columns():
    rows = [["Scenario", "Given", "When", "Then"],
            ["Login ok", "I am on the login page", "I enter valid username\nAnd I enter valid password\nAnd I click \"Sign in\"",
             "I should see \"Hello demo\""]]
    c = compile_case(cases_from_rows(rows)[0])
    assert acts(c)[0] == ("open_page", "login", "") and acts(c)[-1] == ("click", "Sign in", "")
    assert [a["value"] for a in c["checks"]] == ["Hello demo"]


def test_whole_scenario_in_one_cell_and_feature_upload():
    rows = [["ID", "Feature"], ["1", "Scenario: Login\nGiven I am on the login page\nThen I should see \"Sign in\""]]
    assert cases_from_rows(rows)[0]["title"] == "Login"
    assert parse_file("login.feature", FEATURE.encode())[0]["id"] == "TC01"


def test_confluence_code_block_with_gherkin():
    text, _ = html_to_text('<ac:structured-macro ac:name="code"><ac:plain-text-body><![CDATA[Scenario: A\n'
                           'Given I am on the login page\nThen I should see "Sign in"]]></ac:plain-text-body></ac:structured-macro>')
    assert looks_gherkin(text) and parse_text(text)[0]["title"] == "A"
