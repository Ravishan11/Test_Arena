"""Module 9 - Healing: finds fields and buttons several ways before giving up.

Only LOOKUPS are retried. A submit is never repeated, because a second submit
could count as another login attempt or create a duplicate record.
"""
import re
import time

USER_RE = re.compile(r"user\s*name|username|user\s*id|e-?mail|login|phone|mobile|account", re.I)
TEXTISH = "input:not([type]), input[type=text], input[type=email], input[type=tel]"
# a username box: any typable input (never password, buttons, checkboxes...), a textarea or contenteditable
USER_BOX_CSS = ("input:not([type=password]):not([type=button]):not([type=submit]):not([type=reset])"
                ":not([type=checkbox]):not([type=radio]):not([type=file]):not([type=image]):not([type=hidden]),"
                " textarea, [contenteditable=''], [contenteditable=true]")


def first_visible(loc, limit: int = 10):
    try:
        for i in range(min(loc.count(), limit)):
            el = loc.nth(i)
            if el.is_visible():
                return el
    except Exception:
        pass
    return None


def retry_lookup(fn, attempts: int = 3, delay_s: float = 0.8):
    for i in range(attempts):
        try:
            v = fn()
            if v is not None:
                return v
        except Exception:
            pass
        if i < attempts - 1:
            time.sleep(delay_s)
    return None


def find_username(page, preferred: str | None = None):
    strategies = [
        ("label", lambda: page.get_by_label(USER_RE)),
        ("placeholder", lambda: page.get_by_placeholder(USER_RE)),
        ("autocomplete", lambda: page.locator("input[autocomplete=username], input[autocomplete=email]")),
        ("name", lambda: page.locator("input[name*=user i], input[name*=email i], input[name*=login i], input[name*=phone i]")),
        ("id", lambda: page.locator("input[id*=user i], input[id*=email i], input[id*=login i]")),
        ("type", lambda: page.locator("input[type=email]")),
        ("near_password", lambda: page.locator(f"form:has(input[type=password]) :is({TEXTISH})")),
        ("any_text", lambda: page.locator(TEXTISH)),
    ]
    if preferred:
        strategies.sort(key=lambda s: 0 if s[0] == preferred else 1)
    typable = page.locator(USER_BOX_CSS)
    for name, make in strategies:
        # Only a box you can type into counts: a label like "Login" also matches
        # <form aria-label="Login"> or a "login" submit button, which cannot be filled.
        # The filter is part of the locator itself, so a page that re-renders between
        # finding and typing can never shift a form or button into the returned slot.
        try:
            el = first_visible(make().and_(typable))
            if el is not None:
                return el, name
        except Exception:
            continue
    return None, None


def find_password(page):
    return first_visible(page.locator("input[type=password]"))


def find_submit(page):
    for make in (
        lambda: page.locator("form:has(input[type=password]) :is(button[type=submit], input[type=submit], button:not([type]))"),
        lambda: page.get_by_role("button", name=re.compile(r"sign\s*in|log\s*in|login|submit|continue", re.I)),
        lambda: page.locator("button[type=submit], input[type=submit]"),
    ):
        try:
            el = first_visible(make())
            if el is not None:
                return el
        except Exception:
            continue
    return None


def find_search_box(page):
    return first_visible(page.locator(
        "input[type=search], input[name=q], input[name*=search i], input[placeholder*=search i], "
        "input[aria-label*=search i], input[id*=search i]"))


FILLABLE_JS = ("e => e.isContentEditable || ['INPUT', 'TEXTAREA'].includes(e.tagName) && "
               "!['button', 'submit', 'reset', 'checkbox', 'radio', 'file', 'image', 'hidden'].includes((e.type || '').toLowerCase())")


def find_field(page, target: str):
    """A box you can TYPE into, called `target` - never a button with the same name
    (an admin page often has a 'Search' button next to a search box)."""
    t = (target or "").strip()
    if not t:
        return None
    loose = re.compile(re.escape(t), re.I)
    typable = page.locator(USER_BOX_CSS + ", input[type=password]")
    for make in (lambda: page.get_by_role("textbox", name=t), lambda: page.get_by_role("searchbox", name=t),
                 lambda: page.get_by_label(t), lambda: page.get_by_placeholder(t),
                 lambda: page.get_by_role("textbox", name=loose), lambda: page.get_by_role("searchbox", name=loose),
                 lambda: page.get_by_label(loose), lambda: page.get_by_placeholder(loose)):
        try:
            el = first_visible(make().and_(typable))
            if el is not None:
                return el
        except Exception:
            continue
    # a label next to the box ("Username" above an unlabeled input): the first box after that text
    try:
        el = first_visible(page.locator(f"xpath=//*[normalize-space(text())={_xpath_str(t)}]"
                                        "/following::*[self::input or self::textarea][1]"))
        if el is not None and el.evaluate(FILLABLE_JS):
            return el
    except Exception:
        pass
    return None


def _xpath_str(s: str) -> str:
    if "'" not in s:
        return f"'{s}'"
    if '"' not in s:
        return f'"{s}"'
    return "concat('" + s.replace("'", "', \"'\", '") + "')"


def find_by_text(page, target: str):
    """Find ONE element whose visible text, label or placeholder matches the target."""
    t = (target or "").strip()
    if not t:
        return None
    for make in (lambda: page.get_by_role("button", name=t), lambda: page.get_by_role("link", name=t),
                 lambda: page.get_by_label(t), lambda: page.get_by_placeholder(t),
                 lambda: page.get_by_role("combobox", name=t), lambda: page.get_by_role("textbox", name=t),
                 lambda: page.get_by_text(t, exact=True)):
        try:
            el = first_visible(make())
            if el is not None:
                return el
        except Exception:
            continue
    return None
