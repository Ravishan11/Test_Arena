"""Central settings. Everything comes from environment variables, so no secrets live in code."""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("TESTARENA_DATA", str(ROOT / "data")))
BRAIN_DIR = DATA_DIR / "brain"
RUNS_DIR = DATA_DIR / "runs"
PROFILES_DIR = DATA_DIR / "profiles"


def env_str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def env_bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


# --- Test browser ------------------------------------------------------------
# Empty = bundled Chromium, falling back to installed Chrome/Edge if it was never downloaded.
BROWSER_CHANNEL = env_str("TESTARENA_BROWSER_CHANNEL", "")   # "chrome" or "msedge" to force one

# --- ChatGPT website transport -------------------------------------------
CHATGPT_URL = env_str("CHATGPT_URL", "https://chatgpt.com/")
CHATGPT_TEMPORARY = env_bool("CHATGPT_TEMPORARY", True)      # temporary chats keep your history clean
CHATGPT_PROFILE_DIR = Path(env_str("CHATGPT_PROFILE_DIR", str(PROFILES_DIR / "chatgpt")))
CHATGPT_CHANNEL = env_str("CHATGPT_CHANNEL", "")             # "chrome" or "msedge" to use your installed browser
CHATGPT_ANSWER_TIMEOUT_S = env_int("CHATGPT_ANSWER_TIMEOUT", 180)
CHATGPT_SELECTORS_FILE = env_str("CHATGPT_SELECTORS_FILE", "")

# --- Consultant / brain ----------------------------------------------------
CONSULTANT_CACHE_DAYS = env_int("CONSULTANT_CACHE_DAYS", 30)
CONSULTANT_CACHE_SCOPE = env_str("CONSULTANT_CACHE_SCOPE", "host")   # host | global
CONSULTANT_MIN_CONFIDENCE = env_float("CONSULTANT_MIN_CONFIDENCE", 0.3)

# Optional CSS selector that only exists when logged in (e.g. "#user-menu")
AUTH_MARKER_SELECTOR = env_str("TESTARENA_AUTH_MARKER", "")


# What-to-test groups shown as checkboxes in the UI. Every pack template carries one of these keys.
SUITES = {
    "basic": ("Basic checks", "page opens without a server error, page has a title, no JavaScript errors"),
    "functional": ("Main functional testing", "login with correct and wrong details, empty fields, search box, "
                                              "dropdowns, forms, forgot password link and reset page"),
    "security": ("Security checks", "password hidden while typing, script/SQL injection text in login and "
                                    "search, login page uses HTTPS, wrong details never let you in"),
    "links": ("Links and images", "every link on the page opens, no broken images"),
    "edge": ("Edge cases", "spaces only, very long text, Enter key submits the form"),
}


@dataclass
class RunOptions:
    start_url: str
    username: str = ""
    password: str = field(default="", repr=False)   # never printed, never written to disk
    depth: str = "main"                              # main | extended
    max_pages: int = 5
    llm: str = "none"                                # none | chatgpt_web | openai_api | cli
    headless: bool = True
    safe_account_mode: bool = True                   # only ONE wrong-password try with the real username
    login_attempt_delay_s: float = 3.0
    run_id: str = ""
    suites: frozenset | None = None                  # keys of SUITES; None = old behaviour, chosen by depth
