"""Module 2 - Page Inspector: reads the page the way a person would see it."""
import hashlib
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

TEXT_KINDS = {"text", "email", "search", "tel", "number", "url", "textarea"}
AUTH_MARKER_RE = re.compile(r"\b(log\s*-?\s*out|sign\s*-?\s*out|log\s*off|my\s+account|my\s+profile)\b", re.I)
_SEARCH_RE = re.compile(r"search|^q$|query", re.I)

# Shared by the inspector and the dropdown check, so both agree on what a custom dropdown is.
JS_CUSTOM_DROPDOWN = r"""
const CUSTOM_DROPDOWN_CSS = '[role="combobox"], [aria-haspopup="listbox"], [tabindex]';
const isCustomDropdown = (el) => {
  const tag = el.tagName;
  if (['INPUT', 'SELECT', 'TEXTAREA', 'A', 'OPTION'].includes(tag)) return false;
  const role = el.getAttribute('role') || '', pop = el.getAttribute('aria-haspopup') || '';
  if (pop === 'listbox' || (role === 'combobox' && tag !== 'BUTTON')) return true;
  if (tag === 'BUTTON') return false;
  const t = (el.innerText || '').trim();
  const cls = typeof el.className === 'string' ? el.className : '';
  return (t.length < 40 && /^[\W_]*(select|choose|please select|pick)\b/i.test(t)) ||
         /(^|[\s_-])(select|dropdown)([\s_-]|$)/i.test(cls);
};
"""

JS_INVENTORY = r"""
() => {
""" + JS_CUSTOM_DROPDOWN + r"""
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return false;
    const s = window.getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0';
  };
  const labelFor = (el) => {
    try {
      if (el.id) {
        const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        if (l && l.innerText) return l.innerText.trim();
      }
    } catch (e) {}
    const wrap = el.closest('label');
    if (wrap && wrap.innerText) return wrap.innerText.trim();
    return (el.getAttribute('aria-label') || '').trim();
  };
  const out = [];
  for (const el of document.querySelectorAll('input, textarea, select, button, a[href], [role="button"]')) {
    if (out.length >= 300) break;
    if (!visible(el)) continue;
    const tag = el.tagName.toLowerCase();
    let kind = tag, type = '';
    if (tag === 'input') {
      type = (el.getAttribute('type') || 'text').toLowerCase();
      if (type === 'hidden') continue;
      kind = ['submit', 'button', 'reset', 'image'].includes(type) ? 'button' : type;
    } else if (tag === 'a') kind = 'link';
    else if (tag !== 'button' && el.getAttribute('role') === 'button') kind = 'button';
    let text = '';
    if (tag === 'input') text = (kind === 'button') ? (el.value || '') : '';   // never read typed values
    else if (tag !== 'select' && tag !== 'textarea') text = el.innerText || '';
    out.push({
      kind, tag, type,
      name: el.getAttribute('name') || '', id: el.id || '',
      placeholder: el.getAttribute('placeholder') || '',
      label: labelFor(el).slice(0, 80),
      text: text.trim().replace(/\s+/g, ' ').slice(0, 80),
      href: tag === 'a' ? el.href : '',
      options: tag === 'select' ? Array.from(el.options).slice(0, 30).map(o => o.text.trim()) : []
    });
  }
  // Custom (JavaScript) dropdowns: no <select>, often no ARIA role on the box itself - recognised by
  // role, aria-haspopup, a "-- Select --" style text or a select/dropdown class on a focusable element.
  for (const el of document.querySelectorAll(CUSTOM_DROPDOWN_CSS)) {
    if (out.length >= 300) break;
    if (!isCustomDropdown(el) || !visible(el)) continue;
    out.push({kind: 'combobox', tag: el.tagName.toLowerCase(), type: '', name: el.getAttribute('name') || '',
              id: el.id || '', placeholder: '', label: labelFor(el).slice(0, 80),
              text: (el.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 80), href: '', options: []});
  }
  return {
    url: location.href, title: document.title || '', elements: out,
    forms: document.forms.length,
    tables: document.querySelectorAll('table').length,
    modals: document.querySelectorAll('[role="dialog"], dialog[open], .modal.show').length,
    bodyText: document.body ? document.body.innerText.slice(0, 3000) : ''
  };
}
"""


