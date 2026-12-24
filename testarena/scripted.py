"""Runs YOUR test cases (typed in, uploaded, or written from a Confluence page) step by step.

Each test case gets a fresh, logged-out browser. Every step is shown in the live view; with watch=True
(the "Run again - watch live" button) the bot slows down, outlines each element before it touches it and
streams the browser so you can see exactly where a test goes wrong."""
import base64
import json
import random
import re
import string
import time
import traceback

from .ai_writer import generate_from_requirements, recheck_case, rewrite_cases, update_cached
from .browser_utils import BrowserSession, body_text, host_of, normalize_url, safe_goto, settle, shot
from .classifier.page_classifier import CHALLENGE_RE
from .config import RUNS_DIR, RunOptions
from .executor import CRASH_RE, LOGIN_PATH_RE, Evidence, Executor, _validation_blocked
from .healing import find_by_text, find_password, find_search_box, find_submit, find_username, first_visible
from .llm import make_transport
from .models import FAIL, INCONCLUSIVE, PASS, SKIPPED, SMOKE, TestCase, TestResult
from .page_inspector import inspect, label_of
from .planner import WRONG_PW
from .reporting import write_reports
from .safety import is_destructive, is_destructive_url
from .testcases import PLACEHOLDER_LABELS, compile_case
from .version import VERSION

SYNONYMS = [
    {"login", "log in", "sign in", "signin", "sign-in", "log-in"},
    {"register", "sign up", "signup", "sign-up", "create account", "create an account", "join", "registration"},
    {"logout", "log out", "sign out", "signout", "log off"},
    {"forgot password", "forgot your password", "reset password", "forgotten password", "forgot password?"},
    {"home", "homepage", "home page"},
    {"submit", "send", "save", "continue", "ok"},
    {"search", "find", "go"},
    {"contact", "contact us"},
]
PAGE_PATHS = {"login": ["/login", "/signin", "/sign-in", "/account/login", "/user/login", "/auth/login"],
              "register": ["/register", "/signup", "/sign-up", "/account/register", "/user/register"],
              "forgot password": ["/forgot-password", "/password/reset", "/account/forgot-password", "/reset-password"],
              "contact": ["/contact", "/contact-us"]}
JS_HIGHLIGHT = """e => { e.scrollIntoView({block: 'center', inline: 'nearest'});
  e.style.outline = '3px solid #ff3b30'; e.style.outlineOffset = '2px';
  e.style.boxShadow = '0 0 0 6px rgba(255,59,48,.25)'; }"""
JS_UNHIGHLIGHT = "e => { e.style.outline = ''; e.style.outlineOffset = ''; e.style.boxShadow = ''; }"
JS_BANNER = """([ok, msg]) => { let b = document.getElementById('__ta_banner');
  if (!b) { b = document.createElement('div'); b.id = '__ta_banner'; document.documentElement.appendChild(b); }
  b.textContent = msg;
  b.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2147483647;padding:12px 18px;font:600 16px ' +
    'system-ui,Segoe UI,sans-serif;color:#fff;background:' + (ok ? 'rgba(26,127,55,.93)' : 'rgba(207,34,46,.93)') +
    ';box-shadow:0 -2px 12px rgba(0,0,0,.3)'; }"""
JS_CLICKABLES = """() => Array.from(document.querySelectorAll('a,button,[role=button],[role=link],[role=tab],[role=menuitem],input[type=submit],input[type=button]'))
  .filter(e => e.offsetParent !== null).map(e => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' '))
  .filter(t => t && t.length < 40)"""
JS_FIELDS = """() => Array.from(document.querySelectorAll('input:not([type=hidden]),textarea,select'))
  .filter(e => e.offsetParent !== null).map(e => {
    const l = e.labels && e.labels[0] ? e.labels[0].innerText : '';
    return (l || e.placeholder || e.getAttribute('aria-label') || e.name || e.id || '').trim().replace(/\\s+/g, ' '); })
  .filter(t => t && t.length < 40)"""


def _fake_user() -> str:
    return "ta.nouser." + "".join(random.choices(string.ascii_lowercase + string.digits, k=6)) + "@example.com"


def variants(target: str) -> list:
    t = (target or "").strip()
    low = t.lower().rstrip("?.! ")
    out = [t]
    for group in SYNONYMS:
        if low in group:
            out += [g for g in group if g != low]
    return list(dict.fromkeys(v for v in out if v))


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def _css(s: str) -> str:
    """Safe inside a CSS attribute value in single quotes."""
    return (s or "").replace("\\", "\\\\").replace("'", "\\'")


