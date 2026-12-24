"""Turns a finished run into BDD feature text (one feature per kind of testing) and ready-to-run
automation scripts in several languages, so people can copy them into their own test project.

Everything is built from the run's report.json (and cases.json for tab-2 runs), so old runs work too.
Credentials are never written into a script: the login tests read TEST_USERNAME / TEST_PASSWORD.
All languages use Playwright, the same browser engine the bot uses, so they behave alike.
"""
import json
import re
from pathlib import Path
from urllib.parse import urlparse

from .config import SUITES
from .planner import WRONG_PW, WRONG_PW2
from .testcases import FAKE_USER, PASSWORD, USERNAME, WRONG_PASSWORD, compile_case
from .version import VERSION

LANGUAGES = {
    "python": {"label": "Python (Playwright + pytest)", "file": "test_testarena.py"},
    "java": {"label": "Java (Playwright + JUnit 5)", "file": "TestArenaTest.java"},
    "javascript": {"label": "JavaScript (Playwright Test)", "file": "testarena.spec.js"},
    "typescript": {"label": "TypeScript (Playwright Test)", "file": "testarena.spec.ts"},
    "csharp": {"label": "C# (Playwright + NUnit)", "file": "TestArenaTests.cs"},
}
AI_SUITE, USER_SUITE = "ai", "user"
SUITE_TITLES = {**{k: v[0] for k, v in SUITES.items()}, AI_SUITE: "AI-suggested tests", USER_SUITE: "My test cases"}
SUITE_NOTES = {**{k: v[1] for k, v in SUITES.items()},
               AI_SUITE: "extra tests an AI suggested for this kind of page",
               USER_SUITE: "your own test cases, as TestArena read them"}
FAKE = "ta.nouser.demo@example.com"


class Env(str):
    """A value read from an environment variable when the script runs (never written into the script)."""


USER, PW = Env("TEST_USERNAME"), Env("TEST_PASSWORD")
_PLACEHOLDERS = {USERNAME: USER, PASSWORD: PW, WRONG_PASSWORD: WRONG_PW, FAKE_USER: FAKE}
_LOGIN_VALUES = {"{valid_user}": USER, "{valid_user_or_fake}": USER, "{valid_user_safe}": FAKE, "{fake_user}": FAKE,
                 "{valid_pw}": PW, "{valid_pw_or_wrong}": PW, "{wrong_pw}": WRONG_PW, "{wrong_pw2}": WRONG_PW2}


def _templates() -> dict:
    """Pack templates by code (G01, TC02...), to know each test's suite and its unmasked inputs."""
    from .test_packs import forms, generic, search, sign_in
    every = (generic.cases({"has_dropdowns": True}) + sign_in.cases({"has_forgot_link": True}) + search.cases()
             + forms.form_cases() + forms.reset_cases())
    return {t["code"]: t for t in every}


# ----- one test -> scenario (Gherkin lines + script operations) ------------------------------------
def _say(v) -> str:
    """How a typed value reads in a Gherkin step."""
    if v == USER:
        return "the valid username"
    if v == PW:
        return "the valid password"
    if v == "":
        return "nothing"
    if not v.strip():
        return "only spaces"
    if len(v) > 60:
        return f"a {len(v)}-character text"
    # Gherkin has no escape for a quote inside a quoted value: a value holding " is written in curly quotes
    # (TestArena's reader takes both), so the step still reads back as exactly that value.
    return f"“{v}”" if '"' in v and "”" not in v else f'"{v}"'


