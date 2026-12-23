"""Ask questions through the ChatGPT website in a real browser window.

Per question, the bot does what a person would:
  1. open a fresh chat (a temporary chat by default, so your history stays clean)
  2. paste the prompt and send it
  3. wait until ChatGPT stops writing and the text stops changing
  4. copy the answer (the code block if there is one)
  5. refresh to a brand-new chat, ready for the next question

You sign in once with scripts/chatgpt_login.py; the login is kept in a browser
profile under data/profiles/chatgpt/. If a verification page shows up, the bot
stops and reports it. It never tries to get around it.
"""
import json
import time
from pathlib import Path

from .. import config
from . import LLMTransport, LLMUnavailable

DEFAULT_SELECTORS = {
    # newest layout first (Dec 2026: <textarea name="prompt">, <li data-message-role="assistant">), older after
    "prompt": ["textarea[name='prompt']", "textarea[aria-label*='ChatGPT' i]",
               "#prompt-textarea", "div.ProseMirror[contenteditable='true']",
               "div[contenteditable='true'][id*='prompt']", "textarea[name='prompt-textarea']", "main textarea",
               "form textarea"],
    "send": ["button[data-composer-submit]", "[data-testid='send-button']", "button[aria-label*='Send' i]"],
    "stop": ["li[data-message-role='assistant']:not([data-message-complete])",
             "[data-testid='stop-button']", "button[aria-label*='Stop' i]"],
    "assistant": ["li[data-message-role='assistant'] [data-assistant-markdown-root]",
                  "li[data-message-role='assistant']", "[data-message-author-role='assistant']"],
    "logged_out": ["[data-testid='login-button']", "button:has-text('Log in')", "a:has-text('Log in')"],
    # pop-ups shown to visitors who are not signed in; never a sign-in button
    "dismiss": ["a:has-text('Stay logged out')", "button:has-text('Stay logged out')",
                "[role=dialog] button[aria-label='Close' i]", "[role=dialog] button:has-text('Maybe later')",
                "[role=dialog] button:has-text('Dismiss')"],
}


def load_selectors() -> dict:
    sels = {k: list(v) for k, v in DEFAULT_SELECTORS.items()}
    if config.CHATGPT_SELECTORS_FILE:
        try:
            extra = json.loads(Path(config.CHATGPT_SELECTORS_FILE).read_text(encoding="utf-8"))
            for k, v in extra.items():
                sels[k] = list(v) + sels.get(k, [])      # your selectors are tried first
        except Exception as e:
            print(f"[chatgpt] could not read {config.CHATGPT_SELECTORS_FILE}: {e}")
    return sels


def open_profile(playwright, headless: bool = False):
    config.CHATGPT_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    from ..browser_utils import with_browser_fallback
    kw = {"headless": headless, "viewport": {"width": 1200, "height": 850}}
    return with_browser_fallback(
        lambda ch: playwright.chromium.launch_persistent_context(
            str(config.CHATGPT_PROFILE_DIR), **kw, **({"channel": ch} if ch else {})),
        config.CHATGPT_CHANNEL)