class ScriptedRun:
    """Same interface as AutonomousAgent: run(), stop(), progress - plus frame / frame_seq for the live view."""

    def __init__(self, opts: RunOptions, cases: list, *, source: str = "your test cases", watch: bool = False,
                 allow_risky: bool = False, requirement: dict | None = None, parent: str = ""):
        self.opts = opts
        self.run_id = opts.run_id or time.strftime("%Y%m%d_%H%M%S")
        self.run_dir = RUNS_DIR / self.run_id
        self.cases = cases
        self.source = source
        self.watch = watch
        self.allow_risky = allow_risky
        self.requirement = requirement          # {"title", "text", "tables"} from Confluence, when no cases yet
        self.parent = parent
        self._stop = False
        self.frame, self.frame_seq = None, 0
        self.real_user_wrong_tries = 0
        self._transport = None
        self._get_transport = lambda: None
        self.fake_user = _fake_user()
        self.progress = {"run_id": self.run_id, "version": VERSION, "state": "starting", "current_url": "",
                         "pages_done": 0, "counts": {}, "log": [], "summary": "", "report": None,
                         "mode": "cases", "watch": watch, "parent": parent, "cases": []}

    # ----- plumbing ---------------------------------------------------------------------------------
    def stop(self):
        self._stop = True

    def log(self, msg: str):
        line = time.strftime("%H:%M:%S ") + msg
        print(f"[{self.run_id}] {msg}")
        self.progress["log"] = (self.progress["log"] + [line])[-200:]

    def _publish(self):
        """Hand the web thread fresh copies (it reads while we write)."""
        self.progress["cases"] = json.loads(json.dumps(self._rows))

    def _frame_from(self, page):
        try:
            self.frame = page.screenshot(type="jpeg", quality=70)
            self.frame_seq += 1
            (self.run_dir / "live.png").write_bytes(page.screenshot())
        except Exception:
            pass

    def _start_stream(self, ctx, page):
        """Watch mode: stream the browser as video frames (Chromium screencast)."""
        try:
            cdp = ctx.new_cdp_session(page)

            def on_frame(p):
                self.frame = base64.b64decode(p["data"])
                self.frame_seq += 1
                try:
                    cdp.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
                except Exception:
                    pass

            cdp.on("Page.screencastFrame", on_frame)
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 70, "maxWidth": 1366, "maxHeight": 850})
            return cdp
        except Exception as e:
            self.log(f"Live video not available ({str(e).splitlines()[0][:80]}) - showing a picture per step")
            return None

    def _pause(self, page, ms: int):
        page.wait_for_timeout(ms)            # (not time.sleep: video frames arrive while Playwright waits)

    def _show(self, page, ms_watch: int = 700):
        if self.watch:
            self._pause(page, ms_watch)
        else:
            self._frame_from(page)

    def _resolve(self, v: str) -> str:
        return (v.replace("{username}", self.opts.username).replace("{password}", self.opts.password)
                 .replace("{wrong_password}", WRONG_PW).replace("{fake_user}", self.fake_user))

    @staticmethod
    def _shown(v: str) -> str:
        return PLACEHOLDER_LABELS.get(v, repr(v[:60]) if v else "nothing (left empty)")

    # ----- preparing the cases ----------------------------------------------------------------------
    def _prepare(self, session):
        def get_transport():
            if self._transport is None:
                self._transport = make_transport(self.opts.llm, session.playwright)
                if self._transport is None:
                    raise RuntimeError("no AI chosen")
            return self._transport

        self._get_transport = get_transport
        if self.requirement and not self.cases:
            if self.opts.llm == "none":
                raise RuntimeError("This Confluence page has requirements but no test-case table. Choose an AI "
                                   "(e.g. ChatGPT website) so it can write the test cases from them.")
            elements = []
            page = session.new_context().new_page()
            ok, _, _ = safe_goto(page, self.opts.start_url)
            if ok and not CHALLENGE_RE.search(page.title() + body_text(page, 800)):
                elements = [f"{e['kind']}: {label_of(e)}" for e in inspect(page).elements if label_of(e)]
            page.context.close()
            cases, _ = generate_from_requirements(get_transport(), self.requirement.get("title", ""),
                                                  self.requirement.get("text", ""), elements, self.log)
            if not cases:
                raise RuntimeError("The AI's answer had no usable test cases. Try again, or paste test cases.")
            self.log(f"{len(cases)} test case(s) written from the Confluence page "
                     f"'{self.requirement.get('title', '')}'")
            self.cases = cases
        compiled = [c if "actions" in c else compile_case(c) for c in self.cases]
        unclear = [c for c in compiled if c["not_understood"]]
        if unclear and self.opts.llm != "none":
            try:
                fixed, _ = rewrite_cases(get_transport(), unclear, self.log)
                by_id = {f["id"]: compile_case(f) for f in fixed}
                for i, c in enumerate(compiled):
                    f = by_id.get(c["id"])
                    if c["not_understood"] and f and not f["not_understood"]:
                        compiled[i] = {**f, "rewritten_by_ai": True, "original_steps": c["steps"]}
                        self.log(f"{c['id']}: steps rewritten by the AI so the bot can follow them")
            except Exception as e:
                self.log(f"The AI could not rewrite the unclear steps: {str(e).splitlines()[0][:150]}")
        return compiled

    def _recheck_case(self, session, executor, c, row, r):
        """An AI-written test case (kept in the brain) failed: the AI rechecks it. A wrong case is corrected,
        stored, and run again right away; a real bug is reported as such."""
        try:
            verdict, reason, fixed = recheck_case(self._get_transport(), c, r.actual,
                                                  r.signals.get("page_has") or {}, self.log)
        except Exception as e:
            self.log(f"Recheck skipped: {str(e).splitlines()[0][:150]}")
            return r
        if verdict is None:
            self.log("The AI's recheck answer was not usable")
            return r
        if verdict == "site_bug":
            r.actual += f" | Rechecked by the AI: this looks like a REAL site problem - {reason}"
            r.explanation = r.actual
            row["reason"] = r.actual
            self._publish()
            self.log(f"Recheck {c['id']}: the AI says this is a real site problem - {reason[:120]}")
            return r
        update_cached(c["ai_key"], c["id"], fixed)
        if not fixed:
            r.actual += f" | Rechecked by the AI: the test case was wrong for this site ({reason}) - removed from the brain."
            r.status = SKIPPED
            r.explanation = row["reason"] = r.actual
            row["status"] = SKIPPED
            self._publish()
            return r
        new = compile_case({**fixed, "ai_key": c["ai_key"]})
        if new["not_understood"]:
            self.log(f"Recheck {c['id']}: the AI's correction has steps the bot can't follow - keeping the failure")
            return r
        self.log(f"Recheck {c['id']}: the test case was wrong for this site ({reason[:100]}) - corrected, running it again")
        row.update(title=f"{c['title']} (corrected by the AI)", ai=True, status="running", reason="",
                   steps=[{"text": a["text"], "status": "", "detail": ""} for a in new["actions"]],
                   checks=[{"text": a["text"], "status": "", "detail": ""} for a in new["checks"]])
        self._publish()
        c.clear()
        c.update({**new, "title": f"{new['title']} (corrected by the AI)", "rechecked": True})
        r2 = self._run_case(session, executor, c, row)
        r2.actual = f"(First try failed: the AI corrected the test case - {reason}) " + r2.actual
        row["reason"] = r2.explanation = r2.actual
        self._publish()
        return r2

    # ----- main loop --------------------------------------------------------------------------------
    def run(self) -> dict:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        started = time.strftime("%Y-%m-%d %H:%M:%S")
        session = BrowserSession(self.opts.headless)
        results, final_state = [], "error"
        self._rows = []
        try:
            session.start()
            self.progress["state"] = "running"
            self.log(f"Testing {self.source} on {self.opts.start_url}" + (" - watch mode" if self.watch else ""))
            compiled = self._prepare(session)
            (self.run_dir / "cases.json").write_text(json.dumps(compiled, indent=2, ensure_ascii=False), encoding="utf-8")
            self._rows = [{"id": c["id"], "title": c["title"], "status": "waiting", "reason": "", "failed_step": None,
                           "screenshot": None, "ai": bool(c.get("rewritten_by_ai")),
                           "steps": [{"text": a["text"], "status": "", "detail": ""} for a in c["actions"]],
                           "checks": [{"text": a["text"], "status": "", "detail": ""} for a in c["checks"]]}
                          for c in compiled]
            self._publish()
            self.log(f"{len(compiled)} test case(s) to run")
            executor = Executor(session, None, self.opts, self.run_dir, self.log)
            blocked = None
            for i, c in enumerate(compiled):
                if self._stop:
                    break
                row = self._rows[i]
                if blocked:
                    r = self._finish(c, row, SKIPPED, f"BLOCKED: not run - the site's security check page "
                                                      f"stopped {blocked} already (see there).", {"blocked": True})
                else:
                    row["status"] = "running"
                    self._publish()
                    r = self._run_case(session, executor, c, row)
                    if r.signals.get("blocked"):
                        blocked = c["id"]
                    elif r.status == FAIL and c.get("ai_key") and not c.get("rechecked") and \
                            self.opts.llm != "none" and not self._stop:
                        r = self._recheck_case(session, executor, c, row, r)
                results.append(r)
                counts = dict(self.progress["counts"])
                counts[r.status] = counts.get(r.status, 0) + 1
                self.progress["counts"] = counts
                self.log(f"{r.status:<12} {c['id']}  {c['title'][:70]}" + (f"  -> {r.actual[:120]}" if r.status != PASS else ""))
            # save again: test cases corrected by the AI during the run are what "Run again" should replay
            (self.run_dir / "cases.json").write_text(json.dumps(compiled, indent=2, ensure_ascii=False), encoding="utf-8")
            final_state = "stopped" if self._stop else "done"
        except Exception as e:
            self.log(f"Run failed: {e}")
            traceback.print_exc()
        finally:
            if self._transport is not None:
                try:
                    self._transport.close()
                except Exception:
                    pass
            session.stop()
            meta = {"run_id": self.run_id, "version": VERSION, "start_url": self.opts.start_url, "mode": "test cases",
                    "username_given": bool(self.opts.username), "llm": self.opts.llm,
                    "suites": [f"{self.source} ({len(self._rows)} test case(s))"], "parent": self.parent,
                    "started": started, "finished": time.strftime("%Y-%m-%d %H:%M:%S")}
            try:
                head = ("Watch-mode re-run" if self.watch else "Your test cases") + f": {len(results)} run"
                self.progress["summary"] = write_reports(self.run_dir, meta, results, [], head)
                self.progress["report"] = "report.html"
                self.log(self.progress["summary"])
            except Exception as e:
                self.log(f"Could not write the report: {e}")
            self._publish()
            self.progress["state"] = final_state
        return self.progress

    def _finish(self, c, row, status, reason, signals=None, steps=None, failed_step=None, screenshot=None):
        row.update(status=status, reason=reason, failed_step=failed_step,
                   screenshot=screenshot and screenshot.replace("\\", "/").split(f"/{self.run_id}/")[-1])
        self._publish()
        case = TestCase(id=c["id"], name=c["title"], expected="; ".join(c.get("expected") or []) or "-",
                        kind="scripted", page_url=self.opts.start_url, page_type="test case", source="user",
                        data={"steps": c.get("steps", [])})
        r = TestResult(case=case, status=status, actual=reason, steps=steps or [], screenshot=screenshot,
                       signals=signals or {})
        r.explanation, r.blame = reason, ("website" if status == FAIL and (signals or {}).get("site_problem")
                                          else "needs_review" if status in (FAIL, INCONCLUSIVE) else "none")
        return r

    # ----- one test case ----------------------------------------------------------------------------
    def _run_case(self, session, executor, c, row) -> TestResult:
        if c["not_understood"]:
            bad = c["not_understood"][0]
            for s, a in zip(row["steps"], c["actions"]):
                s["status"] = "unclear" if a["do"] == "unknown" else ""
            return self._finish(c, row, SKIPPED,
                                f"Not run: the bot does not understand {bad['where']} ('{bad['text'][:80]}'). Write it like "
                                "'Click \"Sign in\"' or 'Enter \"abc\" in \"Email\"', or switch on an AI to rewrite it.",
                                {"not_understood": True})
        ctx = session.new_context(use_auth=False)
        page = ctx.new_page()
        page.set_default_timeout(10000)
        ev = Evidence(page, host_of(self.opts.start_url))
        stream = self._start_stream(ctx, page) if self.watch else None
        status, reason, signals, failed = PASS, "", {}, None
        try:
            first = c["actions"][0] if c["actions"] else None
            if not (first and first["do"] == "goto"):
                ok, code, err = safe_goto(page, self.opts.start_url)
                ev.step(f"Opened {self.opts.start_url} (HTTP {code or '?'})")
                if not ok:
                    return self._end(c, row, page, ctx, ev, FAIL, f"The website did not open: {err}", {"nav_error": err})
                blocked = self._blocked(page)
                if blocked:
                    return self._end(c, row, page, ctx, ev, SKIPPED, blocked, {"blocked": True})
            self._show(page)

            for n, (a, srow) in enumerate(zip(c["actions"], row["steps"]), 1):
                if self._stop:
                    return self._end(c, row, page, ctx, ev, SKIPPED, "Stopped by you.", {})
                srow["status"] = "running"
                failed = n
                self._publish()
                self.progress["current_url"] = page.url
                ok, detail, sig = self._do(page, ctx, executor, a, ev)
                srow["status"], srow["detail"] = ("ok" if ok else "skipped" if sig.get("safety_block") else "failed"), detail
                self._publish()
                if a["do"] == "goto" and ok:
                    blocked = self._blocked(page)
                    if blocked:
                        return self._end(c, row, page, ctx, ev, SKIPPED, blocked, {"blocked": True})
                if not ok:
                    st = SKIPPED if sig.get("safety_block") else FAIL
                    return self._end(c, row, page, ctx, ev, st, f"Step {n} ('{a['text'][:80]}'): {detail}", sig,
                                     failed_step=n)
                self._show(page)

            # expected results
            manual, passed, fails = [], 0, []
            settle(page, 4000)
            for a, crow in zip(c["checks"], row["checks"]):
                if a["do"] == "manual":
                    crow["status"], crow["detail"] = "manual", "Not checkable by the bot - look at the screenshot."
                    manual.append(a["text"])
                    continue
                ok, detail = self._verify(page, executor, a)
                crow["status"], crow["detail"] = ("ok" if ok else "failed"), detail
                self._publish()
                if ok:
                    passed += 1
                else:
                    fails.append(f"Expected '{a['text'][:90]}' - {detail}")
            if CRASH_RE.search(body_text(page)) and not fails:
                fails.append("The page shows a technical error ('%s')." % CRASH_RE.search(body_text(page)).group(0))
            if ev.server_errors and not fails:
                fails.append("The server returned an error: " + ev.server_errors[0])
            if fails:
                status, reason, signals = FAIL, " | ".join(fails), {"site_problem": True}
            elif passed:
                status, reason = PASS, f"All steps worked and {passed} expected result(s) were confirmed." + (
                    f" Check by eye: {'; '.join(manual)}" if manual else "")
            elif manual:
                status, reason = INCONCLUSIVE, ("All steps worked, but the expected result can't be checked by the "
                                                "bot - look at the screenshot: " + "; ".join(manual))
            else:
                status, reason = SMOKE, "All steps worked. No expected result was given, so nothing was verified."
            return self._end(c, row, page, ctx, ev, status, reason, signals)
        except Exception as e:
            return self._end(c, row, page, ctx, ev, FAIL, "The bot hit an unexpected error: " +
                             (str(e).splitlines()[0][:200] if str(e) else e.__class__.__name__), {}, failed_step=failed)
        finally:
            if stream is not None:
                try:
                    stream.send("Page.stopScreencast")
                except Exception:
                    pass
            try:
                ctx.close()
            except Exception:
                pass

    def _end(self, c, row, page, ctx, ev, status, reason, signals, failed_step=None):
        """Final picture with a green/red bar saying what happened, so the screenshot explains itself."""
        if status == FAIL:
            # what the page had when it failed - the AI needs this to recheck a test case
            def items(js):
                try:
                    return list(dict.fromkeys(page.evaluate(js)))[:30]
                except Exception:
                    return []
            signals = {**signals, "page_has": {"url": page.url, "clickables": items(JS_CLICKABLES),
                                               "fields": items(JS_FIELDS)}}
        try:
            msg = ("PASSED - " if status == PASS else "FAILED - " if status == FAIL else f"{status} - ") + reason
            page.evaluate(JS_BANNER, [status == PASS, msg[:300]])
            self._pause(page, 1500 if self.watch else 150)
        except Exception:
            pass
        path = shot(page, self.run_dir / "shots" / f"{re.sub(r'[^A-Za-z0-9_-]', '_', c['id'])}.png")
        self._frame_from(page)
        steps = list(ev.steps)
        sig = dict(signals)
        for k, v in (("server_errors", ev.server_errors), ("dialogs", ev.dialogs), ("js_errors", ev.js_errors)):
            if v:
                sig.setdefault(k, v[:5])
        return self._finish(c, row, status, reason, sig, steps, failed_step, path)

    def _blocked(self, page):
        try:
            title = page.title()
        except Exception:
            title = ""
        if CHALLENGE_RE.search(f"{title}\n{body_text(page, 1500)}") and len(body_text(page, 3000)) < 1500:
            return (f"BLOCKED: instead of the website, its security check page was shown ('{title[:60]}'). The site "
                    "would not let this automated browser in, so the steps could not be run. The site team must "
                    "allow this computer (or switch the check off for the test site).")
        return None

    # ----- finding things on the page ---------------------------------------------------------------
    def _near(self, page, js) -> str:
        try:
            items = list(dict.fromkeys(page.evaluate(js)))[:15]
        except Exception:
            items = []
        return ", ".join(f"'{t}'" for t in items) if items else "none"

    def _find(self, page, target: str, kind: str = "any"):
        t = (target or "").strip()
        tl = t.lower()
        if kind == "field" and tl in ("username", "user name", "email", "e-mail", "user id"):
            el, _ = find_username(page)
            return el
        if kind == "field" and tl in ("password", "pwd"):
            return find_password(page)
        for v in variants(t):
            pat = re.compile(r"^\s*" + re.escape(v) + r"\s*[?:*.!]*\s*$", re.I)
            loose = re.compile(re.escape(v), re.I)
            if kind == "field":
                makers = [lambda: page.get_by_label(v), lambda: page.get_by_placeholder(v),
                          lambda: page.get_by_role("textbox", name=loose), lambda: page.get_by_label(loose),
                          lambda: page.get_by_placeholder(loose),
                          lambda: page.locator(f"input[name*='{_slug(v)}' i], textarea[name*='{_slug(v)}' i], "
                                               f"input[id*='{_slug(v)}' i], input[aria-label*='{_css(v)}' i]")]
            elif kind == "select":
                makers = [lambda: page.get_by_label(v), lambda: page.get_by_role("combobox", name=loose),
                          lambda: page.get_by_label(loose),
                          lambda: page.locator(f"select[name*='{_slug(v)}' i], select[id*='{_slug(v)}' i]")]
            elif kind == "checkbox":
                makers = [lambda: page.get_by_role("checkbox", name=loose), lambda: page.get_by_label(loose),
                          lambda: page.get_by_text(loose)]
            else:
                makers = [lambda: page.get_by_role("button", name=pat), lambda: page.get_by_role("link", name=pat),
                          lambda: page.get_by_role("tab", name=pat), lambda: page.get_by_role("menuitem", name=pat),
                          lambda: page.locator(f"input[type=submit][value='{_css(v)}' i], "
                                               f"input[type=button][value='{_css(v)}' i]"),
                          lambda: page.get_by_text(pat),
                          lambda: page.get_by_role("button", name=loose), lambda: page.get_by_role("link", name=loose),
                          lambda: page.get_by_label(loose), lambda: page.get_by_placeholder(loose),
                          lambda: page.get_by_text(loose)]
            for make in makers:
                try:
                    el = first_visible(make())
                    if el is not None:
                        return el
                except Exception:
                    continue
        return find_by_text(page, t) if kind == "any" else None

    def _find_wait(self, page, target, kind="any", seconds: float = 5.0):
        end = time.time() + seconds
        while True:
            el = self._find(page, target, kind)
            if el is not None or time.time() >= end:
                return el
            page.wait_for_timeout(500)

    def _mark(self, el):
        try:
            el.evaluate(JS_HIGHLIGHT)
        except Exception:
            pass

    def _unmark(self, el):
        try:
            el.evaluate(JS_UNHIGHLIGHT)
        except Exception:
            pass

    def _risky(self, el, target) -> bool:
        if self.allow_risky:
            return False
        try:
            href = el.get_attribute("href") or ""
            txt = f"{el.inner_text(timeout=1000) or ''} {el.get_attribute('value') or ''}"
        except Exception:
            href, txt = "", ""
        return is_destructive(target) or is_destructive(txt) or is_destructive_url(href)

    # ----- doing one step ---------------------------------------------------------------------------
    def _do(self, page, ctx, executor, a, ev):
        """-> (ok, what happened, signals)"""
        do, target, raw_value = a["do"], a["target"], a["value"]
        value = self._resolve(raw_value)
        if ("{username}" in raw_value and not self.opts.username) or ("{password}" in raw_value and not self.opts.password):
            return False, "This step needs the valid username and password - fill them in at the top of the form.", {
                "config": True}

        if do == "note":
            return True, "Context only - nothing to do in the browser", {}
        if do.startswith("verify_"):                      # a BDD 'Then' in the middle of the scenario
            settle(page, 4000)
            ok, detail = self._verify(page, executor, a)
            return ok, detail, {} if ok else {"site_problem": True}

        if do == "goto":
            url = value or self.opts.start_url
            if not re.match(r"^https?://", url):
                url = normalize_url(self.opts.start_url.rstrip("/") + "/" + url.lstrip("/"))
            ok, code, err = safe_goto(page, url)
            ev.step(f"Opened {url} (HTTP {code or '?'})")
            return (ok, f"Opened {url}" if ok else f"Could not open {url}: {err}", {} if ok else {"nav_error": err})

        if do == "open_page":
            return self._open_page(page, target, ev)

        if do == "login":
            return self._login(page, executor, value, ev)

        if do == "press":
            if value == "back":
                page.go_back()
                settle(page)
                ev.step("Went back")
                return True, "Went back to the previous page", {}
            if value == "reload":
                page.reload()
                settle(page)
                ev.step("Reloaded the page")
                return True, "Reloaded", {}
            page.keyboard.press(value)
            page.wait_for_timeout(600)
            settle(page)
            ev.step(f"Pressed {value}")
            return True, f"Pressed {value}", {}

        if do == "wait":
            secs = max(0.0, min(float(value or 2), 60))
            page.wait_for_timeout(int(secs * 1000))
            return True, f"Waited {secs:g} s", {}

        if do == "search":
            box = find_search_box(page) or self._find_wait(page, "search", "field", 3)
            if box is None:
                return False, (f"Could not find a search box on the page ({page.url}). "
                               f"What the page has: {self._near(page, JS_FIELDS)}."), {"missing": "search box"}
            if self.watch:
                self._mark(box)
                self._pause(page, 900)
            try:
                box.fill(value)
                box.press("Enter")
                page.wait_for_timeout(700)
                settle(page, 6000)
            finally:
                if self.watch:
                    self._unmark(box)
            shown = "nothing" if value == "" else self._shown(raw_value) if len(value) <= 60 else f"a {len(value)}-character text"
            ev.step(f"Searched for {shown}")
            return True, f"Searched for {shown}", {}

        if do == "scroll":
            if target:
                el = self._find_wait(page, target)
                if el is None:
                    return False, f"Could not find '{target}' to scroll to.", {"missing": target}
                el.scroll_into_view_if_needed()
            else:
                page.mouse.wheel(0, -2000 if value == "up" else 2000)
            page.wait_for_timeout(500)
            return True, "Scrolled", {}

        kind = {"fill": "field", "select": "select", "check": "checkbox", "uncheck": "checkbox"}.get(do, "any")
        el = self._find_wait(page, target, kind)
        if el is None and kind == "select":
            el = self._find_wait(page, target, "any", 1)          # custom dropdown: a box you click
        if el is None:
            where = JS_FIELDS if kind in ("field", "select") else JS_CLICKABLES
            what = "field" if kind in ("field", "select") else "button, link or text"
            return False, (f"Could not find a {what} called '{target}' on the page ({page.url}). "
                           f"What the page has: {self._near(page, where)}."), {"missing": target}
        if do in ("click", "check", "uncheck", "hover") and self._risky(el, target):
            return False, (f"Did not click '{target}': it looks risky (delete / pay / log out / cancel...). Tick "
                           "'Allow risky steps' if this test really needs it."), {"safety_block": True}
        if self.watch:
            self._mark(el)
            self._pause(page, 900)
        try:
            if do == "click":
                before = page.url
                el.click(timeout=8000)
                page.wait_for_timeout(700)
                settle(page, 6000)
                ev.step(f"Clicked '{target}'" + (f" -> {page.url}" if page.url != before else ""))
                return True, f"Clicked '{target}'" + (f" - now on {page.url}" if page.url != before else ""), {}
            if do == "hover":
                el.hover()
                page.wait_for_timeout(600)
                ev.step(f"Pointed at '{target}'")
                return True, f"Pointed at '{target}'", {}
            if do == "fill":
                el.fill("")
                if value:
                    el.press_sequentially(value, delay=60 if self.watch else 20) if len(value) < 120 else el.fill(value)
                ev.step(f"Typed {self._shown(raw_value)} into '{target}'")
                return True, f"Typed {self._shown(raw_value)} into '{target}'", {}
            if do in ("check", "uncheck"):
                try:
                    el.set_checked(do == "check", timeout=5000)
                except Exception:
                    el.click(timeout=5000)
                ev.step(f"{'Ticked' if do == 'check' else 'Unticked'} '{target}'")
                return True, f"{'Ticked' if do == 'check' else 'Unticked'} '{target}'", {}
            if do == "select":
                return self._select(page, el, target, value, ev)
        finally:
            if self.watch:
                self._unmark(el)
        return False, f"Unknown step type '{do}'", {}

    def _select(self, page, el, target, value, ev):
        tag = (el.evaluate("e => e.tagName") or "").lower()
        if tag == "select":
            opts = el.evaluate("e => Array.from(e.options).map(o => o.label || o.text)")
            pick = next((o for o in opts if o.strip().lower() == value.lower()), None) or \
                next((o for o in opts if value.lower() in o.lower()), None)
            if pick is None:
                return False, f"'{value}' is not in the '{target}' list. The list has: {', '.join(opts[:15])}.", {
                    "missing": value, "site_problem": True}
            el.select_option(label=pick)
        else:
            el.click(timeout=5000)
            page.wait_for_timeout(500)
            opt = first_visible(page.get_by_role("option", name=re.compile(re.escape(value), re.I))) or \
                first_visible(page.get_by_text(value, exact=True))
            if opt is None:
                return False, f"Opened '{target}' but there is no option '{value}'.", {"missing": value}
            if self.watch:
                self._mark(opt)
                self._pause(page, 600)
            opt.click(timeout=5000)
        page.wait_for_timeout(400)
        ev.step(f"Chose '{value}' in '{target}'")
        return True, f"Chose '{value}' in '{target}'", {}

    def _already_on(self, page, target) -> bool:
        url = page.url.lower()
        title = ""
        try:
            title = page.title().lower()
        except Exception:
            pass
        for v in variants(target):
            s = _slug(v)
            if s and (s in url or s.replace("-", "") in url.replace("-", "") or v.lower() in title):
                return True
        if any(v.lower() in ("login", "log in", "sign in") for v in variants(target)) and find_password(page):
            return True
        return False

    def _open_page(self, page, target, ev):
        if not target or target.lower() in ("home", "homepage", "home page", "main", "start"):
            ok, code, err = safe_goto(page, self.opts.start_url)
            ev.step(f"Opened {self.opts.start_url}")
            return (ok, "Opened the start page", {}) if ok else (False, f"Could not open it: {err}", {"nav_error": err})
        if self._already_on(page, target):
            ev.step(f"Already on the '{target}' page ({page.url})")
            return True, f"Already on the '{target}' page", {}
        el = self._find_wait(page, target, "any", 4)
        if el is not None and not self._risky(el, target):
            if self.watch:
                self._mark(el)
                self._pause(page, 900)
            el.click(timeout=8000)
            page.wait_for_timeout(700)
            settle(page, 6000)
            ev.step(f"Opened the '{target}' page by clicking its link -> {page.url}")
            return True, f"Clicked '{target}' - now on {page.url}", {}
        for group, paths in PAGE_PATHS.items():
            if any(v.lower() in variants(group) or v.lower() == group for v in variants(target)):
                for p in paths:
                    url = normalize_url(self.opts.start_url.split("//", 1)[0] + "//" + host_of(self.opts.start_url) + p)
                    try:
                        r = page.request.get(url, timeout=8000, fail_on_status_code=False)
                        if r.status < 400:
                            safe_goto(page, url)
                            ev.step(f"No link to '{target}' - opened {url} directly")
                            return True, f"No link to '{target}' was visible, so opened {url} directly", {}
                    except Exception:
                        continue
        return False, (f"Could not find a link or button to the '{target}' page. Links and buttons on {page.url}: "
                       f"{self._near(page, JS_CLICKABLES)}."), {"missing": target}

    def _login(self, page, executor, mode, ev):
        valid = mode != "invalid"
        if not (self.opts.username and (self.opts.password or not valid)):
            return False, "This step signs in, but no username/password was given at the top of the form.", {"config": True}
        if not valid and self.opts.safe_account_mode:
            if self.real_user_wrong_tries >= 1:
                return False, ("'Protect the account' is on: the one wrong-password try with your real username was "
                               "already used in this run."), {"safety_block": True}
            self.real_user_wrong_tries += 1
        if find_password(page) is None:
            ok, detail, sig = self._open_page(page, "login", ev)
            if not ok:
                return False, "Could not find the sign-in page. " + detail, sig
            page.wait_for_timeout(500)
        pw = find_password(page)
        user, _ = find_username(page)
        if pw is None or user is None:
            return False, (f"No username/password fields on {page.url}. Fields on the page: "
                           f"{self._near(page, JS_FIELDS)}."), {"missing": "login form"}
        for el, v in ((user, self.opts.username), (pw, self.opts.password if valid else WRONG_PW)):
            if self.watch:
                self._mark(el)
            el.fill("")
            el.press_sequentially(v, delay=40 if self.watch else 15)
            if self.watch:
                self._unmark(el)
        btn = find_submit(page)
        before = page.url
        if self.watch and btn is not None:
            self._mark(btn)
            self._pause(page, 800)
        btn.click(timeout=8000) if btn is not None else pw.press("Enter")
        page.wait_for_timeout(1200)
        settle(page, 8000)
        s = executor.read_login_signals(page, before)
        logged_in = not s["error_visible"] and not s["form_present"] and (s["path_left"] or s["auth_marker"])
        ev.step(f"Signed in with {'the valid' if valid else 'a wrong'} password -> {page.url}")
        if valid and not logged_in:
            return False, ("Could not sign in with the username and password you gave"
                           + (f" - the site said: \"{s['error_text'][:120]}\"" if s.get("error_text") else "") + "."), \
                {"login_failed": True}
        return True, ("Signed in" if valid else "Tried to sign in with a wrong password") + f" - now on {page.url}", {}

    # ----- checking one expected result -------------------------------------------------------------
    def _poll(self, page, fn, want: bool, seconds: float):
        end = time.time() + seconds
        while True:
            try:
                got = bool(fn())
            except Exception:
                got = False
            if got == want or time.time() >= end:
                return got
            page.wait_for_timeout(400)

    def _verify(self, page, executor, a):
        do, target, value, neg = a["do"], a["target"], self._resolve(a["value"]), a["negate"]
        want = not neg
        wait = 6 if want else 1.5

        def text_on_page(t):
            if t.lower() in body_text(page, 20000).lower() and first_visible(page.get_by_text(t, exact=False)) is not None:
                return True
            # "I should see 'Candidate name'": a field's label / hint text or a button's caption counts too
            return self._find(page, t) is not None

        if do == "verify_text":
            got = self._poll(page, lambda: text_on_page(value), want, wait)
            return got == want, (f"'{value}' is on the page" if got else f"'{value}' is not on the page") + \
                ("" if got == want else f" (page: {page.url})")
        if do == "verify_element":
            got = self._poll(page, lambda: self._find(page, target) is not None or text_on_page(target), want, wait)
            return got == want, f"'{target}' is {'shown' if got else 'not shown'}" + ("" if got == want else f" on {page.url}")
        if do == "verify_page":
            def on_page():
                if target.lower() in ("home", "homepage", "home page"):
                    return normalize_url(page.url).rstrip("/") == normalize_url(self.opts.start_url).rstrip("/") or \
                        re.search(r"/(home|index)?(\.\w+)?/?$", page.url.split("?")[0], re.I)
                if self._already_on(page, target):
                    return True
                return first_visible(page.locator("h1,h2,h3,[role=heading]").filter(
                    has_text=re.compile(re.escape(target), re.I))) is not None
            got = self._poll(page, on_page, want, wait)
            return got == want, (f"On the '{target}' page" if got else f"Not on the '{target}' page") + f" (now at {page.url})"
        if do == "verify_url":
            got = self._poll(page, lambda: value.lower() in page.url.lower(), want, wait)
            return got == want, f"The address is {page.url}"
        if do == "verify_title":
            got = self._poll(page, lambda: value.lower() in page.title().lower(), want, wait)
            return got == want, f"The page title is '{page.title()[:80]}'"
        if do == "verify_logged_in":
            def logged_in():
                s = executor.read_login_signals(page, self.opts.start_url)
                return s["auth_marker"] or (not s["form_present"] and not s["error_visible"]
                                            and not LOGIN_PATH_RE.search(page.url))
            got = self._poll(page, logged_in, want, wait)
            err = executor._visible_error_text(page)
            return got == want, ("Signed in" if got else "Not signed in") + (f" - the site says \"{err[:100]}\"" if err else "") + \
                f" (now at {page.url})"
        if do == "verify_error":
            def has_error():
                return bool(executor._visible_error_text(page)) or _validation_blocked(page)
            got = self._poll(page, has_error, want, wait)
            err = executor._visible_error_text(page)
            if got:
                return got == want, f"An error is shown" + (f": \"{err[:120]}\"" if err else " (the browser blocked an empty required field)")
            return got == want, "No error message is shown"
        if do == "verify_enabled":
            el = self._find_wait(page, target, "any", 4)
            if el is None:
                return False, f"Could not find '{target}' on the page."
            enabled = el.is_enabled() and (el.get_attribute("aria-disabled") or "").lower() != "true"
            return enabled == want, f"'{target}' is {'enabled' if enabled else 'disabled'}"
        return False, f"Unknown check '{do}'"
