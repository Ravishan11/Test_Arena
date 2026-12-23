"""Module 1 - Browser & Session."""
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

from . import config


def with_browser_fallback(launch, preferred: str = ""):
    """Run launch(channel) with the bundled Chromium; if it was never downloaded (e.g. a company proxy
    blocks `playwright install`), fall back to the installed Chrome, then Edge.
    `preferred` ("chrome" / "msedge") is tried alone."""
    if preferred:
        return launch(preferred)
    try:
        return launch(None)
    except Exception as e:
        if "Executable doesn't exist" not in str(e):
            raise
        first = e
    for channel in ("chrome", "msedge"):
        try:
            b = launch(channel)
            print(f"[browser] bundled Chromium is not installed - using the installed {channel}")
            return b
        except Exception:
            continue
    raise first


class BrowserSession:
    """One Playwright + one Chromium per run. Every test case gets its own fresh context."""

    def __init__(self, headless: bool = True):
        self.headless = headless
        self._pw = None
        self.browser = None
        self.storage_state = None   # logged-in cookies/localStorage, kept in memory only

    def start(self):
        self._pw = sync_playwright().start()
        chromium = self._pw.chromium
        self.browser = with_browser_fallback(
            lambda ch: chromium.launch(headless=self.headless, **({"channel": ch} if ch else {})),
            config.BROWSER_CHANNEL)
        return self

    @property
    def playwright(self):
        return self._pw

    def new_context(self, use_auth: bool = True):
        kw = {"viewport": {"width": 1366, "height": 850}, "ignore_https_errors": True}
        if use_auth and self.storage_state:
            kw["storage_state"] = self.storage_state
        return self.browser.new_context(**kw)

    def stop(self):
        for close in (lambda: self.browser and self.browser.close(),
                      lambda: self._pw and self._pw.stop()):
            try:
                close()
            except Exception:
                pass


def settle(page, timeout_ms: int = 8000):
    for state in ("domcontentloaded", "networkidle"):
        try:
            page.wait_for_load_state(state, timeout=timeout_ms)
        except PWTimeout:
            pass
        except Exception:
            return
    page.wait_for_timeout(300)


def safe_goto(page, url: str, timeout_ms: int = 30000):
    """Returns (ok, http_status, error_text).

    A slow site (shared demo servers often are) gets one more, longer try before the page
    counts as unreachable. Other errors (bad address, connection refused) fail at once."""
    err = ""
    for wait in (timeout_ms, timeout_ms * 2):
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=wait)
            settle(page)
            return True, (resp.status if resp else 0), ""
        except PWTimeout as e:
            err = str(e).splitlines()[0][:200]
        except Exception as e:
            return False, 0, str(e).splitlines()[0][:200]
    return False, 0, err + " (tried twice - the site was too slow to answer)"


def soft_refresh(page) -> bool:
    """Re-open the current URL with GET. Unlike reload(), it never re-posts a form."""
    return safe_goto(page, page.url)[0]


def human_type(locator, text: str, delay_ms: int = 35):
    locator.click(timeout=5000)
    locator.fill("")
    if len(text) > 120:
        locator.fill(text)            # very long input: typing key by key would take minutes
    else:
        locator.press_sequentially(text, delay=delay_ms)


def is_responsive(page) -> bool:
    try:
        return page.evaluate("1 + 1") == 2
    except Exception:
        return False


def body_text(page, limit: int = 5000) -> str:
    try:
        return page.evaluate(f"() => document.body ? document.body.innerText.slice(0, {limit}) : ''")
    except Exception:
        return ""


def shot(page, path) -> str | None:
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(path))
        return str(path)
    except Exception:
        return None


def normalize_url(url: str) -> str:
    p = urlparse(url)
    return urlunparse((p.scheme, p.netloc.lower(), p.path or "/", "", p.query, ""))


def host_of(url: str) -> str:
    return urlparse(url).netloc.lower()


def same_host(a: str, b: str) -> bool:
    strip = lambda h: h[4:] if h.startswith("www.") else h
    return strip(host_of(a)) == strip(host_of(b))


def url_path(url: str) -> str:
    return urlparse(url).path.rstrip("/") or "/"
