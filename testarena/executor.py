"""Module 8 - Executor: runs each case in a fresh, isolated browser context."""
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlparse

from . import config
from .browser_utils import (body_text, host_of, human_type, is_responsive, normalize_url,
                            safe_goto, same_host, settle, shot, url_path)
from .healing import (find_by_text, find_field, find_password, find_search_box, find_submit, find_username,
                      first_visible, retry_lookup)
from .models import ERROR, FAIL, INCONCLUSIVE, PASS, SKIPPED, SMOKE, TestCase, TestResult
from .page_inspector import AUTH_MARKER_RE, JS_CUSTOM_DROPDOWN
from .safety import is_destructive, is_destructive_url

LOGIN_PATH_RE = re.compile(r"(sign-?in|log-?in|logon|/auth|sso)", re.I)
ERROR_SELECTORS = ("[role=alert], .error, .errors, .alert-danger, .alert-error, .invalid-feedback, "
                   ".text-danger, .field-validation-error, .validation-summary-errors, .help-block, "
                   ".error-message, [class*=error i]")
ERROR_TEXT_RE = re.compile(r"invalid|incorrect|wrong|failed|not\s+found|does\s*n[o']t\s+exist|"
                           r"not\s+recogni[sz]ed|required|try\s+again|unable\s+to|error|denied|"
                           r"locked|too\s+many|enter\s+a\s+valid|(is\s+)?not\s+(a\s+)?valid|must\s+be|"
                           r"can(no|')t\s+be\s+(empty|blank)", re.I)
LOCKOUT_RE = re.compile(r"locked|too\s+many|temporarily\s+(blocked|disabled)|try\s+again\s+later|"
                        r"captcha|unusual\s+activity", re.I)
CRASH_RE = re.compile(r"traceback \(most recent|stack trace|sql syntax|ora-\d{5}|internal server error|"
                      r"fatal error|uncaught exception", re.I)
FORGOT_RE = re.compile(r"forgot|reset\s+(your\s+)?password|trouble\s+(signing|logging)\s+in|can'?t\s+sign\s+in", re.I)
FILTER_BUTTON_RE = re.compile(r"^\s*(search|filter|find|go|apply(\s+filters?)?|reset|clear)\s*$", re.I)
SENT_RE = re.compile(r"\b(sent|check your (e-?mail|inbox)|we('ve| have) emailed)\b", re.I)
JS_INVALID = ("() => Array.from(document.querySelectorAll('input,textarea,select'))"
              ".some(e => e.willValidate && !e.checkValidity())")


# ----- pure judgement (unit-tested) ---------------------------------------------
def describe_signals(s: dict) -> str:
    yn = lambda k: "yes" if s.get(k) else "no"
    err = f" (\"{s['error_text'][:80]}\")" if s.get("error_text") else ""
    parts = [f"form still shown: {yn('form_present')}", f"error shown: {yn('error_visible')}{err}",
             f"left sign-in page: {yn('path_left')}", f"logged-in marker: {yn('auth_marker')}"]
    if s.get("validation_blocked"):
        parts.append("browser blocked the submit (a required field was empty)")
    return "Signals - " + "; ".join(parts) + "."


def judge_login(expect_success: bool, s: dict):
    """Login success needs: no error, no blocked submit, form gone, AND (left the sign-in path OR
    a logged-in marker such as a Logout link). The marker makes single-page-app logins work."""
    form, err, blocked, left, marker = (bool(s.get(k)) for k in
                                        ("form_present", "error_visible", "validation_blocked",
                                         "path_left", "auth_marker"))
    logged_in = not err and not blocked and not form and (left or marker)
    refused = err or blocked or (form and not marker)
    d = describe_signals(s)
    if expect_success:
        if logged_in:
            return PASS, f"Logged in. {d}"
        if refused:
            return FAIL, f"The login did not go through. {d}"
        return INCONCLUSIVE, f"The form went away but there was no sign of being logged in. {d}"
    if logged_in:
        return FAIL, f"Wrong details were ACCEPTED - the site logged in. {d}"
    if refused:
        return PASS, f"Refused, as expected. {d}"
    return INCONCLUSIVE, f"Could not tell whether the login was refused. {d}"


