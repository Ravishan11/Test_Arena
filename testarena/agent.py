"""Module 12 - Agent Orchestrator: page queue, module order, session keeping."""
import base64
import re
import time
import traceback
from collections import deque
from urllib.parse import urljoin, urlparse

from . import planner
from .browser_utils import (BrowserSession, host_of, normalize_url, safe_goto, same_host, shot,
                            soft_refresh)
from .classifier import classify
from .config import RUNS_DIR, SUITES, RunOptions
from .consultant import Consultant
from .executor import Executor
from .explain import explain
from .knowledge import Brain
from .models import FAIL, SKIPPED
from .page_inspector import _SEARCH_RE as SEARCH_BOX_RE
from .page_inspector import TEXT_KINDS, inspect
from .reporting import write_reports
from .safety import is_destructive, is_destructive_url
from .version import VERSION

COMMON_PATHS = ["/login", "/signin", "/sign-in", "/account/login", "/register", "/signup"]
POST_LOGIN_PATHS = ["/dashboard", "/account", "/profile", "/my-account"]
FEATURE_LINK_RE = re.compile(r"sign-?\s*in|log-?\s*in|forgot|reset|register|sign-?\s*up|create\s+account|"
                             r"search|contact|enquir|inquir|book|my\s*account|profile", re.I)
SKIP_EXT = re.compile(r"\.(pdf|zip|jpe?g|png|gif|svg|webp|mp4|mp3|docx?|xlsx?|pptx?)$", re.I)


def search_box_key(info):
    """Identify the search box the search tests would use (the first one on the page)."""
    for e in info.of_kind(*TEXT_KINDS):
        blob = " ".join([e.get("name", ""), e.get("placeholder", ""), e.get("label", ""), e.get("id", "")])
        if e["kind"] == "search" or SEARCH_BOX_RE.search(e.get("name", "")) or re.search(r"search", blob, re.I):
            return (host_of(info.url), e["kind"], e.get("name", ""), e.get("id", ""),
                    e.get("placeholder", ""), e.get("label", ""))
    return None