def _one_line(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


class _Scenario:
    def __init__(self, r: dict, suite: str):
        c = r["case"]
        self.id, self.name, self.suite, self.url = c["id"], _one_line(c["name"]), suite, c["page_url"]
        self.status, self.reason = r.get("status", ""), _one_line(r.get("actual") or r.get("explanation"))
        self.gherkin, self.ops, self.skip = [], [], ""

    def g(self, kw, text):
        self.gherkin.append((kw, _one_line(text)))

    def op(self, name, *args):
        self.ops.append((name, *args))

    def note(self, text):
        self.ops.append(("#", _one_line(text)))


def _autonomous(sc: _Scenario, c: dict, tpl: dict | None, steps: list):
    data, url, kind = c.get("data") or {}, c["page_url"], c["kind"]
    check = data.get("check")
    sc.g("Given", f'I open "{url}"')
    if kind == "check" and check == "status":
        sc.g("Then", "the page opens without a server error")
        sc.op("expect_page_opens", url)
        return
    if kind == "check" and check == "js_errors":
        sc.g("Then", "no JavaScript errors appear while the page loads")
        sc.op("expect_no_js_errors", url)
        return
    sc.op("open_page", url)
    if kind == "check":
        if check == "title":
            sc.g("Then", "the page has a title in the browser tab")
            sc.op("expect_title", "", True)
        elif check == "links":
            sc.g("Then", "every link on the page opens a real page")
            sc.op("expect_links_ok", 15)
        elif check == "images":
            sc.g("Then", "no image on the page is broken")
            sc.op("expect_images_ok")
        elif check == "https":
            sc.g("Then", 'the page address starts with "https://"')
            sc.op("expect_https")
        elif check == "dropdowns":
            sc.g("When", "I choose an option in each dropdown")
            sc.g("Then", "the chosen option stays selected")
            sc.op("expect_dropdowns_work")
        elif check == "empty_submit":
            sc.g("When", "I click the submit button")          # nothing typed first: every field is still empty
            sc.g("Then", "an error message is shown")
            sc.op("submit_form")
            sc.op("expect_rejected", url)
        elif check == "reset_validation":
            v = (tpl or {}).get("data", {}).get("value", data.get("value", ""))
            sc.g("When", "I leave the email box empty" if v == "" else f"I enter {_say(v)} in the email box")
            sc.g("And", "I click the submit button")
            sc.g("Then", "an error message is shown")
            sc.g("And", "no reset email is sent")
            sc.op("fill_email", v)
            sc.op("submit_form")
            sc.op("expect_rejected", url)
        elif check == "forgot_link":
            m = next((re.search(r"Clicked '([^']+)'", s) for s in steps if re.search(r"Clicked '([^']+)'", s)), None)
            link = m.group(1) if m else "Forgot"
            sc.g("When", f'I click the "{link}" link')
            sc.g("Then", "a page asking for my email or username opens")
            sc.op("click", link)
            sc.op("expect_reset_page")
        else:
            sc.note(f"TestArena check '{check}' has no script version yet: {c.get('expected', '')}")
            sc.skip = f"The '{check}' check has no script version yet"
        return
    if kind == "search":
        term = (tpl or {}).get("data", {}).get("term", data.get("term", ""))
        sc.g("When", "I search with the box left empty" if term == "" else f"I search for {_say(term)}")
        sc.g("Then", "the page keeps working" + (" and no pop-up appears" if term and not term.isalnum() else ""))
        sc.op("search", term)
        sc.op("expect_page_works")
        return
    if kind == "login":
        tdata = (tpl or {}).get("data") or {}
        mode = tdata.get("mode", data.get("mode"))
        if mode == "mask":
            sc.g("When", "I type a password")
            sc.g("Then", "the typed characters show as dots")
            sc.op("fill_password", "Secret_Typing_123")
            sc.op("expect_password_masked")
            return
        user = _LOGIN_VALUES.get(tdata.get("user"), tdata.get("user", ""))
        pw = _LOGIN_VALUES.get(tdata.get("pw"), tdata.get("pw", ""))
        sc.g("When", f"I enter {_say(user)} as the username")
        sc.g("And", f"I enter {_say(pw)} as the password")
        if user == USER and mode != "valid":
            sc.note("Uses the real username with a wrong password: one failed sign-in attempt on that account.")
        sc.op("fill_username", user)
        sc.op("fill_password", pw)
        if mode == "enter":
            sc.g("And", "I press Enter")
            sc.op("press", "Enter")
        else:
            sc.g("And", "I click the sign-in button")
            sc.op("submit_login")
        if mode == "valid":
            sc.g("Then", "I should be logged in")
            sc.op("expect_logged_in", True)
        else:
            sc.g("Then", "I am not logged in")
            sc.op("expect_logged_in", False)
            if "<script>" in str(user):
                sc.g("And", "no pop-up appears")
                sc.op("expect_no_popup")
        return
    sc.note(f"Unknown test kind '{kind}'")
    sc.skip = "TestArena could not turn this test into script steps"


def _consultant(sc: _Scenario, c: dict):
    item = (c.get("data") or {}).get("item") or {}
    action, target, value = item.get("action", "observe"), item.get("target", ""), item.get("value", "")
    check = item.get("check") or {"type": "stays_responsive"}
    sc.g("Given", f'I open "{c["page_url"]}"')
    sc.op("open_page", c["page_url"])
    if action == "click" and target:
        sc.g("When", f'I click "{target}"')
        sc.op("click", target)
    elif action == "fill" and target:
        sc.g("When", f'I enter {_say(value)} in "{target}"')
        sc.op("fill", target, value)
    elif action == "select" and target:
        sc.g("When", f'I choose "{value}" in "{target}"')
        sc.op("select_option", target, value)
    ctype, cval = check.get("type"), str(check.get("value") or "")
    if ctype == "text_appears" and cval:
        sc.g("Then", f'I should see "{cval}"')
        sc.op("expect_text", cval, True)
    elif ctype == "url_contains" and cval:
        sc.g("Then", f'the address contains "{cval}"')
        sc.op("expect_url_contains", cval, True)
    elif ctype == "element_appears" and (cval or target):
        sc.g("Then", f'"{cval or target}" is shown')
        sc.op("expect_element", cval or target, True)
    elif ctype == "field_value" and target:
        sc.g("Then", f'"{target}" contains "{cval}"')
        sc.op("expect_field_value", target, cval)
    else:
        sc.g("Then", "the page keeps working")
        sc.op("expect_page_works")
    if item.get("expected"):
        sc.note(f"Expected: {item['expected']}")


_KW = re.compile(r"^\s*(given|when|then|and|but|\*)\s+", re.I)


def _value(v):
    return _PLACEHOLDERS.get(v, v)


def _scripted_ops(sc: _Scenario, a: dict, start_url: str, direct: dict):
    do, t, v, yes = a["do"], a.get("target", ""), a.get("value", ""), not a.get("negate")
    if do == "goto":
        sc.op("open_page", v or start_url)
    elif do == "fill":
        name = {"username": "fill_username", "password": "fill_password"}.get(t.lower())
        sc.op(name, _value(v)) if name else sc.op("fill", t, _value(v))
    elif do == "open_page":
        if not t or t.lower() in ("home", "homepage", "home page", "main", "start"):
            sc.op("open_page", start_url)
        elif t in direct:                     # in the run there was no link to it: the bot opened the address
            sc.op("open_page", direct[t])
        else:
            sc.op("go_to_page", t)
    elif do == "click":
        sc.op("click", t)
    elif do == "select":
        sc.op("select_option", t, _value(v))
    elif do in ("check", "uncheck"):
        sc.op("set_checked", t, do == "check")
    elif do == "press":
        if v == "back":
            sc.op("go_back")
        elif v == "reload":
            sc.op("reload")
        else:
            sc.op("press", v or "Enter")
    elif do == "wait":
        sc.op("wait_seconds", int(v) if str(v).isdigit() else 2)
    elif do == "scroll":
        sc.op("hover", t) if t else sc.op("scroll", v or "down")
    elif do == "hover":
        sc.op("hover", t)
    elif do == "search":
        sc.op("search", _value(v))
    elif do == "login":
        bad = v == "invalid"
        sc.op("fill_username", FAKE if bad else USER)
        sc.op("fill_password", WRONG_PW if bad else PW)
        sc.op("submit_login")
    elif do == "verify_url":
        sc.op("expect_url_contains", v, yes)
    elif do == "verify_title":
        sc.op("expect_title", v, yes)
    elif do == "verify_logged_in":
        sc.op("expect_logged_in", yes)
    elif do == "verify_enabled":
        sc.op("expect_enabled", t, yes)
    elif do == "verify_error":
        sc.op("expect_error", yes)
    elif do == "verify_text":
        sc.op("expect_text", v, yes)
    elif do == "verify_page":
        sc.op("expect_page", t, yes)
    elif do == "verify_element":
        sc.op("expect_element", t, yes)
    elif do == "manual":
        sc.note(f"Check by hand: {a['text']}")
    elif do == "unknown":
        sc.note(f"TestArena did not understand this step - write it yourself: {a['text']}")
        sc.skip = "Some steps could not be read: complete them, then remove this skip"
    else:
        sc.note(a.get("text", do))


# "I am on the login page", "the user is logged in": a starting state, so a Given step
_STATE = re.compile(r"^(i\s+am|i'm|i\s+have|the\s+user\s+(is|has)|user\s+(is|has)|a\s+user\s+(is|has))\b", re.I)


def _scripted(sc: _Scenario, c: dict, compiled: dict, start_url: str, steps_done: list):
    case = compiled.get(c["id"])
    if case is None:
        expected = [e for e in str(c.get("expected", "")).split("; ") if e and e != "-"]
        case = compile_case({"id": c["id"], "title": c["name"], "steps": (c.get("data") or {}).get("steps") or [],
                             "expected": expected})
    givens = [x for x in re.split(r"\r?\n", case.get("precondition") or "") if x.strip()]
    for line in givens:
        sc.g("Given", _KW.sub("", line))
    last = "Given" if givens else ""
    for line in case.get("steps") or []:
        kw, text = _KW.match(line), _KW.sub("", line)
        if kw and kw.group(1).lower() in ("given", "when", "then"):
            word = kw.group(1).title()
        elif last in ("", "Given") and _STATE.match(text):
            word = "Given"
        else:
            word = "When" if last in ("", "Given") else last
        sc.g("And" if word == last else word, text)
        last = word
    for i, line in enumerate(case.get("expected") or []):
        sc.g("Then" if i == 0 and last != "Then" else "And", _KW.sub("", line))
    direct = {m.group(1): m.group(2) for m in (re.search(r"No link to '(.+?)' - opened (\S+) directly", s)
                                               for s in steps_done) if m}
    actions = case.get("actions") or []
    if not (actions and actions[0]["do"] == "goto"):
        sc.op("open_page", start_url)
    for a in actions + (case.get("checks") or []):
        _scripted_ops(sc, a, start_url, direct)


def scenarios(report: dict, compiled_cases: list | None = None) -> list:
    tpl = _templates()
    compiled = {c["id"]: c for c in (compiled_cases or [])}
    start_url = (report.get("meta") or {}).get("start_url", "")
    out = []
    for r in report.get("results") or []:
        c = r["case"]
        code = c["id"].split("-", 1)[-1]
        if c["kind"] == "scripted":
            sc = _Scenario(r, USER_SUITE)
            _scripted(sc, c, compiled, start_url, r.get("steps") or [])
        elif c["kind"] == "consultant":
            sc = _Scenario(r, AI_SUITE)
            _consultant(sc, c)
        else:
            t = tpl.get(code)
            sc = _Scenario(r, (t or {}).get("suite", "functional"))
            _autonomous(sc, c, t, r.get("steps") or [])
        if not any(o[0] not in ("#", "open_page") for o in sc.ops) and not sc.skip:
            sc.skip = "No automatic check could be written for this test"
        out.append(sc)
    order = list(SUITE_TITLES)
    out.sort(key=lambda s: order.index(s.suite) if s.suite in order else len(order))
    return out


# ----- BDD ---------------------------------------------------------------------------------------
def _suites(scs: list) -> list:
    seen = []
    for s in scs:
        if s.suite not in seen:
            seen.append(s.suite)
    return seen


def _path(url: str) -> str:
    p = urlparse(url)
    return (p.path or "/") + (f"?{p.query}" if p.query else "")


def bdd_features(scs: list, meta: dict) -> list:
    out = []
    for key in _suites(scs):
        group = [s for s in scs if s.suite == key]
        many_pages = len({s.url for s in group}) > 1
        lines = [f"# Generated by TestArena {VERSION} from run {meta.get('run_id', '')}",
                 f"# Site: {meta.get('start_url', '')}", f"Feature: {SUITE_TITLES.get(key, key)}",
                 f"  {SUITE_NOTES.get(key, '')}", ""]
        for s in group:
            name = s.name + (f" - {_path(s.url)}" if many_pages else "")
            lines += [f"  @{re.sub(r'[^A-Za-z0-9_.-]', '_', s.id)} @{key}", f"  Scenario: {name}",
                      f"    # Last run: {s.status}" + (f" - {s.reason[:150]}" if s.status != "PASS" and s.reason else "")]
            lines += [f"    {kw} {text}" for kw, text in s.gherkin] or ["    # (no steps)"]
            lines.append("")
        slug = re.sub(r"[^a-z0-9]+", "_", SUITE_TITLES.get(key, key).lower()).strip("_")
        out.append({"suite": key, "title": SUITE_TITLES.get(key, key), "count": len(group),
                    "filename": f"{slug}.feature", "text": "\n".join(lines).rstrip() + "\n"})
    return out


# ----- scripts -----------------------------------------------------------------------------------
_JS = {
    "ERROR_JS": "() => { const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length); "
                "const sel = '[role=alert], .invalid-feedback, .field-validation-error, .text-danger, [class*=error i], "
                "[class*=invalid i], [class*=alert i]'; "
                "return [...document.querySelectorAll(sel)].some(e => vis(e) && (e.innerText || '').trim()) || "
                "[...document.querySelectorAll('[aria-invalid=true]')].some(vis) || "
                "[...document.querySelectorAll('input, select, textarea')].some(e => vis(e) && e.willValidate && !e.checkValidity()); }",
    "NO_PASSWORD_JS": "() => ![...document.querySelectorAll('input[type=password]')].some(e => e.offsetWidth || e.offsetHeight)",
    "PAGE_JS": "name => { const n = name.toLowerCase().replace(/[^a-z0-9]/g, ''); "
               "const h = [...document.querySelectorAll('h1, h2')].map(e => e.innerText).join(' '); "
               "return (location.href + ' ' + document.title + ' ' + h).toLowerCase().replace(/[^a-z0-9]/g, '').includes(n); }",
    "RESET_JS": "() => /forgot|reset|recover/i.test(location.href + ' ' + document.body.innerText) && "
                "[...document.querySelectorAll('input[type=email], input[type=text], input:not([type])')]"
                ".some(e => e.offsetWidth || e.offsetHeight)",
    "LINKS_JS": "() => [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href).filter(h => /^https?:/i.test(h) && "
                "!/log-?out|sign-?out|delete|remove|unsubscribe|cancel|checkout|pay/i.test(h)))]",
    "LOCAL_SITE": r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:|/|$)",
    "IMAGES_JS":"() => [...document.images].filter(i => i.src && i.complete && i.naturalWidth === 0).map(i => i.src)",
    "USER_CSS": "input[type=email], input[autocomplete=username], input[name*=user i], input[id*=user i], "
                "input[name*=email i], input[id*=email i], input[name*=login i], form:has(input[type=password]) input[type=text], "
                "form:has(input[type=password]) input:not([type])",
    "EMAIL_CSS": "input[type=email], input[name*=email i], input[id*=email i], input[name*=user i], input[type=text], "
                 "input:not([type])",
    "SEARCH_CSS": "input[type=search], input[name=q], input[name*=search i], input[id*=search i], "
                  "input[placeholder*=search i], [role=searchbox]",
}


