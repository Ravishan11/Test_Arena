import json

from testarena import ai_writer
from testarena.consultant import Consultant
from testarena.knowledge import Brain
from testarena.page_inspector import PageInfo

ABOUT_WRONG = {"id": "LL01", "name": "Open About", "expected": "x", "action": "click", "target": "About", "value": "",
               "check": {"type": "url_contains", "value": "contact"}}
REG = {"id": "LL02", "name": "Register greets", "expected": "x", "action": "click", "target": "Register", "value": "",
       "check": {"type": "text_appears", "value": "Welcome aboard"}}


class FakeAI:
    name = "fake"

    def __init__(self, answer):
        self.answer, self.asked = answer, 0

    def ask(self, system, user):
        self.asked += 1
        return self.answer

    def close(self):
        pass


def _info():
    return PageInfo.from_raw({"url": "https://s.test/", "title": "Home", "elements": [
        {"kind": "link", "text": "About"}, {"kind": "link", "text": "Register"}], "forms": 0, "tables": 0, "modals": 0,
        "bodyText": "About Register"})


def _setup(tmp_path, answer):
    brain = Brain(tmp_path)
    brain.merge_consultant_plan("sig", [ABOUT_WRONG, REG], {"page_type": "content"})
    c = Consultant(brain, "cli", lambda: None, lambda m: None)
    c.transport = FakeAI(answer)
    return brain, c


def test_wrong_memory_is_fixed_and_bug_is_remembered(tmp_path):
    answer = json.dumps([
        {"id": "LL01", "verdict": "test_wrong", "reason": "About opens /about",
         "fixed": {"name": "Open About", "action": "click", "target": "About",
                   "check": {"type": "url_contains", "value": "about"}}},
        {"id": "LL02", "verdict": "site_bug", "reason": "no greeting"}])
    brain, c = _setup(tmp_path, answer)
    got = c.recheck(_info(), "content", False, "sig", [(ABOUT_WRONG, "Address is /about"), (REG, "not shown")])
    v = {g["item"]["id"]: g for g in got}
    assert v["LL01"]["verdict"] == "test_wrong" and v["LL01"]["fixed"]["check"]["value"] == "about"
    assert v["LL02"]["verdict"] == "site_bug"
    brain.replace_item("sig", ABOUT_WRONG, v["LL01"]["fixed"], "About opens /about")
    items = brain.get_consultant_plan("sig")["items"]
    assert [i["check"]["value"] for i in items] == ["about", "Welcome aboard"]
    assert items[0]["fixed_from"] == "Open About"

    # the same failure again: the remembered verdict is used, the AI is not asked
    asked = c.transport.asked
    again = c.recheck(_info(), "content", False, "sig", [(REG, "not shown")])
    assert again[0]["verdict"] == "site_bug" and again[0]["from_memory"] and c.transport.asked == asked


def test_no_ai_chosen_means_no_recheck(tmp_path):
    brain = Brain(tmp_path)
    c = Consultant(brain, "none", lambda: None, lambda m: None)
    assert c.recheck(_info(), "content", False, "sig", [(REG, "not shown")]) == []


def test_risky_fix_is_refused(tmp_path):
    answer = json.dumps([{"id": "LL01", "verdict": "test_wrong", "reason": "r",
                          "fixed": {"name": "Delete the account", "action": "click", "target": "Delete account"}}])
    brain, c = _setup(tmp_path, answer)
    got = c.recheck(_info(), "content", False, "sig", [(ABOUT_WRONG, "x")])
    assert got[0]["verdict"] == "test_wrong" and got[0]["fixed"] is None


def test_ai_written_case_correction_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(ai_writer, "CACHE_DIR", tmp_path)
    ai_writer._store("k1", [{"id": "TC01", "title": "t", "steps": ["Click \"Sign up\""], "expected": []}], "w")
    t = FakeAI(json.dumps({"verdict": "test_wrong", "reason": "It is called Register",
                           "fixed": {"title": "t", "steps": ["Click \"Register\""], "expected": []}}))
    verdict, reason, fixed = ai_writer.recheck_case(t, {"id": "TC01", "title": "t", "steps": ["Click \"Sign up\""]},
                                                    "not found", {"clickables": ["Register"]}, lambda m: None)
    assert verdict == "test_wrong" and fixed["steps"] == ['Click "Register"'] and fixed["id"] == "TC01"
    ai_writer.update_cached("k1", "TC01", fixed)
    assert ai_writer._cached("k1")[0]["steps"] == ['Click "Register"']