class ChatGPTWebTransport(LLMTransport):
    name = "chatgpt_web"

    def __init__(self, playwright=None):
        self.pw = playwright
        self._own_pw = None
        self.ctx = None
        self.page = None
        self.sel = load_selectors()
        self._fresh = False
        self.signed_in = None          # unknown until the first page load

    # ----- browser lifecycle ---------------------------------------------------
    def _ensure(self):
        if self.page is not None:
            return
        if self.pw is None:
            from playwright.sync_api import sync_playwright
            self._own_pw = sync_playwright().start()
            self.pw = self._own_pw
        try:
            self.ctx = open_profile(self.pw, headless=False)
        except Exception as e:
            raise LLMUnavailable("Could not open the ChatGPT browser profile "
                                 f"(close any other window using it): {str(e).splitlines()[0]}")
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def _chat_url(self) -> str:
        url = config.CHATGPT_URL
        # Temporary chats need an account; without sign-in ChatGPT keeps no history anyway.
        if config.CHATGPT_TEMPORARY and self.signed_in is True:
            url += ("&" if "?" in url else "?") + "temporary-chat=true"
        return url

    def refresh(self):
        """Open a new, empty chat - a new session for the next question. Works signed in or not."""
        self.page.goto(self._chat_url(), wait_until="domcontentloaded", timeout=60000)
        if self.signed_in is None:
            # first visit: find out whether this profile is signed in (a "Log in" button means it is not)
            self.page.wait_for_timeout(2500)
            self.signed_in = self._first_visible("logged_out", 3) is None
            if self.signed_in and config.CHATGPT_TEMPORARY:
                self.page.goto(self._chat_url(), wait_until="domcontentloaded", timeout=60000)
        self._dismiss_popups()
        self._fresh = True

    def _dismiss_popups(self):
        """Close the 'Log in / Stay logged out' and welcome pop-ups ChatGPT shows, without signing in."""
        for _ in range(3):
            btn = self._first_visible("dismiss", 1.5)
            if btn is None:
                return
            try:
                btn.click(timeout=3000)
                self.page.wait_for_timeout(600)
            except Exception:
                return

    # ----- element helpers -----------------------------------------------------
    def _first_visible(self, key: str, timeout_s: float = 0.0):
        deadline = time.time() + timeout_s
        while True:
            for css in self.sel.get(key, []):
                try:
                    loc = self.page.locator(css)
                    for i in range(min(loc.count(), 5)):
                        if loc.nth(i).is_visible():
                            return loc.nth(i)
                except Exception:
                    continue
            if time.time() >= deadline:
                return None
            time.sleep(0.4)

    def _prompt_box(self):
        box = self._first_visible("prompt", timeout_s=25)
        if box is not None:
            return box
        self._dismiss_popups()                      # a late pop-up may be covering the box
        box = self._first_visible("prompt", timeout_s=5)
        if box is not None:
            return box
        self._debug("no_prompt_box")
        raise LLMUnavailable("ChatGPT's message box was not found. A verification page may be showing, "
                             "or the layout changed (screenshot in data/brain/llm_debug/).")

    def _assistant_messages(self):
        for css in self.sel["assistant"]:
            try:
                loc = self.page.locator(css)
                if loc.count():
                    return loc
            except Exception:
                pass
        return None

    def _assistant_count(self) -> int:
        loc = self._assistant_messages()
        return loc.count() if loc is not None else 0

    def _last_answer_text(self) -> str:
        loc = self._assistant_messages()
        if loc is None:
            return ""
        last = loc.last
        try:
            for css in ("pre code", "pre", "code"):
                code = last.locator(css)
                if code.count():
                    return code.first.inner_text()
            return last.inner_text()
        except Exception:
            return ""

    def _box_has_text(self, box) -> bool:
        try:
            return bool((box.inner_text() or "").strip() or (box.input_value() or "").strip())
        except Exception:
            try:
                return bool((box.inner_text() or "").strip())
            except Exception:
                return False

    def _wait_for_answer(self, before: int) -> str:
        deadline = time.time() + config.CHATGPT_ANSWER_TIMEOUT_S
        while time.time() < deadline and self._assistant_count() <= before:
            time.sleep(0.5)
        if self._assistant_count() <= before:
            self._debug("no_answer")
            raise LLMUnavailable("ChatGPT did not start answering in time.")
        last, stable_since = "", time.time()
        while time.time() < deadline:
            text = self._last_answer_text()
            writing = self._first_visible("stop") is not None
            if text != last:
                last, stable_since = text, time.time()
            elif text.strip() and not writing and time.time() - stable_since >= 2.5:
                return text
            time.sleep(0.7)
        if last.strip():
            return last
        raise LLMUnavailable("ChatGPT's answer timed out.")

    # ----- public API ----------------------------------------------------------
    def ask(self, system: str, user: str) -> str:
        self._ensure()
        if not self._fresh:
            self.refresh()
        self._fresh = False
        box = self._prompt_box()
        # The website renders a bare JSON array as a math formula ([ ... ] looks like LaTeX), which garbles
        # the copied text. A code block is shown - and copied - as plain text.
        prompt = (f"{system}\n\n---\n\n{user}\n\nFormat: put the JSON array inside ONE ```json code block, "
                  "with nothing before or after it.")
        before = self._assistant_count()
        box.click()
        try:
            box.fill(prompt)
        except Exception:
            pass
        if not self._box_has_text(box):
            self.page.keyboard.insert_text(prompt)
        time.sleep(0.5)
        send = self._first_visible("send", timeout_s=5)
        try:
            send.click(timeout=5000) if send is not None else self.page.keyboard.press("Enter")
        except Exception:
            self.page.keyboard.press("Enter")
        try:
            return self._wait_for_answer(before)
        finally:
            try:
                self.refresh()   # the "refresh the page" step: next question starts in a brand-new chat
            except Exception:
                self._fresh = False

    def _debug(self, tag: str):
        try:
            d = config.BRAIN_DIR / "llm_debug"
            d.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(d / f"{int(time.time())}_{tag}.png"))
        except Exception:
            pass

    def close(self):
        for close in (lambda: self.ctx and self.ctx.close(), lambda: self._own_pw and self._own_pw.stop()):
            try:
                close()
            except Exception:
                pass
        self.ctx = self.page = None