def _lit(s) -> str:
    """A string literal valid in Python, Java, JavaScript, TypeScript and C#."""
    return json.dumps(str(s))


def _comment_safe(s) -> str:
    # a backslash in a Java comment can start a \u escape and break compilation
    return _one_line(s).replace("\\", "/").replace("*/", "* /")


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(w.title() for w in rest)


def _pascal(name: str) -> str:
    return "".join(w.title() for w in name.split("_"))


def _arg(a, lang) -> str:
    if isinstance(a, Env):
        return f'{"Env" if lang == "csharp" else "env"}({_lit(str(a))})'
    if isinstance(a, bool):
        return ("True" if a else "False") if lang == "python" else ("true" if a else "false")
    if isinstance(a, int):
        return str(a)
    return _lit(a)


def _call(op, lang) -> str:
    name, args = op[0], [_arg(a, lang) for a in op[1:]]
    if name == "#":
        return ("# " if lang == "python" else "// ") + _comment_safe(op[1])
    if lang == "python":
        return f"{name}({', '.join(['page'] + args)})"
    if lang in ("javascript", "typescript"):
        return f"await {_camel(name)}({', '.join(['page'] + args)});"
    if lang == "java":
        return f"{_camel(name)}({', '.join(args)});"
    return f"await {_pascal(name)}({', '.join(args)});"


def _skip(reason, lang) -> str:
    return {"python": f"pytest.skip({_lit(reason)})", "javascript": f"test.skip(true, {_lit(reason)});",
            "typescript": f"test.skip(true, {_lit(reason)});", "java": f"Assumptions.assumeTrue(false, {_lit(reason)});",
            "csharp": f"Assert.Ignore({_lit(reason)});"}[lang]


def _consts(lang) -> str:
    fmt = {"python": "{k} = {v}", "javascript": "const {k} = {v};", "typescript": "const {k} = {v};",
           "java": "    static final String {k} = {v};", "csharp": "    const string {k} = {v};"}[lang]
    out = []
    for k, v in _JS.items():
        # Python, Java and C# Playwright call a "() => ..." string as a function; Node's Playwright does not
        # (it only evaluates it, giving undefined), so JavaScript/TypeScript get real functions.
        val = f"pageFn({_lit(v)})" if lang in ("javascript", "typescript") and k.endswith("_JS") else _lit(v)
        out.append(fmt.format(k=k, v=val))
    return "\n".join(out)


def _names(scs: list) -> list:
    used, out = set(), []
    for s in scs:
        words = re.sub(r"[^a-z0-9]+", " ", f"{s.id} {s.name}".lower()).split()[:9] or ["test"]
        base = "_".join(words)
        n, i = base, 2
        while n in used:
            n, i = f"{base}_{i}", i + 1
        used.add(n)
        out.append(n)
    return out


def render_script(lang: str, scs: list, meta: dict) -> str:
    info = LANGUAGES[lang]
    head = (_PRELUDE[lang].replace("%%VERSION%%", VERSION).replace("%%RUN%%", _comment_safe(meta.get("run_id", "")))
            .replace("%%URL%%", _comment_safe(meta.get("start_url", ""))).replace("%%FILE%%", info["file"])
            .replace("%%CONSTS%%", _consts(lang)))
    if lang == "typescript":
        head = head.replace("«P»", ": Page").replace("«S»", ": string").replace("«B»", ": boolean") \
            .replace("«N»", ": number").replace("«L»", ": Locator").replace("«SA»", ": string[]") \
            .replace("«BANG»", "!").replace("«ASSA»", " as string[]").replace("«ASOPT»", " as HTMLOptionElement") \
            .replace("«IMPORT»", "import { test, expect, Page, Locator } from '@playwright/test';")
    elif lang == "javascript":
        head = re.sub(r"«[A-Z]+»", "", head.replace("«IMPORT»", "const { test, expect } = require('@playwright/test');"))
    body, ind = [], {"python": "    ", "javascript": "    ", "typescript": "    ", "java": "        ", "csharp": "        "}[lang]
    for key in _suites(scs):
        group = [(s, n) for s, n in zip(scs, _names(scs)) if s.suite == key]
        title = SUITE_TITLES.get(key, key)
        if lang == "python":
            body.append(f"\n# ===== {title} " + "=" * max(4, 70 - len(title)))
        elif lang in ("javascript", "typescript"):
            body.append(f"\ntest.describe({_lit(title)}, () => {{")
        else:
            body.append(f"\n    // ===== {title} " + "=" * max(4, 66 - len(title)))
        for s, n in group:
            last = _comment_safe(f"Last run: {s.status}" + (f" - {s.reason[:120]}" if s.status != "PASS" and s.reason else ""))
            lines = ([_skip(s.skip, lang)] if s.skip else []) + [_call(o, lang) for o in s.ops]
            if lang == "python":
                body += [f"\n# {_comment_safe(s.id + ': ' + s.name)}  ({last})", f"def test_{n}(page: Page):"]
                body += [ind + x for x in lines] or [ind + "pass"]
            elif lang in ("javascript", "typescript"):
                body += [f"  // {last}", f"  test({_lit(s.id + ' ' + s.name)}, async ({{ page }}) => {{"]
                body += [ind + x for x in lines] + ["  });", ""]
            elif lang == "java":
                body += [f"\n    // {last}", "    @Test", f"    @DisplayName({_lit(s.id + ' ' + s.name)})",
                         f"    void {_camel('t_' + n)}() {{"] + [ind + x for x in lines] + ["    }"]
            else:
                body += [f"\n    // {last}", f"    [Test, Category({_lit(title)}), Description({_lit(s.id + ' ' + s.name)})]",
                         f"    public async Task T_{_pascal(n)}()", "    {"] + [ind + x for x in lines] + ["    }"]
        if lang in ("javascript", "typescript"):
            if body[-1] == "":
                body.pop()
            body.append("});")
    tail = "\n}\n" if lang in ("java", "csharp") else "\n"
    return head.rstrip() + "\n" + "\n".join(body) + tail