class AutonomousAgent:
    def __init__(self, opts: RunOptions):
        self.opts = opts
        self.run_id = opts.run_id or time.strftime("%Y%m%d_%H%M%S")
        self.run_dir = RUNS_DIR / self.run_id
        self._stop = False
        self.frame, self.frame_seq = None, 0    # newest picture of the browser, for the live view
        self.progress = {"run_id": self.run_id, "version": VERSION, "state": "starting", "current_url": "",
                         "pages_done": 0, "counts": {}, "log": [], "summary": "", "report": None}

    def stop(self):
        if not self._stop and self.progress.get("state") in ("starting", "running"):
            self.progress["state"] = "stopping"
            self.log("Stop pressed - ending the current test and writing the report")
        self._stop = True

    def _stream(self, ctx, page):
        """Live view: stream the browser as video frames (Chromium screencast) instead of
        one picture per finished test. Frames end by themselves when the page closes."""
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
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 60, "maxWidth": 1366, "maxHeight": 850})
        except Exception:
            pass                                # not Chromium: the live view falls back to live.png

    def log(self, msg: str):
        line = time.strftime("%H:%M:%S ") + msg
        print(f"[{self.run_id}] {msg}")
        self.progress["log"] = (self.progress["log"] + [line])[-200:]

    def _probe(self, ctx, url: str):
        """Where a guessed URL really lands, or None if it is missing. Many apps redirect any unknown
        path to the login page, so the landing URL (not the guess) is what gets queued."""
        try:
            r = ctx.request.get(url, timeout=8000, max_redirects=3, fail_on_status_code=False)
            return normalize_url(r.url) if r.status < 400 else None
        except Exception:
            return None

    def _count(self, status: str, delta: int = 1):
        counts = dict(self.progress["counts"])         # replace, don't mutate: the web thread reads it
        counts[status] = counts.get(status, 0) + delta
        if counts[status] <= 0:
            counts.pop(status)
        self.progress["counts"] = counts

    def _recheck(self, consultant, executor, brain, info, ptype, sig, n, failed, authenticated) -> list:
        """Ask the AI about remembered tests that failed. Returns the results of corrected tests it ran."""
        verdicts = consultant.recheck(info, ptype, authenticated, sig, [(r.case.data["item"], r.actual) for r in failed])
        by_item = {id(v["item"]): v for v in verdicts}
        extra = []
        for r in failed:
            v = by_item.get(id(r.case.data["item"]))
            if not v:
                continue
            if v["verdict"] == "site_bug":
                when = "earlier (remembered)" if v["from_memory"] else "now"
                r.actual += f" | Rechecked by the AI {when}: this looks like a REAL site problem - {v['reason']}"
                r.signals.update(ai_recheck="site_bug", site_problem=True)
                r.explanation, r.blame = explain(r)
                self.log(f"Recheck {r.case.id}: " + ("same failure the AI already confirmed earlier (from the brain, "
                                                    "not asked again):" if v["from_memory"] else "the AI says this is")
                         + f" a real site problem - {v['reason'][:120]}")
                continue
            old, fixed = r.case.data["item"], v["fixed"]
            brain.replace_item(sig, old, fixed, v["reason"])
            r.status = SKIPPED
            r.actual = (f"The remembered test did not fit this page - {v['reason']} "
                        + ("The AI corrected it, the brain now keeps the corrected test, and it ran right after this one."
                           if fixed else "It was removed from the brain."))
            r.signals["ai_recheck"] = "test_wrong"
            r.explanation, r.blame = explain(r)
            self._count(FAIL, -1)
            self._count(SKIPPED)
            self.log(f"Recheck {r.case.id}: the remembered test was wrong for this page - "
                     + ("corrected, running the fix" if fixed else "removed from the brain"))
            if fixed:
                case = planner.consultant_cases([{**fixed, "id": f"{old.get('id', 'LL')}R", "_from": "recheck"}],
                                                info, ptype, n, sig)[0]
                case.name = "(corrected by the AI) " + case.name
                nr = executor.run(case, info)
                nr.explanation, nr.blame = explain(nr)
                extra.append(nr)
                self._count(nr.status)
                self.log(f"{nr.status:<12} {case.id}  {case.name}")
        return extra

    def run(self) -> dict:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        started = time.strftime("%Y-%m-%d %H:%M:%S")
        session = BrowserSession(self.opts.headless)
        results, pages = [], []
        consultant = None
        brain = None
        final_state = "error"
        try:
            session.start()
            brain = Brain()
            executor = Executor(session, brain, self.opts, self.run_dir, self.log,
                                should_stop=lambda: self._stop, on_page=self._stream)
            consultant = Consultant(brain, self.opts.llm, lambda: session.playwright, self.log)
            start = normalize_url(self.opts.start_url)
            queue, queued, visited = deque([start]), {start}, set()
            tested_fps, login_pages, tested_search = set(), set(), set()

            def new_nav():
                c = session.new_context()
                p = c.new_page()
                p.on("dialog", lambda d: d.dismiss())
                self._stream(c, p)
                return c, p

            nav_ctx, nav = new_nav()
            nav_auth = None
            self.progress["state"] = "running"
            what = (", ".join(SUITES[s][0] for s in SUITES if s in self.opts.suites)
                    if self.opts.suites is not None else f"depth: {self.opts.depth}")
            self.log(f"Run started on {start} (tests: {what}; up to {self.opts.max_pages} pages; AI: {self.opts.llm})")
            known = brain.summary(host_of(start))
            self.log(f"Brain memory: {known['site_plans']} learned AI test plan(s) and {known['site_pages']} page "
                     f"layout(s) for this site; {known['tests']} AI test(s) across {known['plans']} plan(s) in total")

            def harvest(info):
                priority = []
                for href, label in info.link_items():
                    nu = normalize_url(href)
                    if (nu in queued or not same_host(nu, start) or is_destructive_url(nu)
                            or is_destructive(label) or SKIP_EXT.search(urlparse(nu).path)):
                        continue
                    queued.add(nu)
                    # pages with features to test (login, forgot password, register, search, contact) go first,
                    # so a page limit never cuts them off in favour of plain content pages
                    if FEATURE_LINK_RE.search(f"{label} {urlparse(nu).path}"):
                        priority.append(nu)
                    else:
                        queue.append(nu)
                queue.extendleft(reversed(priority))

            while queue and len(pages) < self.opts.max_pages and not self._stop:
                url = queue.popleft()
                if url in visited:
                    continue
                visited.add(url)
                if session.storage_state is not None and nav_auth is not session.storage_state:
                    nav_ctx.close()                         # continue the crawl behind the login
                    nav_ctx, nav = new_nav()
                    nav_auth = session.storage_state
                self.progress["current_url"] = url
                self.log(f"Opening {url}")
                ok, status, err = safe_goto(nav, url)
                shot(nav, self.run_dir / "live.png")
                if self._stop:
                    break
                if not ok:
                    self.log(f"Could not open {url}: {err}")
                    pages.append({"url": url, "type": "unreachable", "error": err, "cases": 0})
                    continue
                info = inspect(nav)
                ptype = classify(info)

                # session keeper, part 1: bounced to a login page while logged in -> sign in again
                if session.storage_state is not None and ptype == "login" and url not in login_pages:
                    self.log("The session seems to have expired - signing in again")
                    if executor.relogin():
                        nav_ctx.close()
                        nav_ctx, nav = new_nav()
                        nav_auth = session.storage_state
                        safe_goto(nav, url)
                        info = inspect(nav)
                        ptype = classify(info)
                if ptype == "login" and session.storage_state is None:
                    login_pages.add(url)

                if ptype == "challenge":
                    self.log(f"BLOCKED: the site showed a bot-protection / security check page instead of "
                             f"{url} (HTTP {status or '?'}, title '{info.title[:60]}'). Nothing on it was tested - "
                             "the bot does not try to get past these. Ask the site team to allow this computer.")
                    pages.append({"url": url, "type": "challenge", "cases": 0, "error": info.title[:80]})
                    continue
                if info.fingerprint in tested_fps:
                    self.log("Same layout as a page already tested - collecting links only")
                    harvest(info)
                    continue
                tested_fps.add(info.fingerprint)

                n = len(pages) + 1
                cases = planner.build(info, ptype, self.opts, n)
                # A site-wide search box (header / sidebar) is the same box on every page: test it once.
                sbox = search_box_key(info)
                if sbox and any(c.kind == "search" for c in cases):
                    if sbox in tested_search:
                        cases = [c for c in cases if c.kind != "search"]
                        self.log("Search box already tested on an earlier page - not repeating its tests")
                    else:
                        tested_search.add(sbox)
                if self._stop:
                    break
                items, source, sig = consultant.plan(info, ptype, authenticated=session.storage_state is not None)
                if items:
                    self.log(f"{len(items)} AI test(s) from {'brain memory' if source == 'brain' else 'the LLM'}")
                    cases += planner.consultant_cases(items, info, ptype, n, sig)
                self.log(f"Page type: {ptype} - {len(cases)} test(s) planned")

                page_results = []
                for c in cases:
                    if self._stop:
                        break
                    r = executor.run(c, info)
                    r.explanation, r.blame = explain(r)
                    page_results.append(r)
                    results.append(r)
                    self._count(r.status)
                    self.log(f"{r.status:<12} {c.id}  {c.name}")
                    post = r.signals.get("post_login_url")
                    if post:
                        # probe with the new login: the crawl context is still logged out here
                        auth_ctx = session.new_context()
                        try:
                            landed = (self._probe(auth_ctx, normalize_url(urljoin(post, p)))
                                      for p in POST_LOGIN_PATHS)
                            extra = list(dict.fromkeys(u for u in landed if u and u not in queued
                                                       and same_host(u, start) and not is_destructive_url(u)))
                        finally:
                            auth_ctx.close()
                        for u in reversed(list(dict.fromkeys([normalize_url(post)] + extra))):
                            if u not in queued:
                                queue.appendleft(u)
                                queued.add(u)

                # A test the BRAIN remembered failed: maybe a real bug, maybe the memory doesn't fit this page.
                # The AI rechecks it; a wrong test is corrected (and re-run) or forgotten.
                # (also a test the AI suggested just now: its first idea can be wrong for this page too)
                failed_mem = [r for r in page_results if r.case.source == "consultant" and r.status == FAIL
                              and r.case.data["item"].get("_from") in ("brain", "llm")]
                if failed_mem and not self._stop:
                    extra = self._recheck(consultant, executor, brain, info, ptype, sig, n, failed_mem,
                                          session.storage_state is not None)
                    page_results += extra
                    results += extra

                # a test cut short by Stop says nothing about the site: keep it out of the brain
                learned = [r for r in page_results if not r.signals.get("stopped")]
                cons = [r for r in learned if r.case.source == "consultant"]
                if cons:
                    consultant.record_outcome(sig, cons)
                brain.record_page(info.fingerprint, url, ptype, learned)
                brain.record_domain(host_of(url), ptype,
                                    [r.signals.get("error_text") for r in learned if r.signals.get("error_text")])
                brain.save()
                pages.append({"url": url, "type": ptype, "fingerprint": info.fingerprint,
                              "cases": len(page_results), "consultant": source})
                self.progress["pages_done"] = len(pages)

                if self._stop:
                    break
                harvest(info)
                if len(pages) == 1 and len(info.elements) < 8:
                    for p in COMMON_PATHS:
                        u = self._probe(nav_ctx, normalize_url(urljoin(start, p)))
                        if u and u not in queued and same_host(u, start) and not is_destructive_url(u):
                            queue.append(u)
                            queued.add(u)

                # session keeper, part 2: refresh with GET after each batch and keep the newest cookies
                # Only when the crawl browser IS the signed-in one: on the page where the login happened it is
                # still logged out, and copying its cookies would throw the fresh login away.
                crawl_signed_in = session.storage_state is not None and nav_auth is session.storage_state
                if items or crawl_signed_in:
                    soft_refresh(nav)
                    if crawl_signed_in:
                        session.storage_state = nav_ctx.storage_state()
                        nav_auth = session.storage_state

            final_state = "stopped" if self._stop else "done"
        except Exception as e:
            final_state = "error"
            self.log(f"Run failed: {e}")
            traceback.print_exc()
        finally:
            if consultant:
                consultant.close()
            session.stop()
            meta = {"run_id": self.run_id, "version": VERSION, "start_url": self.opts.start_url,
                    "username_given": bool(self.opts.username), "depth": self.opts.depth, "llm": self.opts.llm,
                    "suites": [SUITES[s][0] for s in SUITES if self.opts.suites is None or s in self.opts.suites],
                    "started": started, "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "consultant": consultant.stats if consultant else {}}
            try:
                self.progress["summary"] = write_reports(self.run_dir, meta, results, pages)
                self.progress["report"] = "report.html"
                self.log(self.progress["summary"])
            except Exception as e:
                self.log(f"Could not write the report: {e}")
            # Only now: the UI stops polling at 'done' and must already see the report link.
            self.progress["state"] = final_state
        return self.progress