# ----- evidence collector ---------------------------------------------------------
class StopRequested(BaseException):
    """Raised at the next step of a test after the user pressed Stop. A BaseException, so the
    `except Exception` blocks inside the tests cannot swallow it and carry on."""


class Evidence:
    def __init__(self, page, host: str, should_stop=None):
        self.host = host
        self.should_stop = should_stop or (lambda: False)
        self.steps, self.js_errors, self.dialogs, self.server_errors = [], [], [], []
        self.post_requests = 0
        page.on("pageerror", lambda exc: self.js_errors.append(str(exc)[:200]))
        page.on("dialog", self._on_dialog)
        page.on("response", self._on_response)
        page.on("request", self._on_request)

    def _on_dialog(self, d):
        self.dialogs.append(f"{d.type}: {d.message[:100]}")
        try:
            d.dismiss()
        except Exception:
            pass

    def _on_response(self, r):
        try:
            # only real 5xx codes: CDNs use made-up codes (Vercel's checkpoint answers 708)
            if 500 <= r.status < 600 and host_of(r.url) == self.host:
                self.server_errors.append(f"HTTP {r.status} {r.url[:120]}")
        except Exception:
            pass

    def _on_request(self, r):
        if r.method in ("POST", "PUT"):
            self.post_requests += 1

    def step(self, text: str):
        self.steps.append(text)
        if self.should_stop():
            raise StopRequested()


def _first_line(e) -> str:
    return str(e).splitlines()[0][:200] if str(e) else e.__class__.__name__


def _validation_blocked(page) -> bool:
    try:
        return bool(page.evaluate(JS_INVALID))
    except Exception:
        return False