def export_run(run_dir) -> dict:
    """Everything the UI shows in the BDD and Automation scripts tabs, for one finished run."""
    run_dir = Path(run_dir)
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    compiled = None
    if (run_dir / "cases.json").exists():
        try:
            compiled = json.loads((run_dir / "cases.json").read_text(encoding="utf-8"))
        except ValueError:
            compiled = None
    meta = report.get("meta") or {}
    scs = scenarios(report, compiled)
    return {"run_id": meta.get("run_id", run_dir.name), "tests": len(scs),
            "languages": list(LANGUAGES),             # display order (JSON objects may come back sorted)
            "features": bdd_features(scs, meta),
            "scripts": {k: {"label": v["label"], "filename": v["file"], "setup": _SETUP[k],
                            "text": render_script(k, scs, meta)} for k, v in LANGUAGES.items()}}


_SETUP = {
    "python": "pip install pytest pytest-playwright  |  playwright install chromium  |  pytest test_testarena.py --headed",
    "java": "Maven: add com.microsoft.playwright:playwright (1.51+) and org.junit.jupiter:junit-jupiter, put the file in "
            "src/test/java, then: mvn test   (set HEADED=1 to watch)",
    "javascript": "npm init playwright@latest  |  copy the file into tests/  |  npx playwright test --headed",
    "typescript": "npm init playwright@latest  |  copy the file into tests/  |  npx playwright test --headed",
    "csharp": "dotnet new nunit -n TestArenaTests  |  dotnet add package Microsoft.Playwright.NUnit  |  dotnet build  |  "
              "pwsh bin/Debug/net8.0/playwright.ps1 install  |  dotnet test",
}

# ----- per-language helper code (the generated tests call these) ---------------------------------
_PRELUDE = {}

_PRELUDE["python"] = r'''"""
Automated tests generated by TestArena %%VERSION%% from run %%RUN%%.
Site: %%URL%%

Setup (once):   pip install pytest pytest-playwright      then   playwright install chromium
Login tests:    $env:TEST_USERNAME="..."; $env:TEST_PASSWORD="..."   (never written in this file)
Run:            pytest %%FILE%% --headed
Needs Playwright 1.51 or newer. Fields are found by label, placeholder or name, like the bot does:
if a test cannot find an element on your site, give it a precise selector in the helper it calls.
"""
import os
import re

import pytest
from playwright.sync_api import Page, expect

%%CONSTS%%
LOGIN_WORDS = re.compile(r"log\s*-?\s*in|sign\s*-?\s*in|continue|submit", re.I)
_events = {"dialogs": [], "errors": []}


def env(name):
    return os.environ.get(name, "")


@pytest.fixture(autouse=True)
def _watch_page(page: Page):
    _events["dialogs"].clear()
    _events["errors"].clear()
    page.set_default_timeout(15000)
    page.on("dialog", lambda d: (_events["dialogs"].append(d.message), d.dismiss()))
    page.on("pageerror", lambda e: _events["errors"].append(str(e)))
    yield


# ----- helpers ---------------------------------------------------------------------------------
def _visible(loc):
    return loc.filter(visible=True).first


def _base(url):
    return url.split("#")[0].split("?")[0].rstrip("/")


def field(page, name):
    css = name.replace('"', '\\"')
    return _visible(page.get_by_label(name).or_(page.get_by_placeholder(name)).or_(
        page.locator(f'[name="{css}" i], [id="{css}" i], [aria-label*="{css}" i]')))


def open_page(page, url):
    page.goto(url, wait_until="domcontentloaded")


def expect_page_opens(page, url):
    response = page.goto(url, wait_until="domcontentloaded")
    assert response is not None, "No response from the server"
    assert response.status < 400, f"The server answered HTTP {response.status}"


def expect_no_js_errors(page, url):
    _events["errors"].clear()
    page.goto(url, wait_until="load")
    page.wait_for_timeout(1500)
    assert not _events["errors"], "JavaScript errors: " + "; ".join(_events["errors"][:3])


def expect_title(page, text, present):
    pattern = re.compile(re.escape(text), re.I) if text else re.compile(r"\S")
    (expect(page).to_have_title if present else expect(page).not_to_have_title)(pattern)


def expect_links_ok(page, limit):
    broken = []
    for href in page.evaluate(LINKS_JS)[:limit]:
        status = page.request.get(href).status
        if status >= 400:
            broken.append(f"{href} ({status})")
    assert not broken, "Broken links: " + ", ".join(broken)


def expect_images_ok(page):
    page.wait_for_load_state("load")
    broken = page.evaluate(IMAGES_JS)
    assert not broken, "Broken images: " + ", ".join(broken)


def expect_https(page):
    if re.match(LOCAL_SITE, page.url):
        pytest.skip("Not checked: this is a site running on this computer")
    assert page.url.startswith("https://"), f"Not a secure address: {page.url}"


def expect_dropdowns_work(page):
    for box in page.locator("select").filter(visible=True).all()[:5]:
        values = box.locator("option").evaluate_all("os => os.map(o => o.value)")
        if len(values) > 1:
            box.select_option(index=1)
            expect(box).to_have_value(values[1])


def submit_form(page):
    _visible(page.locator("form [type=submit], form button")).click()
    page.wait_for_timeout(1500)


def expect_rejected(page, url):
    page.wait_for_timeout(1000)
    assert page.evaluate(ERROR_JS) or _base(page.url) == _base(url), "The form was accepted"


def fill_username(page, value):
    _visible(page.locator(USER_CSS)).fill(value)


def fill_password(page, value):
    _visible(page.locator("input[type=password]")).fill(value)


def fill_email(page, value):
    _visible(page.locator(EMAIL_CSS)).fill(value)


def submit_login(page):
    button = page.locator("form:has(input[type=password]) [type=submit]").or_(
        page.get_by_role("button", name=LOGIN_WORDS)).filter(visible=True)
    if button.count():
        button.first.click()
    else:
        _visible(page.locator("input[type=password]")).press("Enter")
    page.wait_for_timeout(2000)


def expect_logged_in(page, logged_in):
    if logged_in:
        page.wait_for_function(NO_PASSWORD_JS, timeout=15000)
    else:
        page.wait_for_timeout(1500)
        expect(_visible(page.locator("input[type=password]"))).to_be_visible()


def expect_password_masked(page):
    expect(_visible(page.locator("input[type=password]"))).to_be_visible()


def expect_no_popup(page):
    page.wait_for_timeout(500)
    assert not _events["dialogs"], "A pop-up appeared: " + "; ".join(_events["dialogs"])


def expect_page_works(page):
    expect(page.locator("body")).to_be_visible()
    assert not _events["dialogs"], "A pop-up appeared: " + "; ".join(_events["dialogs"])


def click(page, text):
    """Buttons first, then links, then any text: a heading that repeats a button's caption is never clicked."""
    kinds = [page.get_by_role("button", name=text), page.get_by_role("link", name=text), page.get_by_text(text)]
    _visible(kinds[0].or_(kinds[1]).or_(kinds[2])).wait_for()
    for loc in kinds:
        shown = loc.filter(visible=True)
        if shown.count():
            shown.first.click()
            break
    page.wait_for_load_state("domcontentloaded")


def go_to_page(page, name):
    """'I am on the login page': nothing to do when already there, otherwise follow its link."""
    if not page.evaluate(PAGE_JS, name):
        click(page, name)


def fill(page, name, value):
    field(page, name).fill(value)


def select_option(page, name, value):
    field(page, name).select_option(value)


def set_checked(page, name, on):
    field(page, name).set_checked(on)


def hover(page, text):
    _visible(page.get_by_text(text)).hover()


def scroll(page, direction):
    page.mouse.wheel(0, -2000 if direction == "up" else 2000)


def wait_seconds(page, seconds):
    page.wait_for_timeout(seconds * 1000)


def go_back(page):
    page.go_back()


def reload(page):
    page.reload()


def press(page, key):
    page.keyboard.press(key)
    page.wait_for_timeout(1000)


def search(page, term):
    box = _visible(page.locator(SEARCH_CSS))
    box.fill(term)
    box.press("Enter")
    page.wait_for_timeout(2000)


def expect_text(page, text, present):
    if present:
        expect(_visible(page.get_by_text(text))).to_be_visible()
    else:
        expect(page.get_by_text(text).filter(visible=True)).to_have_count(0)


def expect_url_contains(page, part, present):
    pattern = re.compile(re.escape(part), re.I)
    (expect(page).to_have_url if present else expect(page).not_to_have_url)(pattern)


def _anything(page, name):
    return (page.get_by_role("button", name=name).or_(page.get_by_role("link", name=name))
            .or_(page.get_by_label(name)).or_(page.get_by_text(name)).filter(visible=True))


def expect_element(page, name, present):
    if present:
        expect(_anything(page, name).first).to_be_visible()
    else:
        expect(_anything(page, name)).to_have_count(0)


def expect_enabled(page, name, enabled):
    target = _visible(page.get_by_role("button", name=name).or_(page.get_by_label(name))
                      .or_(page.get_by_placeholder(name)))
    (expect(target).to_be_enabled if enabled else expect(target).to_be_disabled)()


def expect_page(page, name, present):
    if present:
        page.wait_for_function(PAGE_JS, arg=name, timeout=10000)
    else:
        page.wait_for_timeout(1000)
        assert not page.evaluate(PAGE_JS, name), f"Still on the '{name}' page"


def expect_error(page, present):
    if present:
        page.wait_for_function(ERROR_JS, timeout=8000)
    else:
        page.wait_for_timeout(1000)
        assert not page.evaluate(ERROR_JS), "An error message is shown"


def expect_field_value(page, name, value):
    expect(field(page, name)).to_have_value(value)


def expect_reset_page(page):
    page.wait_for_function(RESET_JS, timeout=10000)


# ----- tests -----------------------------------------------------------------------------------
'''