def label_of(e: dict) -> str:
    return e.get("label") or e.get("text") or e.get("placeholder") or e.get("name") or e.get("id") or ""


@dataclass
class PageInfo:
    url: str
    title: str = ""
    elements: list = field(default_factory=list)
    forms: int = 0
    tables: int = 0
    modals: int = 0
    body_text: str = ""
    flags: dict = field(default_factory=dict)
    fingerprint: str = ""

    @classmethod
    def from_raw(cls, raw: dict) -> "PageInfo":
        info = cls(url=raw.get("url", ""), title=(raw.get("title") or "").strip(),
                   elements=raw.get("elements") or [], forms=raw.get("forms", 0),
                   tables=raw.get("tables", 0), modals=raw.get("modals", 0),
                   body_text=raw.get("bodyText", ""))
        info.flags = compute_flags(info)
        info.fingerprint = fingerprint(info)
        return info

    def of_kind(self, *kinds) -> list:
        return [e for e in self.elements if e.get("kind") in kinds]

    def link_items(self) -> list:
        seen, out = set(), []
        for e in self.of_kind("link"):
            h = e.get("href", "")
            if h.startswith("http") and h not in seen:
                seen.add(h)
                out.append((h, label_of(e)))
        return out

    def links(self) -> list:
        return [h for h, _ in self.link_items()]


def compute_flags(info: PageInfo) -> dict:
    pw = info.of_kind("password")
    texty = info.of_kind(*TEXT_KINDS)
    path = urlparse(info.url).path.lower()

    def blob(e):
        return " ".join([e.get("name", ""), e.get("placeholder", ""), e.get("label", ""), e.get("id", "")])

    return {
        "has_login": bool(pw),
        "has_register": len(pw) >= 2 or (len(pw) >= 1 and bool(re.search(r"regist|sign-?up|create", path))),
        "has_search": any(e["kind"] == "search" or _SEARCH_RE.search(e.get("name", "")) or
                          re.search(r"search", blob(e), re.I) for e in texty),
        "has_dropdowns": bool(info.of_kind("select", "combobox")),
        "has_tables": info.tables > 0,
        "has_modals": info.modals > 0,
        "has_forms": info.forms > 0,
        # a form to fill in (contact, profile, booking enquiry...) - not just a search box
        "has_data_form": info.forms > 0 and not pw and sum(
            1 for e in texty if not (e["kind"] == "search" or re.search(r"search", blob(e), re.I))) >= 2,
        "has_file_upload": bool(info.of_kind("file")),
        "has_email_field": bool(info.of_kind("email")) or any("email" in blob(e).lower() for e in texty),
        "has_forgot_link": any(re.search(r"forgot|reset", label_of(e), re.I) for e in info.of_kind("link"))
                           # login pages that use plain clickable text ("Forgot your password?") instead of a link
                           or (bool(pw) and bool(re.search(r"forgot\s+(your\s+)?password", info.body_text, re.I))),
        "has_auth_marker": any(AUTH_MARKER_RE.search(label_of(e)) for e in info.of_kind("link", "button")),
    }


def fingerprint(info: PageInfo) -> str:
    p = urlparse(info.url)
    path = re.sub(r"\d+", ":n", p.path.lower().rstrip("/")) or "/"
    kinds: dict = {}
    for e in info.elements:
        kinds[e["kind"]] = min(kinds.get(e["kind"], 0) + 1, 5)   # capped so content changes don't matter
    inputs = sorted(f"{e['kind']}:{e.get('name', '')}" for e in info.elements
                    if e["kind"] not in ("link", "button"))[:40]
    shape = {"host": p.netloc.lower(), "path": path, "kinds": sorted(kinds.items()),
             "inputs": inputs, "forms": min(info.forms, 3)}
    return hashlib.sha1(json.dumps(shape, sort_keys=True).encode()).hexdigest()[:16]


def inspect(page) -> PageInfo:
    try:
        return PageInfo.from_raw(page.evaluate(JS_INVENTORY))
    except Exception:
        info = PageInfo(url=page.url)
        info.flags = compute_flags(info)
        info.fingerprint = fingerprint(info)
        return info