class Executor:
    def __init__(self, session, brain, opts, run_dir, log, should_stop=None, on_page=None):
        self.session, self.brain, self.opts, self.log = session, brain, opts, log
        self.should_stop = should_stop or (lambda: False)
        self.on_page = on_page            # called with each test's page, e.g. to stream it to the live view
        self.run_dir = Path(run_dir)
        self.shots = self.run_dir / "shots"
        self.shots.mkdir(parents=True, exist_ok=True)
        self._last_login_at = 0.0
        self.lockout_seen = False
        self.login_url = None
        self.real_user_wrong_tries = 0     # safe mode allows ONE per run, across every login page

    # ----- entry point -------------------------------------------------------------
    def run(self, case: TestCase, info) -> TestResult:
        t0 = time.time()
        if case.data.get("skip_reason"):
            return TestResult(case=case, status=SKIPPED, actual=case.data["skip_reason"],
                              signals={"no_credentials": True})
        handler = {"login": self._login, "search": self._search, "check": self._check,
                   "consultant": self._consultant}.get(case.kind)
        # Logins, and every check on a login page, start logged out: a signed-in browser would just be
        # redirected away from the login page and test the wrong thing.
        ctx = self.session.new_context(use_auth=(case.kind != "login" and case.page_type != "login"))
        page = ctx.new_page()
        page.set_default_timeout(15000)
        if self.on_page:
            self.on_page(ctx, page)
        ev = Evidence(page, host_of(case.page_url), self.should_stop)
        try:
            res = handler(case, info, page, ctx, ev) if handler else \
                self._res(case, ERROR, f"Unknown test kind '{case.kind}'")
        except StopRequested:
            res = self._res(case, SKIPPED, "Stopped by you before this test finished.", {"stopped": True})
        except Exception as e:
            res = self._res(case, ERROR, "The bot hit an unexpected error: " + _first_line(e))
        try:
            res.screenshot = shot(page, self.shots / f"{re.sub(r'[^A-Za-z0-9_-]', '_', case.id)}.png")
            if res.screenshot:
                shutil.copyfile(res.screenshot, self.run_dir / "live.png")
        except Exception:
            pass
        finally:
            try:
                ctx.close()
            except Exception:
                pass
        res.steps = list(ev.steps)
        for k, v in (("server_errors", ev.server_errors), ("dialogs", ev.dialogs), ("js_errors", ev.js_errors)):
            if v:
                res.signals.setdefault(k, v[:5])
        res.duration_s = round(time.time() - t0, 2)
        return res

    def _res(self, case, status, actual, signals=None) -> TestResult:
        return TestResult(case=case, status=status, actual=actual, signals=signals or {})

    def _open(self, case, page, ev):
        ok, status, err = safe_goto(page, case.page_url)
        ev.step(f"Opened {case.page_url} (HTTP {status or '?'})")
        return ok, status, err

    # ----- login ---------------------------------------------------------------------
    def _throttle(self):
        wait = self.opts.login_attempt_delay_s - (time.time() - self._last_login_at)
        if self._last_login_at and wait > 0:
            time.sleep(wait)
        self._last_login_at = time.time()

    def _visible_error_text(self, page) -> str:
        texts = []
        try:
            loc = page.locator(ERROR_SELECTORS)
            for i in range(min(loc.count(), 25)):
                el = loc.nth(i)
                if not el.is_visible():
                    continue
                t = (el.inner_text(timeout=1000) or "").strip()
                if t and len(t) < 300 and ERROR_TEXT_RE.search(t):
                    texts.append(" ".join(t.split()))
        except Exception:
            pass
        return " | ".join(dict.fromkeys(texts))[:300]

    def _auth_marker(self, page) -> bool:
        try:
            if config.AUTH_MARKER_SELECTOR and first_visible(page.locator(config.AUTH_MARKER_SELECTOR)):
                return True
            if first_visible(page.locator("a, button, [role=button], [role=menuitem]").filter(has_text=AUTH_MARKER_RE)):
                return True
            # a logout link hidden inside a closed user menu still proves we're logged in
            return page.locator("a[href*=logout i], a[href*=signout i], a[href*=sign-out i], "
                                "a[href*=log-out i]").count() > 0
        except Exception:
            return False

    def read_login_signals(self, page, before_url: str) -> dict:
        s = {"form_present": find_password(page) is not None}
        s["error_text"] = self._visible_error_text(page)
        s["error_visible"] = bool(s["error_text"])
        s["validation_blocked"] = s["form_present"] and _validation_blocked(page)
        moved = host_of(before_url) != host_of(page.url) or url_path(before_url) != url_path(page.url)
        s["path_left"] = moved and not LOGIN_PATH_RE.search(url_path(page.url))
        s["url_after"] = page.url
        s["auth_marker"] = self._auth_marker(page)
        return s

    def _login(self, case, info, page, ctx, ev):
        d = case.data
        mode = d.get("mode", "negative")
        if mode != "mask":
            if self.lockout_seen:
                return self._res(case, SKIPPED, "Stopped trying logins: the site showed a lock-out or "
                                                "too-many-attempts message earlier.", {"lockout": True})
            real_user_wrong_pw = (mode != "valid" and self.opts.username and d.get("user") == self.opts.username
                                  and d.get("pw") != self.opts.password)
            if real_user_wrong_pw and self.opts.safe_account_mode:
                if self.real_user_wrong_tries >= 1:
                    return self._res(case, SKIPPED, "Protect the account is on: the one wrong-password try with "
                                                    "your real username was already used earlier in this run.",
                                     {"safety_block": True})
                self.real_user_wrong_tries += 1
            self._throttle()
        ok, status, err = self._open(case, page, ev)
        if not ok:
            return self._res(case, FAIL, f"The login page did not open: {err}", {"nav_error": err})
        pw = retry_lookup(lambda: find_password(page))
        if pw is None:
            return self._res(case, SKIPPED, "No password field was found on this page.", {"missing": "password field"})

        if mode == "mask":
            t1 = (pw.get_attribute("type") or "").lower()
            human_type(pw, "Secret123!")
            t2 = (pw.get_attribute("type") or "").lower()
            ev.step(f"Typed into the password field (type before: {t1}, after: {t2})")
            if t1 == t2 == "password":
                return self._res(case, PASS, "The password shows as dots while typing.")
            return self._res(case, FAIL, f"The password can be read while typing (field type is '{t2}').",
                             {"site_problem": True})

        fp = info.fingerprint if info else ""
        pref = self.brain.preferred_locator(fp, "username") if fp else None
        found = retry_lookup(lambda: (lambda r: r if r[0] is not None else None)(find_username(page, pref)))
        user_el, ustrat = found if found else (None, None)
        username = d.get("user", "")
        if user_el is None and username:
            return self._res(case, SKIPPED, "No username or email field was found on this page.",
                             {"missing": "username field"})
        if user_el is not None:
            human_type(user_el, username) if username else user_el.fill("")
            is_valid = bool(self.opts.username) and username == self.opts.username
            ev.step(("Typed the valid username" if is_valid else
                     f"Typed username {username[:40]!r}" if username else "Left the username empty")
                    + f" (found by {ustrat})")
        password = d.get("pw", "")
        human_type(pw, password) if password else pw.fill("")
        ev.step("Typed a password" if password else "Left the password empty")

        before, posts = page.url, ev.post_requests
        if mode == "enter":
            pw.press("Enter")
            ev.step("Pressed Enter in the password field")
        else:
            btn = retry_lookup(lambda: find_submit(page))
            if btn is None:
                pw.press("Enter")
                ev.step("No sign-in button found, so pressed Enter")
            else:
                btn.click(timeout=8000)
                ev.step("Clicked the sign-in button")
        # Nothing below is retried: a second submit could count as another login attempt.
        page.wait_for_timeout(1000)
        settle(page)

        s = self.read_login_signals(page, before)
        s["submitted"] = ev.post_requests > posts or page.url != before
        if LOCKOUT_RE.search(s.get("error_text", "")):
            self.lockout_seen = True
            s["lockout"] = True
        status, reason = judge_login(mode == "valid", s)
        if mode == "enter" and status == PASS and not (s["submitted"] or s["error_visible"] or s["validation_blocked"]):
            status, reason = FAIL, "Pressing Enter did not submit the form. " + describe_signals(s)
            s["site_problem"] = True
        if mode != "valid":
            if ev.dialogs:
                status, reason = FAIL, "A browser pop-up appeared after submitting (possible script injection): " + ev.dialogs[0]
                s["site_problem"] = True
            elif ev.server_errors:
                status, reason = FAIL, "The server returned an error: " + ev.server_errors[0]
                s["site_problem"] = True
        if status == FAIL and "ACCEPTED" in reason:
            s["site_problem"] = s["security"] = True
        if mode == "valid" and status == PASS:
            self.session.storage_state = ctx.storage_state()
            s["post_login_url"] = page.url
            self.login_url = case.page_url
            if fp and ustrat:
                self.brain.remember_locator(fp, "username", ustrat)
        return self._res(case, status, reason, s)

    def relogin(self) -> bool:
        if not (self.login_url and self.opts.username and self.opts.password):
            return False
        tmp = TestCase(id="session-relogin", name="Sign in again to keep the session", expected="Logged in",
                       kind="login", page_url=self.login_url, page_type="login",
                       data={"mode": "valid", "user": self.opts.username, "pw": self.opts.password})
        return self.run(tmp, None).status == PASS

    # ----- search --------------------------------------------------------------------
    def _search(self, case, info, page, ctx, ev):
        ok, status, err = self._open(case, page, ev)
        if not ok:
            return self._res(case, FAIL, f"The page did not open: {err}", {"nav_error": err})
        box = retry_lookup(lambda: find_search_box(page))
        if box is None:
            return self._res(case, SKIPPED, "No search box was found.", {"missing": "search box"})
        before_url, before_text = page.url, body_text(page)
        term = case.data.get("term", "")
        box.fill(term)
        box.press("Enter")
        ev.step(f"Searched for {term[:40]!r}" if term else "Pressed Enter in an empty search box")
        page.wait_for_timeout(800)
        settle(page)
        after_text = body_text(page)
        if not is_responsive(page):
            return self._res(case, FAIL, "The page stopped responding.", {"site_problem": True})
        if ev.server_errors:
            return self._res(case, FAIL, "Server error after searching: " + ev.server_errors[0], {"site_problem": True})
        m = CRASH_RE.search(after_text)
        if m:
            return self._res(case, FAIL, f"The page showed a technical error ('{m.group(0)}').", {"site_problem": True})
        if ev.dialogs:
            return self._res(case, FAIL, "A pop-up appeared (possible script injection): " + ev.dialogs[0],
                             {"site_problem": True})
        if case.data.get("expect_change"):
            if page.url != before_url or after_text != before_text:
                return self._res(case, PASS, "Results or a message appeared after searching.")
            return self._res(case, FAIL, "Nothing visible happened after searching.", {"site_problem": True})
        return self._res(case, PASS, "The page handled it without breaking.")

    # ----- generic checks --------------------------------------------------------------
    def _check(self, case, info, page, ctx, ev):
        name = case.data.get("check")
        fn = getattr(self, f"_chk_{name}", None)
        if fn is None:
            return self._res(case, ERROR, f"Unknown check '{name}'")
        ok, status, err = self._open(case, page, ev)
        if not ok:
            return self._res(case, FAIL, f"The page did not open: {err}", {"nav_error": err})
        return fn(case, info, page, ctx, ev, status)

    def _chk_status(self, case, info, page, ctx, ev, status):
        if status == 0 or status < 400:
            return self._res(case, PASS, f"Opened normally (HTTP {status or 'OK'}).")
        return self._res(case, FAIL, f"The server answered HTTP {status}.", {"http_status": status, "site_problem": True})

    def _chk_title(self, case, info, page, ctx, ev, status):
        t = (page.title() or "").strip()
        return self._res(case, PASS, f"Title: '{t[:80]}'.") if t else \
            self._res(case, FAIL, "The page has no title.", {"site_problem": True})

    def _chk_js_errors(self, case, info, page, ctx, ev, status):
        page.wait_for_timeout(1500)
        if not ev.js_errors:
            return self._res(case, PASS, "No script errors.")
        return self._res(case, FAIL, f"{len(ev.js_errors)} script error(s): " + " | ".join(ev.js_errors[:3]),
                         {"site_problem": True})

    def _chk_links(self, case, info, page, ctx, ev, status):
        urls = list(dict.fromkeys(normalize_url(h) for h, label in info.link_items()
                                  if same_host(h, case.page_url) and not is_destructive_url(h)
                                  and not is_destructive(label)))[:15]
        if not urls:
            return self._res(case, SKIPPED, "No links to check on this page.")
        broken = []
        for u in urls:
            try:
                r = ctx.request.get(u, timeout=10000, max_redirects=5, fail_on_status_code=False)
                if r.status >= 400:
                    broken.append(f"{r.status} {u}")
            except Exception:
                broken.append(f"no response {u}")
        ev.step(f"Checked {len(urls)} link(s)")
        if broken:
            return self._res(case, FAIL, f"{len(broken)} broken link(s): " + " | ".join(broken[:5]), {"site_problem": True})
        return self._res(case, PASS, f"All {len(urls)} checked links open.")

    def _chk_images(self, case, info, page, ctx, ev, status):
        data = page.evaluate("() => { const imgs = Array.from(document.images); return {total: imgs.length, "
                             "broken: imgs.filter(i => i.complete && i.naturalWidth === 0 && i.getAttribute('src'))"
                             ".map(i => i.src).slice(0, 10)}; }")
        if not data["total"]:
            return self._res(case, SKIPPED, "No images on this page.")
        if data["broken"]:
            return self._res(case, FAIL, f"{len(data['broken'])} broken image(s): " + " | ".join(data["broken"][:3]),
                             {"site_problem": True})
        return self._res(case, PASS, f"All {data['total']} images load.")

    def _chk_dropdowns(self, case, info, page, ctx, ev, status):
        sels, tested, problems = page.locator("select"), [], []
        try:
            for i in range(min(sels.count(), 8)):
                if len(tested) >= 5:
                    break
                sel = sels.nth(i)
                if not sel.is_visible() or sel.is_disabled():
                    continue
                opts = sel.locator("option")
                n = opts.count()
                if n < 2:
                    continue
                name = sel.get_attribute("name") or sel.get_attribute("id") or f"dropdown {i + 1}"
                before = sel.input_value()
                # o.value is what input_value() reports; an empty value="" placeholder must compare as ""
                values = sel.evaluate("s => Array.from(s.options).map(o => o.disabled ? null : o.value)")
                idx = next((j for j, v in enumerate(values) if v is not None and v != before), None)
                if idx is None:
                    continue
                sel.select_option(index=idx)
                after = sel.input_value()
                tested.append(name)
                ev.step(f"Chose option {idx + 1} in '{name}'")
                if after == before:
                    problems.append(name)
                if url_path(page.url) != url_path(case.page_url):
                    break   # the choice navigated away; stop here
        except Exception as e:
            ev.step(f"Stopped early: {_first_line(e)}")
        if len(tested) < 5 and url_path(page.url) == url_path(case.page_url):
            self._custom_dropdowns(page, ev, tested, problems, 5 - len(tested))
        if not tested:
            return self._res(case, SKIPPED, "No dropdown with a choosable option was found.")
        if problems:
            return self._res(case, FAIL, "The choice did not stick in: " + ", ".join(problems), {"site_problem": True})
        return self._res(case, PASS, f"Chose an option in {len(tested)} dropdown(s).")

    def _custom_dropdowns(self, page, ev, tested, problems, limit):
        """JavaScript dropdowns (no <select>): click the box, pick a different option from the list that
        opens ([role=option] or a list item), and check the box now shows it. Choosing never submits."""
        start_path = url_path(page.url)
        try:
            n = page.evaluate("() => {" + JS_CUSTOM_DROPDOWN + """
                let i = 0;
                for (const el of document.querySelectorAll(CUSTOM_DROPDOWN_CSS)) {
                  const r = el.getBoundingClientRect();
                  if (r.width && r.height && isCustomDropdown(el)) el.setAttribute('data-ta-dd', i++);
                }
                return i; }""")
        except Exception as e:
            ev.step(f"Could not look for custom dropdowns: {_first_line(e)}")
            return
        for i in range(min(n, 8)):
            if limit <= 0 or url_path(page.url) != start_path:
                break
            box = page.locator(f"[data-ta-dd='{i}']")
            try:
                if not box.is_visible():
                    continue
                before = " ".join((box.inner_text(timeout=2000) or "").split())
                name = before or f"dropdown {len(tested) + 1}"
                box.click(timeout=5000)
                choice = None
                for _ in range(6):            # options are often loaded after the box opens
                    page.wait_for_timeout(300)
                    opts = page.locator("[role=listbox] [role=option], [role=option], [role=listbox] li")
                    for j in range(min(opts.count(), 30)):
                        o = opts.nth(j)
                        t = " ".join((o.inner_text(timeout=1000) or "").split())
                        if (t and t != before and o.is_visible() and not is_destructive(t)
                                and not re.match(r"^[\W_]*(select|choose)\b", t, re.I)
                                and o.get_attribute("aria-disabled") != "true"):
                            choice = (o, t)
                            break
                    if choice:
                        break
                if not choice:
                    page.keyboard.press("Escape")
                    ev.step(f"Opened '{name}' but no option to choose appeared")
                    continue
                choice[0].click(timeout=5000)
                page.wait_for_timeout(400)
                after = " ".join((box.inner_text(timeout=2000) or "").split()) if box.count() else ""
                tested.append(name)
                limit -= 1
                ev.step(f"Opened '{name}' and chose '{choice[1][:40]}'")
                if choice[1] not in after and url_path(page.url) == start_path:
                    problems.append(f"{name} (shows '{after[:40]}')")
            except Exception as e:
                ev.step(f"Dropdown '{i + 1}': {_first_line(e)}")

    def _chk_https(self, case, info, page, ctx, ev, status):
        host = urlparse(page.url).hostname or ""
        if host in ("localhost", "127.0.0.1", "::1"):
            return self._res(case, SKIPPED, "Not checked: this is a site running on this computer.")
        if urlparse(page.url).scheme != "https":
            return self._res(case, FAIL, f"The login page is not secure: {page.url} (passwords are sent unencrypted).",
                             {"site_problem": True, "security": True})
        actions = page.evaluate("() => Array.from(document.querySelectorAll('form:has(input[type=password])'))"
                                ".map(f => f.action || '')")
        insecure = [a for a in actions if a.startswith("http://")]
        if insecure:
            return self._res(case, FAIL, f"The login form sends the password to an insecure address: {insecure[0]}",
                             {"site_problem": True, "security": True})
        return self._res(case, PASS, "The login page and its form use HTTPS.")

    def _chk_forgot_link(self, case, info, page, ctx, ev, status):
        link = (first_visible(page.locator("a, button, [role=link]").filter(has_text=FORGOT_RE))
                # some sites (e.g. OrangeHRM) use plain clickable text instead of a link
                or first_visible(page.get_by_text(FORGOT_RE)))
        if link is None:
            return self._res(case, SKIPPED, "No 'Forgot password' link was found.", {"missing": "forgot link"})
        label = (link.inner_text(timeout=1000) or "").strip()
        if is_destructive(label) or is_destructive_url(link.get_attribute("href") or ""):
            return self._res(case, SKIPPED, f"Did not press '{label}' (safety rule).", {"safety_block": True})
        before_url, before_text = page.url, body_text(page)
        link.click(timeout=8000)
        ev.step(f"Clicked '{label[:60]}'")
        page.wait_for_timeout(800)
        settle(page)
        if ev.server_errors:
            return self._res(case, FAIL, "Server error after clicking: " + ev.server_errors[0], {"site_problem": True})
        m = CRASH_RE.search(body_text(page))
        if m:
            return self._res(case, FAIL, f"The page showed a technical error ('{m.group(0)}').", {"site_problem": True})
        email = first_visible(page.locator("input[type=email], input[name*=email i], input[id*=email i], "
                                           "input[name*=user i], input[placeholder*=email i]"))
        if email is not None and find_password(page) is None:
            return self._res(case, PASS, f"The reset page opened ({page.url}) with a box for your email or username.")
        if page.url == before_url and body_text(page) == before_text:
            return self._res(case, FAIL, "Nothing happened after clicking the 'Forgot password' link.",
                             {"site_problem": True})
        return self._res(case, INCONCLUSIVE, f"Something opened ({page.url}), but no email or username box was "
                                             "found on it.")

    def _submit_button(self, page, near=None):
        """The submit button of the form under test: the form holding `near` if given, otherwise the
        first form that is not a site-wide search box (headers often carry one before the real form)."""
        btn_css = ":is(button[type=submit], input[type=submit], button:not([type]))"
        if near is not None:
            btn = first_visible(near.locator("xpath=ancestor::form[1]").locator(btn_css))
            if btn is not None:
                return btn
        return (first_visible(page.locator(f"form:not([role=search]):not(:has(input[type=search])) {btn_css}"))
                or first_visible(page.locator(f"form {btn_css}")))

    def _prefilled_fields(self, btn) -> list:
        """Names of visible fields in the button's form that already hold a value."""
        try:
            return btn.evaluate("""b => {
              const f = b.form || b.closest('form');
              if (!f) return [];
              return Array.from(f.querySelectorAll('input, textarea')).filter(e =>
                  !['hidden','submit','button','reset','checkbox','radio','file','image'].includes(e.type) &&
                  e.offsetParent !== null && !e.readOnly && (e.value || '').trim() !== '')
                .map(e => e.name || e.id || e.placeholder || e.type);
            }""")
        except Exception:
            return []

    def _button_label(self, btn) -> str:
        return ((btn.inner_text() or "").strip() or (btn.get_attribute("value") or "")).strip()

    def _chk_empty_submit(self, case, info, page, ctx, ev, status):
        btn = self._submit_button(page)
        if btn is None:
            return self._res(case, SKIPPED, "No submit button was found in a form.", {"missing": "submit button"})
        label = self._button_label(btn)
        if is_destructive(label):
            return self._res(case, SKIPPED, f"Did not press '{label}' (it could buy, pay, delete or sign out).",
                             {"safety_block": True})
        if FILTER_BUTTON_RE.search(label):
            return self._res(case, SKIPPED, f"'{label}' belongs to a search/filter form, which the search tests "
                                            "cover - not a form to fill in.")
        filled = self._prefilled_fields(btn)
        if filled:
            # An edit form showing saved data (profile, settings...): pressing its button would SAVE to the
            # account, not test an empty submit. Never write to the account.
            return self._res(case, SKIPPED, f"Did not press '{label}': the form already holds saved data "
                                            f"({', '.join(filled[:3])}), so it would save changes to the account.",
                             {"safety_block": True})
        before = page.url
        btn.click(timeout=8000)
        ev.step(f"Clicked '{label or 'submit'}' with every field empty")
        page.wait_for_timeout(800)
        settle(page)
        err = self._visible_error_text(page)
        if _validation_blocked(page) or err:
            return self._res(case, PASS, "The empty form was not accepted" + (f": {err[:100]}" if err else "."))
        if url_path(page.url) != url_path(before):
            return self._res(case, FAIL, "The page moved on after an empty submit, with no error shown.",
                             {"site_problem": True})
        return self._res(case, INCONCLUSIVE, "Nothing visible happened after submitting the empty form.")

    def _chk_reset_validation(self, case, info, page, ctx, ev, status):
        field = first_visible(page.locator("input[type=email], input[name*=email i], input[id*=email i], "
                                           "input[placeholder*=email i]"))
        if field is None:
            return self._res(case, SKIPPED, "No email field was found.", {"missing": "email field"})
        value = case.data.get("value", "")
        field.fill(value)
        ev.step(f"Typed {value!r} in the email box" if value else "Left the email box empty")
        btn = self._submit_button(page, near=field)
        if btn is None or is_destructive(self._button_label(btn)):
            return self._res(case, SKIPPED, "No safe submit button was found.", {"missing": "submit button"})
        btn.click(timeout=8000)
        ev.step("Clicked the submit button")
        page.wait_for_timeout(800)
        settle(page)
        err = self._visible_error_text(page)
        if _validation_blocked(page) or err:
            return self._res(case, PASS, "The request was refused" + (f": {err[:100]}" if err else "."))
        if SENT_RE.search(body_text(page)):
            return self._res(case, FAIL, "The site said it sent a reset email for an invalid address.",
                             {"site_problem": True})
        return self._res(case, INCONCLUSIVE, "No error and no confirmation was shown.")

    # ----- LLM suggestions ---------------------------------------------------------------
    def _consultant(self, case, info, page, ctx, ev):
        it = case.data["item"]
        ok, status, err = self._open(case, page, ev)
        if not ok:
            return self._res(case, FAIL, f"The page did not open: {err}", {"nav_error": err})
        action, target, value = it.get("action", "observe"), it.get("target", ""), it.get("value", "")
        el = None
        if action != "observe":
            look = (lambda: find_field(page, target)) if action == "fill" else (lambda: find_by_text(page, target))
            el = retry_lookup(look, attempts=2)
            if el is None:
                return self._res(case, SKIPPED, f"No element called '{target}' is on this page, so this "
                                                "suggestion was not run.", {"missing": "suggested element"})
            try:
                href = el.get_attribute("href") or ""
                el_text = f"{el.inner_text(timeout=1000) or ''} {el.get_attribute('value') or ''}"
            except Exception:
                href, el_text = "", ""
            if is_destructive(target) or is_destructive(el_text) or is_destructive_url(href):
                return self._res(case, SKIPPED, f"Did not touch '{target}' (safety rule).", {"safety_block": True})
            if action == "click":
                el.click(timeout=8000)
            elif action == "fill":
                el.fill(value or "test")
            elif action == "select":
                el.select_option(label=value) if value else el.select_option(index=1)
            ev.step(f"{action.title()} '{target}'" + (f" with {value[:40]!r}" if value else ""))
            page.wait_for_timeout(800)
            settle(page)

        if not is_responsive(page):
            return self._res(case, FAIL, "The page stopped responding.", {"site_problem": True})
        if ev.server_errors:
            return self._res(case, FAIL, "Server error: " + ev.server_errors[0], {"site_problem": True})
        m = CRASH_RE.search(body_text(page))
        if m:
            return self._res(case, FAIL, f"The page showed a technical error ('{m.group(0)}').", {"site_problem": True})

        ctype = it.get("check", {}).get("type", "stays_responsive")
        cval = it.get("check", {}).get("value", "")
        if ctype == "text_appears" and cval:
            found = first_visible(page.get_by_text(cval, exact=False)) is not None
            return self._res(case, PASS if found else FAIL,
                             f"'{cval}' {'appeared' if found else 'did not appear'} on the page.",
                             {} if found else {"site_problem": True})
        if ctype == "url_contains" and cval:
            hit = cval.lower() in page.url.lower()
            return self._res(case, PASS if hit else FAIL, f"Address is now {page.url}.",
                             {} if hit else {"site_problem": True})
        if ctype == "element_appears" and cval:
            hit = find_by_text(page, cval) is not None
            return self._res(case, PASS if hit else FAIL,
                             f"'{cval}' {'is' if hit else 'is not'} shown.", {} if hit else {"site_problem": True})
        if ctype == "field_value" and el is not None:
            want = cval or value
            try:
                got = el.input_value()
            except Exception:
                got = None
            return self._res(case, PASS if got == want else FAIL, f"The field holds {got!r} (wanted {want!r}).")
        return self._res(case, SMOKE, "Done, and the page kept working - but there was nothing specific to "
                                      "verify, so this is not counted as a pass.")