_PRELUDE["javascript"] = _PRELUDE["typescript"] = r'''// Automated tests generated by TestArena %%VERSION%% from run %%RUN%%.
// Site: %%URL%%
//
// Setup (once):  npm init playwright@latest      then copy this file into the tests/ folder
// Login tests:   $env:TEST_USERNAME="..."; $env:TEST_PASSWORD="..."   (never written in this file)
// Run:           npx playwright test %%FILE%% --headed
// Needs Playwright 1.51 or newer. Fields are found by label, placeholder or name, like the bot does:
// if a test cannot find an element on your site, give it a precise selector in the helper it calls.
«IMPORT»

// Page-side checks, kept as text so every language shares them; turned into functions for Playwright
const pageFn = (source«S») => new Function(`return (${source});`)();
%%CONSTS%%
const LOGIN_WORDS = /log\s*-?\s*in|sign\s*-?\s*in|continue|submit/i;
let dialogs«SA» = [];
let jsErrors«SA» = [];

const env = (name«S») => process.env[name] || '';
const visible = (loc«L») => loc.filter({ visible: true }).first();
const escapeRe = (s«S») => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const base = (u«S») => u.split('#')[0].split('?')[0].replace(/\/$/, '');

test.beforeEach(async ({ page }) => {
  dialogs = [];
  jsErrors = [];
  page.setDefaultTimeout(15000);
  page.on('dialog', (d) => { dialogs.push(d.message()); d.dismiss().catch(() => {}); });
  page.on('pageerror', (e) => { jsErrors.push(String(e)); });
});

// ----- helpers ---------------------------------------------------------------------------------
function field(page«P», name«S») {
  const css = name.replace(/"/g, '\\"');
  return visible(page.getByLabel(name).or(page.getByPlaceholder(name))
    .or(page.locator(`[name="${css}" i], [id="${css}" i], [aria-label*="${css}" i]`)));
}
async function openPage(page«P», url«S») { await page.goto(url, { waitUntil: 'domcontentloaded' }); }
async function expectPageOpens(page«P», url«S») {
  const response = await page.goto(url, { waitUntil: 'domcontentloaded' });
  expect(response, 'No response from the server').not.toBeNull();
  expect(response«BANG».status(), `The server answered HTTP ${response«BANG».status()}`).toBeLessThan(400);
}
async function expectNoJsErrors(page«P», url«S») {
  jsErrors = [];
  await page.goto(url, { waitUntil: 'load' });
  await page.waitForTimeout(1500);
  expect(jsErrors, 'JavaScript errors').toEqual([]);
}
async function expectTitle(page«P», text«S», present«B») {
  const pattern = text ? new RegExp(escapeRe(text), 'i') : /\S/;
  if (present) await expect(page).toHaveTitle(pattern); else await expect(page).not.toHaveTitle(pattern);
}
async function expectLinksOk(page«P», limit«N») {
  const hrefs = ((await page.evaluate(LINKS_JS))«ASSA»).slice(0, limit);
  const broken«SA» = [];
  for (const href of hrefs) {
    const status = (await page.request.get(href)).status();
    if (status >= 400) broken.push(`${href} (${status})`);
  }
  expect(broken, 'Broken links').toEqual([]);
}
async function expectImagesOk(page«P») {
  await page.waitForLoadState('load');
  expect(await page.evaluate(IMAGES_JS), 'Broken images').toEqual([]);
}
async function expectHttps(page«P») {
  test.skip(new RegExp(LOCAL_SITE).test(page.url()), 'Not checked: this is a site running on this computer');
  expect(page.url(), 'Not a secure address').toMatch(/^https:\/\//);
}
async function expectDropdownsWork(page«P») {
  for (const box of (await page.locator('select').filter({ visible: true }).all()).slice(0, 5)) {
    const values = await box.locator('option').evaluateAll((os) => os.map((o) => (o«ASOPT»).value));
    if (values.length > 1) {
      await box.selectOption({ index: 1 });
      await expect(box).toHaveValue(values[1]);
    }
  }
}
async function submitForm(page«P») {
  await visible(page.locator('form [type=submit], form button')).click();
  await page.waitForTimeout(1500);
}
async function expectRejected(page«P», url«S») {
  await page.waitForTimeout(1000);
  expect((await page.evaluate(ERROR_JS)) || base(page.url()) === base(url), 'The form was accepted').toBeTruthy();
}
async function fillUsername(page«P», value«S») { await visible(page.locator(USER_CSS)).fill(value); }
async function fillPassword(page«P», value«S») { await visible(page.locator('input[type=password]')).fill(value); }
async function fillEmail(page«P», value«S») { await visible(page.locator(EMAIL_CSS)).fill(value); }
async function submitLogin(page«P») {
  const button = page.locator('form:has(input[type=password]) [type=submit]')
    .or(page.getByRole('button', { name: LOGIN_WORDS })).filter({ visible: true });
  if (await button.count()) await button.first().click();
  else await visible(page.locator('input[type=password]')).press('Enter');
  await page.waitForTimeout(2000);
}
async function expectLoggedIn(page«P», loggedIn«B») {
  if (loggedIn) {
    await page.waitForFunction(NO_PASSWORD_JS, null, { timeout: 15000 });
  } else {
    await page.waitForTimeout(1500);
    await expect(visible(page.locator('input[type=password]'))).toBeVisible();
  }
}
async function expectPasswordMasked(page«P») { await expect(visible(page.locator('input[type=password]'))).toBeVisible(); }
async function expectNoPopup(page«P») { await page.waitForTimeout(500); expect(dialogs, 'A pop-up appeared').toEqual([]); }
async function expectPageWorks(page«P») {
  await expect(page.locator('body')).toBeVisible();
  expect(dialogs, 'A pop-up appeared').toEqual([]);
}
async function click(page«P», text«S») {
  // buttons first, then links, then any text: a heading that repeats a button's caption is never clicked
  const kinds = [page.getByRole('button', { name: text }), page.getByRole('link', { name: text }), page.getByText(text)];
  await visible(kinds[0].or(kinds[1]).or(kinds[2])).waitFor();
  for (const loc of kinds) {
    const shown = loc.filter({ visible: true });
    if (await shown.count()) { await shown.first().click(); break; }
  }
  await page.waitForLoadState('domcontentloaded');
}
async function goToPage(page«P», name«S») {
  // 'I am on the login page': nothing to do when already there, otherwise follow its link
  if (!(await page.evaluate(PAGE_JS, name))) await click(page, name);
}
async function fill(page«P», name«S», value«S») { await field(page, name).fill(value); }
async function selectOption(page«P», name«S», value«S») { await field(page, name).selectOption(value); }
async function setChecked(page«P», name«S», on«B») { await field(page, name).setChecked(on); }
async function hover(page«P», text«S») { await visible(page.getByText(text)).hover(); }
async function scroll(page«P», direction«S») { await page.mouse.wheel(0, direction === 'up' ? -2000 : 2000); }
async function waitSeconds(page«P», seconds«N») { await page.waitForTimeout(seconds * 1000); }
async function goBack(page«P») { await page.goBack(); }
async function reload(page«P») { await page.reload(); }
async function press(page«P», key«S») { await page.keyboard.press(key); await page.waitForTimeout(1000); }
async function search(page«P», term«S») {
  const box = visible(page.locator(SEARCH_CSS));
  await box.fill(term);
  await box.press('Enter');
  await page.waitForTimeout(2000);
}
async function expectText(page«P», text«S», present«B») {
  if (present) await expect(visible(page.getByText(text))).toBeVisible();
  else await expect(page.getByText(text).filter({ visible: true })).toHaveCount(0);
}
async function expectUrlContains(page«P», part«S», present«B») {
  const pattern = new RegExp(escapeRe(part), 'i');
  if (present) await expect(page).toHaveURL(pattern); else await expect(page).not.toHaveURL(pattern);
}
function anything(page«P», name«S») {
  return page.getByRole('button', { name }).or(page.getByRole('link', { name })).or(page.getByLabel(name))
    .or(page.getByText(name)).filter({ visible: true });
}
async function expectElement(page«P», name«S», present«B») {
  if (present) await expect(anything(page, name).first()).toBeVisible();
  else await expect(anything(page, name)).toHaveCount(0);
}
async function expectEnabled(page«P», name«S», enabled«B») {
  const target = visible(page.getByRole('button', { name }).or(page.getByLabel(name)).or(page.getByPlaceholder(name)));
  if (enabled) await expect(target).toBeEnabled(); else await expect(target).toBeDisabled();
}
async function expectPage(page«P», name«S», present«B») {
  if (present) {
    await page.waitForFunction(PAGE_JS, name, { timeout: 10000 });
  } else {
    await page.waitForTimeout(1000);
    expect(await page.evaluate(PAGE_JS, name), `Still on the '${name}' page`).toBeFalsy();
  }
}
async function expectError(page«P», present«B») {
  if (present) {
    await page.waitForFunction(ERROR_JS, null, { timeout: 8000 });
  } else {
    await page.waitForTimeout(1000);
    expect(await page.evaluate(ERROR_JS), 'An error message is shown').toBeFalsy();
  }
}
async function expectFieldValue(page«P», name«S», value«S») { await expect(field(page, name)).toHaveValue(value); }
async function expectResetPage(page«P») { await page.waitForFunction(RESET_JS, null, { timeout: 10000 }); }

// ----- tests -----------------------------------------------------------------------------------
'''

_PRELUDE["java"] = r'''// Automated tests generated by TestArena %%VERSION%% from run %%RUN%%.
// Site: %%URL%%
//
// Setup (once): Maven dependencies com.microsoft.playwright:playwright (1.51 or newer) and
//               org.junit.jupiter:junit-jupiter; put this file in src/test/java.
// Login tests:  set TEST_USERNAME and TEST_PASSWORD environment variables (never written in this file)
// Run:          mvn test        (set HEADED=1 to watch the browser)
// Fields are found by label, placeholder or name, like the bot does: if a test cannot find an
// element on your site, give it a precise selector in the helper it calls.

import com.microsoft.playwright.*;
import com.microsoft.playwright.options.*;
import org.junit.jupiter.api.*;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

import static com.microsoft.playwright.assertions.PlaywrightAssertions.assertThat;
import static org.junit.jupiter.api.Assertions.*;

public class TestArenaTest {
%%CONSTS%%
    static final Pattern LOGIN_WORDS = Pattern.compile("log\\s*-?\\s*in|sign\\s*-?\\s*in|continue|submit", Pattern.CASE_INSENSITIVE);

    static Playwright playwright;
    static Browser browser;
    BrowserContext context;
    Page page;
    final List<String> dialogs = new ArrayList<>();
    final List<String> jsErrors = new ArrayList<>();

    @BeforeAll
    static void launchBrowser() {
        playwright = Playwright.create();
        browser = playwright.chromium().launch(new BrowserType.LaunchOptions().setHeadless(!"1".equals(System.getenv("HEADED"))));
    }

    @AfterAll
    static void closeBrowser() {
        playwright.close();
    }

    @BeforeEach
    void newPage() {
        context = browser.newContext();
        page = context.newPage();
        page.setDefaultTimeout(15000);
        page.onDialog(d -> { dialogs.add(d.message()); d.dismiss(); });
        page.onPageError(e -> jsErrors.add(e));
    }

    @AfterEach
    void closeContext() {
        context.close();
    }

    // ----- helpers -----------------------------------------------------------------------------
    static String env(String name) {
        String v = System.getenv(name);
        return v == null ? "" : v;
    }

    static Locator visible(Locator l) {
        return l.filter(new Locator.FilterOptions().setVisible(true)).first();
    }

    static String base(String url) {
        return url.split("#")[0].split("\\?")[0].replaceAll("/$", "");
    }

    static Page.GetByRoleOptions named(String name) {
        return new Page.GetByRoleOptions().setName(name);
    }

    Locator field(String name) {
        String css = name.replace("\"", "\\\"");
        return visible(page.getByLabel(name).or(page.getByPlaceholder(name))
            .or(page.locator("[name=\"" + css + "\" i], [id=\"" + css + "\" i], [aria-label*=\"" + css + "\" i]")));
    }

    void openPage(String url) {
        page.navigate(url, new Page.NavigateOptions().setWaitUntil(WaitUntilState.DOMCONTENTLOADED));
    }

    void expectPageOpens(String url) {
        Response response = page.navigate(url, new Page.NavigateOptions().setWaitUntil(WaitUntilState.DOMCONTENTLOADED));
        assertNotNull(response, "No response from the server");
        assertTrue(response.status() < 400, "The server answered HTTP " + response.status());
    }

    void expectNoJsErrors(String url) {
        jsErrors.clear();
        page.navigate(url, new Page.NavigateOptions().setWaitUntil(WaitUntilState.LOAD));
        page.waitForTimeout(1500);
        assertTrue(jsErrors.isEmpty(), "JavaScript errors: " + jsErrors);
    }

    void expectTitle(String text, boolean present) {
        Pattern p = text.isEmpty() ? Pattern.compile("\\S") : Pattern.compile(Pattern.quote(text), Pattern.CASE_INSENSITIVE);
        if (present) assertThat(page).hasTitle(p); else assertThat(page).not().hasTitle(p);
    }

    void expectLinksOk(int limit) {
        List<?> hrefs = (List<?>) page.evaluate(LINKS_JS);
        List<String> broken = new ArrayList<>();
        for (Object href : hrefs.subList(0, Math.min(limit, hrefs.size()))) {
            int status = page.request().get(String.valueOf(href)).status();
            if (status >= 400) broken.add(href + " (" + status + ")");
        }
        assertTrue(broken.isEmpty(), "Broken links: " + broken);
    }

    void expectImagesOk() {
        page.waitForLoadState(LoadState.LOAD);
        List<?> broken = (List<?>) page.evaluate(IMAGES_JS);
        assertTrue(broken.isEmpty(), "Broken images: " + broken);
    }

    void expectHttps() {
        Assumptions.assumeFalse(Pattern.compile(LOCAL_SITE).matcher(page.url()).lookingAt(), "Not checked: this is a site running on this computer");
        assertTrue(page.url().startsWith("https://"), "Not a secure address: " + page.url());
    }

    void expectDropdownsWork() {
        List<Locator> boxes = page.locator("select").filter(new Locator.FilterOptions().setVisible(true)).all();
        for (Locator box : boxes.subList(0, Math.min(5, boxes.size()))) {
            List<?> values = (List<?>) box.locator("option").evaluateAll("os => os.map(o => o.value)");
            if (values.size() > 1) {
                box.selectOption(new SelectOption().setIndex(1));
                assertThat(box).hasValue(String.valueOf(values.get(1)));
            }
        }
    }

    void submitForm() {
        visible(page.locator("form [type=submit], form button")).click();
        page.waitForTimeout(1500);
    }

    void expectRejected(String url) {
        page.waitForTimeout(1000);
        assertTrue(Boolean.TRUE.equals(page.evaluate(ERROR_JS)) || base(page.url()).equals(base(url)), "The form was accepted");
    }

    void fillUsername(String value) { visible(page.locator(USER_CSS)).fill(value); }

    void fillPassword(String value) { visible(page.locator("input[type=password]")).fill(value); }

    void fillEmail(String value) { visible(page.locator(EMAIL_CSS)).fill(value); }

    void submitLogin() {
        Locator button = page.locator("form:has(input[type=password]) [type=submit]")
            .or(page.getByRole(AriaRole.BUTTON, new Page.GetByRoleOptions().setName(LOGIN_WORDS)))
            .filter(new Locator.FilterOptions().setVisible(true));
        if (button.count() > 0) button.first().click();
        else visible(page.locator("input[type=password]")).press("Enter");
        page.waitForTimeout(2000);
    }

    void expectLoggedIn(boolean loggedIn) {
        if (loggedIn) {
            page.waitForFunction(NO_PASSWORD_JS, null, new Page.WaitForFunctionOptions().setTimeout(15000));
        } else {
            page.waitForTimeout(1500);
            assertThat(visible(page.locator("input[type=password]"))).isVisible();
        }
    }

    void expectPasswordMasked() { assertThat(visible(page.locator("input[type=password]"))).isVisible(); }

    void expectNoPopup() {
        page.waitForTimeout(500);
        assertTrue(dialogs.isEmpty(), "A pop-up appeared: " + dialogs);
    }

    void expectPageWorks() {
        assertThat(page.locator("body")).isVisible();
        assertTrue(dialogs.isEmpty(), "A pop-up appeared: " + dialogs);
    }

    void click(String text) {
        // buttons first, then links, then any text: a heading that repeats a button's caption is never clicked
        Locator[] kinds = { page.getByRole(AriaRole.BUTTON, named(text)), page.getByRole(AriaRole.LINK, named(text)),
            page.getByText(text) };
        visible(kinds[0].or(kinds[1]).or(kinds[2])).waitFor();
        for (Locator loc : kinds) {
            Locator shown = loc.filter(new Locator.FilterOptions().setVisible(true));
            if (shown.count() > 0) { shown.first().click(); break; }
        }
        page.waitForLoadState(LoadState.DOMCONTENTLOADED);
    }

    // 'I am on the login page': nothing to do when already there, otherwise follow its link
    void goToPage(String name) {
        if (!Boolean.TRUE.equals(page.evaluate(PAGE_JS, name))) click(name);
    }

    void fill(String name, String value) { field(name).fill(value); }

    void selectOption(String name, String value) { field(name).selectOption(value); }

    void setChecked(String name, boolean on) { field(name).setChecked(on); }

    void hover(String text) { visible(page.getByText(text)).hover(); }

    void scroll(String direction) { page.mouse().wheel(0, "up".equals(direction) ? -2000 : 2000); }

    void waitSeconds(int seconds) { page.waitForTimeout(seconds * 1000); }

    void goBack() { page.goBack(); }

    void reload() { page.reload(); }

    void press(String key) {
        page.keyboard().press(key);
        page.waitForTimeout(1000);
    }

    void search(String term) {
        Locator box = visible(page.locator(SEARCH_CSS));
        box.fill(term);
        box.press("Enter");
        page.waitForTimeout(2000);
    }

    void expectText(String text, boolean present) {
        if (present) assertThat(visible(page.getByText(text))).isVisible();
        else assertThat(page.getByText(text).filter(new Locator.FilterOptions().setVisible(true))).hasCount(0);
    }

    void expectUrlContains(String part, boolean present) {
        Pattern p = Pattern.compile(Pattern.quote(part), Pattern.CASE_INSENSITIVE);
        if (present) assertThat(page).hasURL(p); else assertThat(page).not().hasURL(p);
    }

    Locator anything(String name) {
        return page.getByRole(AriaRole.BUTTON, named(name)).or(page.getByRole(AriaRole.LINK, named(name)))
            .or(page.getByLabel(name)).or(page.getByText(name)).filter(new Locator.FilterOptions().setVisible(true));
    }

    void expectElement(String name, boolean present) {
        if (present) assertThat(anything(name).first()).isVisible(); else assertThat(anything(name)).hasCount(0);
    }

    void expectEnabled(String name, boolean enabled) {
        Locator target = visible(page.getByRole(AriaRole.BUTTON, named(name)).or(page.getByLabel(name)).or(page.getByPlaceholder(name)));
        if (enabled) assertThat(target).isEnabled(); else assertThat(target).isDisabled();
    }

    void expectPage(String name, boolean present) {
        if (present) {
            page.waitForFunction(PAGE_JS, name, new Page.WaitForFunctionOptions().setTimeout(10000));
        } else {
            page.waitForTimeout(1000);
            assertFalse(Boolean.TRUE.equals(page.evaluate(PAGE_JS, name)), "Still on the '" + name + "' page");
        }
    }

    void expectError(boolean present) {
        if (present) {
            page.waitForFunction(ERROR_JS, null, new Page.WaitForFunctionOptions().setTimeout(8000));
        } else {
            page.waitForTimeout(1000);
            assertFalse(Boolean.TRUE.equals(page.evaluate(ERROR_JS)), "An error message is shown");
        }
    }

    void expectFieldValue(String name, String value) { assertThat(field(name)).hasValue(value); }

    void expectResetPage() {
        page.waitForFunction(RESET_JS, null, new Page.WaitForFunctionOptions().setTimeout(10000));
    }

    // ----- tests -------------------------------------------------------------------------------
'''

_PRELUDE["csharp"] = r'''// Automated tests generated by TestArena %%VERSION%% from run %%RUN%%.
// Site: %%URL%%
//
// Setup (once): dotnet new nunit -n TestArenaTests ; dotnet add package Microsoft.Playwright.NUnit
//               dotnet build ; pwsh bin/Debug/net8.0/playwright.ps1 install
// Login tests:  set TEST_USERNAME and TEST_PASSWORD environment variables (never written in this file)
// Run:          dotnet test        ($env:HEADED="1" to watch the browser)
// Needs Playwright 1.51 or newer. Fields are found by label, placeholder or name, like the bot does:
// if a test cannot find an element on your site, give it a precise selector in the helper it calls.

using System.Text.RegularExpressions;
using Microsoft.Playwright;
using Microsoft.Playwright.NUnit;
using NUnit.Framework;

namespace TestArena.Generated;

[TestFixture]
public class TestArenaTests : PageTest
{
%%CONSTS%%
    static readonly Regex LoginWords = new(@"log\s*-?\s*in|sign\s*-?\s*in|continue|submit", RegexOptions.IgnoreCase);
    readonly List<string> dialogs = new();
    readonly List<string> jsErrors = new();

    [SetUp]
    public void WatchPage()
    {
        dialogs.Clear();
        jsErrors.Clear();
        Page.SetDefaultTimeout(15000);
        Page.Dialog += async (_, d) => { dialogs.Add(d.Message); await d.DismissAsync(); };
        Page.PageError += (_, e) => jsErrors.Add(e);
    }

    // ----- helpers -----------------------------------------------------------------------------
    static string Env(string name) => Environment.GetEnvironmentVariable(name) ?? "";
    static ILocator Visible(ILocator l) => l.Filter(new() { Visible = true }).First;
    static string Base(string url) => url.Split('#')[0].Split('?')[0].TrimEnd('/');

    ILocator Field(string name)
    {
        var css = name.Replace("\"", "\\\"");
        return Visible(Page.GetByLabel(name).Or(Page.GetByPlaceholder(name))
            .Or(Page.Locator($"[name=\"{css}\" i], [id=\"{css}\" i], [aria-label*=\"{css}\" i]")));
    }

    async Task OpenPage(string url) => await Page.GotoAsync(url, new() { WaitUntil = WaitUntilState.DOMContentLoaded });

    async Task ExpectPageOpens(string url)
    {
        var response = await Page.GotoAsync(url, new() { WaitUntil = WaitUntilState.DOMContentLoaded });
        Assert.That(response, Is.Not.Null, "No response from the server");
        Assert.That(response!.Status, Is.LessThan(400), $"The server answered HTTP {response.Status}");
    }

    async Task ExpectNoJsErrors(string url)
    {
        jsErrors.Clear();
        await Page.GotoAsync(url, new() { WaitUntil = WaitUntilState.Load });
        await Page.WaitForTimeoutAsync(1500);
        Assert.That(jsErrors, Is.Empty, "JavaScript errors: " + string.Join("; ", jsErrors));
    }

    async Task ExpectTitle(string text, bool present)
    {
        var pattern = text == "" ? new Regex(@"\S") : new Regex(Regex.Escape(text), RegexOptions.IgnoreCase);
        if (present) await Expect(Page).ToHaveTitleAsync(pattern); else await Expect(Page).Not.ToHaveTitleAsync(pattern);
    }

    async Task ExpectLinksOk(int limit)
    {
        var hrefs = await Page.EvaluateAsync<string[]>(LINKS_JS);
        var broken = new List<string>();
        foreach (var href in hrefs.Take(limit))
        {
            var status = (await Page.APIRequest.GetAsync(href)).Status;
            if (status >= 400) broken.Add($"{href} ({status})");
        }
        Assert.That(broken, Is.Empty, "Broken links: " + string.Join(", ", broken));
    }

    async Task ExpectImagesOk()
    {
        await Page.WaitForLoadStateAsync(LoadState.Load);
        var broken = await Page.EvaluateAsync<string[]>(IMAGES_JS);
        Assert.That(broken, Is.Empty, "Broken images: " + string.Join(", ", broken));
    }

    Task ExpectHttps()
    {
        if (Regex.IsMatch(Page.Url, LOCAL_SITE)) Assert.Ignore("Not checked: this is a site running on this computer");
        Assert.That(Page.Url, Does.StartWith("https://"), "Not a secure address");
        return Task.CompletedTask;
    }

    async Task ExpectDropdownsWork()
    {
        foreach (var box in (await Page.Locator("select").Filter(new() { Visible = true }).AllAsync()).Take(5))
        {
            var values = await box.Locator("option").EvaluateAllAsync<string[]>("os => os.map(o => o.value)");
            if (values.Length > 1)
            {
                await box.SelectOptionAsync(new SelectOptionValue { Index = 1 });
                await Expect(box).ToHaveValueAsync(values[1]);
            }
        }
    }

    async Task SubmitForm()
    {
        await Visible(Page.Locator("form [type=submit], form button")).ClickAsync();
        await Page.WaitForTimeoutAsync(1500);
    }

    async Task ExpectRejected(string url)
    {
        await Page.WaitForTimeoutAsync(1000);
        var error = await Page.EvaluateAsync<bool>(ERROR_JS);
        Assert.That(error || Base(Page.Url) == Base(url), Is.True, "The form was accepted");
    }

    async Task FillUsername(string value) => await Visible(Page.Locator(USER_CSS)).FillAsync(value);
    async Task FillPassword(string value) => await Visible(Page.Locator("input[type=password]")).FillAsync(value);
    async Task FillEmail(string value) => await Visible(Page.Locator(EMAIL_CSS)).FillAsync(value);

    async Task SubmitLogin()
    {
        var button = Page.Locator("form:has(input[type=password]) [type=submit]")
            .Or(Page.GetByRole(AriaRole.Button, new() { NameRegex = LoginWords })).Filter(new() { Visible = true });
        if (await button.CountAsync() > 0) await button.First.ClickAsync();
        else await Visible(Page.Locator("input[type=password]")).PressAsync("Enter");
        await Page.WaitForTimeoutAsync(2000);
    }

    async Task ExpectLoggedIn(bool loggedIn)
    {
        if (loggedIn)
        {
            await Page.WaitForFunctionAsync(NO_PASSWORD_JS, null, new() { Timeout = 15000 });
        }
        else
        {
            await Page.WaitForTimeoutAsync(1500);
            await Expect(Visible(Page.Locator("input[type=password]"))).ToBeVisibleAsync();
        }
    }

    async Task ExpectPasswordMasked() => await Expect(Visible(Page.Locator("input[type=password]"))).ToBeVisibleAsync();

    async Task ExpectNoPopup()
    {
        await Page.WaitForTimeoutAsync(500);
        Assert.That(dialogs, Is.Empty, "A pop-up appeared: " + string.Join("; ", dialogs));
    }

    async Task ExpectPageWorks()
    {
        await Expect(Page.Locator("body")).ToBeVisibleAsync();
        Assert.That(dialogs, Is.Empty, "A pop-up appeared: " + string.Join("; ", dialogs));
    }

    async Task Click(string text)
    {
        // buttons first, then links, then any text: a heading that repeats a button's caption is never clicked
        ILocator[] kinds = { Page.GetByRole(AriaRole.Button, new() { Name = text }), Page.GetByRole(AriaRole.Link, new() { Name = text }),
            Page.GetByText(text) };
        await Visible(kinds[0].Or(kinds[1]).Or(kinds[2])).WaitForAsync();
        foreach (var loc in kinds)
        {
            var shown = loc.Filter(new() { Visible = true });
            if (await shown.CountAsync() > 0) { await shown.First.ClickAsync(); break; }
        }
        await Page.WaitForLoadStateAsync(LoadState.DOMContentLoaded);
    }

    // 'I am on the login page': nothing to do when already there, otherwise follow its link
    async Task GoToPage(string name)
    {
        if (!await Page.EvaluateAsync<bool>(PAGE_JS, name)) await Click(name);
    }

    async Task Fill(string name, string value) => await Field(name).FillAsync(value);
    async Task SelectOption(string name, string value) => await Field(name).SelectOptionAsync(value);
    async Task SetChecked(string name, bool on) => await Field(name).SetCheckedAsync(on);
    async Task Hover(string text) => await Visible(Page.GetByText(text)).HoverAsync();
    async Task Scroll(string direction) => await Page.Mouse.WheelAsync(0, direction == "up" ? -2000 : 2000);
    async Task WaitSeconds(int seconds) => await Page.WaitForTimeoutAsync(seconds * 1000);
    async Task GoBack() => await Page.GoBackAsync();
    async Task Reload() => await Page.ReloadAsync();

    async Task Press(string key)
    {
        await Page.Keyboard.PressAsync(key);
        await Page.WaitForTimeoutAsync(1000);
    }

    async Task Search(string term)
    {
        var box = Visible(Page.Locator(SEARCH_CSS));
        await box.FillAsync(term);
        await box.PressAsync("Enter");
        await Page.WaitForTimeoutAsync(2000);
    }

    async Task ExpectText(string text, bool present)
    {
        if (present) await Expect(Visible(Page.GetByText(text))).ToBeVisibleAsync();
        else await Expect(Page.GetByText(text).Filter(new() { Visible = true })).ToHaveCountAsync(0);
    }

    async Task ExpectUrlContains(string part, bool present)
    {
        var pattern = new Regex(Regex.Escape(part), RegexOptions.IgnoreCase);
        if (present) await Expect(Page).ToHaveURLAsync(pattern); else await Expect(Page).Not.ToHaveURLAsync(pattern);
    }

    ILocator Anything(string name) =>
        Page.GetByRole(AriaRole.Button, new() { Name = name }).Or(Page.GetByRole(AriaRole.Link, new() { Name = name }))
            .Or(Page.GetByLabel(name)).Or(Page.GetByText(name)).Filter(new() { Visible = true });

    async Task ExpectElement(string name, bool present)
    {
        if (present) await Expect(Anything(name).First).ToBeVisibleAsync();
        else await Expect(Anything(name)).ToHaveCountAsync(0);
    }

    async Task ExpectEnabled(string name, bool enabled)
    {
        var target = Visible(Page.GetByRole(AriaRole.Button, new() { Name = name }).Or(Page.GetByLabel(name)).Or(Page.GetByPlaceholder(name)));
        if (enabled) await Expect(target).ToBeEnabledAsync(); else await Expect(target).ToBeDisabledAsync();
    }

    async Task ExpectPage(string name, bool present)
    {
        if (present)
        {
            await Page.WaitForFunctionAsync(PAGE_JS, name, new() { Timeout = 10000 });
        }
        else
        {
            await Page.WaitForTimeoutAsync(1000);
            Assert.That(await Page.EvaluateAsync<bool>(PAGE_JS, name), Is.False, $"Still on the '{name}' page");
        }
    }

    async Task ExpectError(bool present)
    {
        if (present)
        {
            await Page.WaitForFunctionAsync(ERROR_JS, null, new() { Timeout = 8000 });
        }
        else
        {
            await Page.WaitForTimeoutAsync(1000);
            Assert.That(await Page.EvaluateAsync<bool>(ERROR_JS), Is.False, "An error message is shown");
        }
    }

    async Task ExpectFieldValue(string name, string value) => await Expect(Field(name)).ToHaveValueAsync(value);
    async Task ExpectResetPage() => await Page.WaitForFunctionAsync(RESET_JS, null, new() { Timeout = 10000 });

    // ----- tests -------------------------------------------------------------------------------
'''
