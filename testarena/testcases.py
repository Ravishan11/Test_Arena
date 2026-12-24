"""Your own test cases: read them (pasted text, CSV, Excel, Confluence table) and turn each written step
("Click Sign in", "Enter 'abc' in Email", "Verify 'Welcome' is displayed") into an action the bot can run.

Nothing here touches a browser, so it is all unit-tested. A step that is not understood is NEVER guessed:
it is marked as not understood (or handed to the AI, when one is switched on)."""
import csv
import io
import re
import zipfile
from xml.etree import ElementTree as ET

ACTIONS = {"goto", "open_page", "click", "fill", "select", "check", "uncheck", "press", "wait", "login",
           "hover", "scroll", "search", "verify_text", "verify_element", "verify_url", "verify_title", "verify_page",
           "verify_logged_in", "verify_error", "verify_enabled", "note"}

# credentials are only placeholders here; the runner swaps in the real ones and never shows them
USERNAME, PASSWORD, WRONG_PASSWORD, FAKE_USER = "{username}", "{password}", "{wrong_password}", "{fake_user}"
PLACEHOLDER_LABELS = {USERNAME: "the valid username", PASSWORD: "the valid password",
                      WRONG_PASSWORD: "a wrong password", FAKE_USER: "an unknown username"}

_NUM_PREFIX = re.compile(r"^\s*(step\s*\d+\s*[:.)-]?|\d+\s*[.):-]|[-*•‣◦⁃]|[a-z]\s*[.)])\s*", re.I)
_QUOTED = re.compile(r"\"([^\"]+)\"|“([^”]+)”|‘([^’]+)’|(?<![\w])'([^']+)'(?![\w])")
_TRAILING_KIND = re.compile(r"\s+(button|btn|link|hyperlink|field|text\s*field|text\s*box|textbox|box|input|"
                            r"tab|icon|menu|menu\s*item|option|check\s*box|checkbox|drop-?\s*down|dropdown|"
                            r"list|radio(\s*button)?|element|label|text|area)\s*$", re.I)
_LEAD_ART = re.compile(r"^(on|onto|in|into|at|to)?\s*(the|a|an)?\s+", re.I)
_DISPLAYED = r"(displayed|visible|shown|show(n|s)?|present|appear(s|ed)?|seen|loaded|opened|open(s)?|available)"
_NEG = re.compile(r"\b(not|no|never|isn'?t|aren'?t|doesn'?t|don'?t|shouldn'?t|cannot|can'?t|won'?t|unable|"
                  r"without|disappear(s|ed)?|hidden)\b", re.I)
_VERIFY_LEAD = re.compile(r"^(verify|validate|ensure|confirm|assert|observe|make\s+sure|check|see|expect(ed)?|"
                          r"it\s+should|the\s+system\s+should|system\s+should)(\s+(that|if|whether|the\s+result))?"
                          r"\s*[:,-]?\s*", re.I)
_SHOULD_LEAD = re.compile(r"^(the\s+)?(i|we|they|user|a\s+user|customer|admin|visitor|system|application|app|page|site)"
                          r"\s+(should|must|will|shall|can|is|gets?)(\s+be(\s+able\s+to)?)?\s+", re.I)


# ----- small helpers ---------------------------------------------------------------------------
def quoted(s: str) -> list:
    return [next(g for g in m.groups() if g) for m in _QUOTED.finditer(s or "")]


def clean_target(s: str) -> str:
    """'on the "Sign in" button.' -> 'Sign in'"""
    s = (s or "").strip().strip(".;,:")
    q = quoted(s)
    if q:
        return q[0].strip()
    s = _LEAD_ART.sub("", " " + s).strip()
    s = re.sub(r"^(the|a|an)\s+", "", s, flags=re.I)
    for _ in range(2):
        s = _TRAILING_KIND.sub("", s).strip()
    return s.strip(" .;,:\"'")


_GHERKIN_KW = re.compile(r"^\s*(given|when|then|and|but|\*)\s+", re.I)


def strip_numbering(line: str) -> str:
    """'2. Click X' / 'Step 2: Click X' / 'And I click X' -> the sentence itself."""
    s = _NUM_PREFIX.sub("", line or "", count=1).strip()
    return _GHERKIN_KW.sub("", s, count=1).strip()


# ----- BDD (Gherkin) wording: "Given I am on the login page", "When the user clicks "Login"" ---------
_SUBJ = (r"(i|we|they|the\s+user|a\s+user|user|the\s+customer|customer|the\s+admin(istrator)?|admin|the\s+visitor|"
         r"visitor|the\s+tester|he|she)")
_VERBS = {"enter", "type", "input", "fill", "provide", "click", "tap", "press", "hit", "select", "choose", "pick",
          "open", "navigate", "go", "visit", "launch", "check", "tick", "uncheck", "untick", "submit", "log", "sign",
          "hover", "scroll", "wait", "clear", "leave", "refresh", "reload", "login", "browse", "access", "load",
          "double-click", "toggle", "expand", "key", "write", "put", "insert", "add", "keep", "mark", "deselect",
          "search"}
_IRREGULAR = {"went": "go", "goes": "go", "chose": "choose", "chosen": "choose", "submitted": "submit",
              "logged": "log", "logs": "log", "tapped": "tap", "hit": "hit", "put": "put", "left": "leave",
              "kept": "keep", "keyed": "key", "browsed": "browse", "signs": "sign", "signed": "sign"}


def _base_verb(word: str) -> str:
    w = word.lower()
    if w in _VERBS:
        return word
    if w in _IRREGULAR:
        return _IRREGULAR[w]
    for cut in (1, 2, 3):                       # clicks/clicked, selects/selected, presses, typed (-d)
        if w[:-cut] in _VERBS:
            return w[:-cut]
    return word


def bdd_normalize(s: str):
    """-> (actions or None, sentence). First-person / third-person BDD sentences become plain commands:
    'I am on the login page' -> open the page; 'the user clicks "Login"' -> 'click "Login"'."""
    m = re.match(rf"^{_SUBJ}\s+(am|is|are)\s+(on|at|in|in\s+the)\s+(the\s+)?(?P<p>.+?)(\s+(page|screen|site|website))?$", s, re.I)
    if m and not re.search(_DISPLAYED, m.group("p"), re.I):
        p = clean_target(m.group("p"))
        if re.fullmatch(r"(home|homepage|home\s*page|application|app|site|website|landing|main)", p, re.I):
            return [act("goto", s, value="")], s
        return [act("open_page", s, target=p)], s
    if re.match(rf"^{_SUBJ}\s+(am|is|are|have|has)\s+(already\s+)?(been\s+|successfully\s+)?(logged|signed)\s*-?\s*in\b", s, re.I):
        return [act("login", s, value="valid")], s
    if re.match(rf"^{_SUBJ}\s+(am|is|are)\s+(a\s+|an\s+)?(registered|valid|existing|new|guest|anonymous|logged\s*-?\s*out|"
                rf"not\s+(logged|signed)\s*-?\s*in|on\s+(a|any)\s+browser)\b|"
                rf"^{_SUBJ}\s+(have|has)\s+(a\s+|an\s+)?(valid\s+|registered\s+|active\s+)?(account|credentials|user\s*name)\b|"
                rf"^(the\s+)?(application|app|site|website|browser|system)\s+is\s+(up|running|open|available|launched)\b", s, re.I):
        return [act("note", s)], s                      # context only: nothing to do in the browser
    m = re.match(rf"^{_SUBJ}\s+(?!(should|must|will|shall|can|could|am|is|are|do|does|did|see|sees|saw|get|gets)\b)"
                 rf"(have\s+|has\s+)?(?P<rest>.+)$", s, re.I)
    if m:
        rest = m.group("rest")
        first, _, tail = rest.partition(" ")
        return None, (_base_verb(first) + (" " + tail if tail else "")).strip()
    first, _, tail = s.partition(" ")                   # 'And clicks the "Login" button' (subject left out)
    return None, (_base_verb(first) + (" " + tail if tail else "")).strip()


def split_lines(text: str) -> list:
    """A steps cell holds several steps: one per line, or '1. x 2. y' on one line."""
    text = (text or "").replace("\r", "\n")
    text = re.sub(r"(?<=\S)\s+(?=(step\s*)?\d{1,2}\s*[.)]\s+\D)", "\n", text, flags=re.I)
    return [strip_numbering(l) for l in text.split("\n") if strip_numbering(l)]


def _credential(desc: str):
    """'valid username' -> placeholder, or None when the text is not about credentials."""
    d = desc.lower()
    wrong = re.search(r"\b(invalid|wrong|incorrect|bad|unregistered|non-?existent|unknown)\b", d)
    if re.search(r"pass\s*word|\bpwd\b", d):
        return WRONG_PASSWORD if wrong else PASSWORD
    if re.search(r"user\s*name|user\s*id|\buser\b|e-?mail|login\s*id|account", d):
        return FAKE_USER if wrong else USERNAME
    return None


def _field_for(desc: str) -> str:
    d = desc.lower()
    if re.search(r"pass\s*word|\bpwd\b", d):
        return "password"
    if re.search(r"user\s*name|user\s*id|e-?mail|login\s*id", d):
        return "username"
    return clean_target(desc)


def _value(raw: str) -> str:
    raw = (raw or "").strip().strip(".;,")
    q = quoted(raw)
    if q:
        return q[0]
    cred = _credential(raw) if re.search(r"\b(valid|invalid|wrong|incorrect|correct|registered|"
                                         r"unregistered|bad|unknown|non-?existent|your|the)\b", raw, re.I) else None
    return cred or raw


def _spoken_value(raw: str):
    """A typed value written out in words, as the BDD export writes it: '"abc"', 'nothing', 'only spaces',
    'a 500-character text', 'the valid username'. -> the value, or None when raw is none of these."""
    r = (raw or "").strip().strip(".;,")
    m = _QUOTED.fullmatch(r)
    if m:
        return next(g for g in m.groups() if g is not None)
    low = r.lower()
    if low in ("nothing", "empty", "an empty value"):
        return ""
    if low == "only spaces":
        return "   "
    m = re.fullmatch(r"an?\s+(\d{1,5})-character\s+text", low)
    if m:
        return "a" * int(m.group(1))
    if re.fullmatch(r"the\s+(valid|correct)\s+(user\s*name|user\s*id|e-?mail)", low):
        return USERNAME
    if re.fullmatch(r"the\s+(valid|correct)\s+password", low):
        return PASSWORD
    return None


# Page checks TestArena runs itself (export writes them as Then-lines). Following your test cases, the bot can't
# measure these, so a person checks them - rather than reading them as "an element called X is (not) shown".
_BOT_ONLY_CHECK = re.compile(
    r"javascript\s+errors?|every\s+link\s+on\s+the\s+page|no\s+image\s+on\s+the\s+page|"
    r"typed\s+characters\s+show\s+as\s+dots|chosen\s+option\s+stays\s+selected|page\s+keeps\s+working|"
    r"^no\s+pop-?\s*up\s+appears|page\s+asking\s+for\s+my\s+e-?mail|no\s+reset\s+e-?mail\s+is\s+sent|"
    r"page\s+has\s+a\s+title\s+in\s+the\s+browser\s+tab", re.I)


def act(do: str, text: str, target: str = "", value: str = "", negate: bool = False) -> dict:
    return {"do": do, "target": target, "value": value, "negate": negate, "text": text}


# ----- one step -> one or more actions ---------------------------------------------------------
def parse_expectation(line: str):
    """'Dashboard page is displayed' -> [verify_page Dashboard]. None when it cannot be checked by a bot."""
    raw = strip_numbering(line).strip()
    if not raw:
        return None
    s = _VERIFY_LEAD.sub("", raw)
    s = _SHOULD_LEAD.sub("", s).strip().rstrip(".")
    s = re.sub(rf"^{_SUBJ}\s+(can\s+)?(sees?|saw|gets?|receives?|views?)\s+", "see ", s, flags=re.I)   # BDD: "I see ..."
    if _BOT_ONLY_CHECK.search(s):
        return None
    if re.search(r"\s+and\s+|;\s*", s):
        # "User is logged in and "Hello" is displayed" = two checks (an "and" inside quotes stays put)
        held = []
        masked = _QUOTED.sub(lambda m: held.append(m.group(0)) or f"\x00{len(held) - 1}\x00", s)
        parts = [re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], p)
                 for p in re.split(r",?\s+and\s+|;\s*", masked) if p.strip()]
        got = [parse_expectation(p) for p in parts] if len(parts) > 1 else [None]
        if all(got):
            return [a for g in got for a in g]
    neg = bool(_NEG.search(s))
    low = s.lower()
    q = quoted(s)

    m = re.search(r"\b(url|address|link)\b.*?\b(contains?|has|includes?|is|be|(?:ends?|starts?|begins?)\s+with|"
                  r"changes?\s+to)\s+(\S+)", s, re.I)
    if m:
        return [act("verify_url", raw, value=(q[0] if q else m.group(3)).strip(".,'\""), negate=neg)]
    if re.search(r"\b(page\s+)?title\b", low) and q:
        return [act("verify_title", raw, value=q[0], negate=neg)]
    if re.search(r"\b(unable|not\s+(be\s+)?able|cannot|can'?t|fails?|failed|not\s+allowed|denied|rejected)\b.*"
                 r"\b(log\s*-?\s*in|sign\s*-?\s*in)\b|"
                 r"\b(log\s*-?\s*in|sign\s*-?\s*in)\b.*\b(fails?|failed|unsuccessful|rejected|denied)\b|"
                 r"\bnot\s+(be\s+)?(logged|signed)\s*-?\s*in\b", low):
        out = [act("verify_logged_in", raw, negate=True)]
        return out + [act("verify_text", raw, value=t) for t in q]
    m = re.search(r"^(?P<x>.+?)\s+(is|are|should\s+be|should\s+remain|must\s+be|will\s+be|becomes?|stays?|remains?)\s+"
                  r"(?P<st>disabled|enabled|greyed\s+out|grayed\s+out|inactive|active|clickable|not\s+clickable)\b", s, re.I)
    if m:
        off = re.search(r"disabled|grey|gray|inactive|not\s+clickable", m.group("st"), re.I)
        return [act("verify_enabled", raw, target=clean_target(m.group("x")), negate=bool(off))]
    if re.search(r"\b(able\s+to\s+(log|sign)\s*-?\s*in)\b", low):
        return [act("verify_logged_in", raw)]
    if re.search(r"\b(log(ged)?\s*-?\s*in|sign(ed)?\s*-?\s*in|login)\b.*\b(success|successful(ly)?|works?|allowed)\b|"
                 r"\bsuccessful(ly)?\s+(log(ged)?|sign(ed)?)\s*-?\s*in\b|\b(is|are|be|gets?)\s+(logged|signed)\s*-?\s*in\b|"
                 r"^(logged|signed)\s*-?\s*in\b", low):
        return [act("verify_logged_in", raw, negate=neg)]
    if re.search(r"\b(error|validation|warning|alert|invalid)\b", low) and not q:
        return [act("verify_error", raw, negate=neg)]
    if q:
        return [act("verify_text", raw, value=t, negate=neg) for t in q]
    m = re.match(r"^(not\s+)?(be\s+)?(still\s+)?(on|at|remain(s)?\s+on|stay(s)?\s+on|be\s+taken\s+to)\s+(the\s+)?(?P<p>.+?)"
                 r"(\s+(page|screen))?$", s, re.I)
    if m:
        return [act("verify_page", raw, target=clean_target(m.group("p")), negate=neg)]
    m = re.match(r"^(not\s+)?(see|view|get|receive|be\s+shown|be\s+presented\s+with)\s+(?P<x>.+)$", s, re.I)
    if m:
        x = m.group("x")
        if re.search(r"\s(page|screen)\s*$", x, re.I):
            return [act("verify_page", raw, target=clean_target(re.sub(r"\s+(page|screen)\s*$", "", x, flags=re.I)),
                        negate=neg)]
        return [act("verify_element", raw, target=clean_target(x), negate=neg)]
    m = re.search(r"\b(redirect(ed|s)?|navigat(ed|es)|taken|land(s|ed)?|directed|routed|moved|goes|go)\s+(back\s+)?"
                  r"(to|on)\s+(?P<p>.+)$", s, re.I)
    if m:
        return [act("verify_page", raw, target=clean_target(re.sub(r"\s+(page|screen)\b.*$", "", m.group("p"), flags=re.I)),
                    negate=neg)]
    m = re.search(rf"^(?P<x>.+?)\s+(page|screen|form|window)\s+(is\s+|are\s+|should\s+be\s+|gets\s+|will\s+be\s+)?"
                  rf"(not\s+)?{_DISPLAYED}", s, re.I)
    if m:
        return [act("verify_page", raw, target=clean_target(m.group("x")), negate=neg)]
    m = re.search(rf"^(?P<x>.+?)\s+(is|are|should\s+be|should|must\s+be|will\s+be|gets|get|becomes?)\s+(not\s+)?"
                  rf"(be\s+)?{_DISPLAYED}", s, re.I) or re.search(rf"^(?P<x>.+?)\s+{_DISPLAYED}\b", s, re.I)
    if m:
        x = clean_target(m.group("x"))
        if x and len(x) <= 60:
            return [act("verify_element", raw, target=x, negate=neg)]
    m = re.search(rf"^{_DISPLAYED}\s+(?P<x>.+)$", s, re.I)
    if m:
        return [act("verify_element", raw, target=clean_target(m.group("x")), negate=neg)]
    return None


_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.I)
_HOME_WORDS = r"(application|app|website|web\s*site|site|portal|url|browser|home\s*page|homepage|landing\s*page|base\s*url)"


_Q = r"[\"“](?P<v>[^\"”]*)[\"”]"


def _multi_fill(rest: str, raw: str):
    held = []
    masked = _QUOTED.sub(lambda m: held.append(m.group(0)) or f"\x00{len(held) - 1}\x00", rest)
    parts = [re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], p).strip()
             for p in re.split(r",?\s+and\s+|,\s*", masked) if p.strip()]
    out = []
    for p in parts:
        m = re.match(rf"^(the\s+)?(?P<f>[^\"“]+?)\s+(as\s+|=\s*|:\s*|of\s+)?{_Q}(\s+(field|box))?$", p, re.I) or \
            re.match(rf"^{_Q}\s+(in|into|as|for)\s+(the\s+)?(?P<f>.+)$", p, re.I)
        if not m:
            return None
        out.append(act("fill", raw, target=_field_for(m.group("f")), value=m.group("v")))
    return out


def parse_step(line: str):
    """One written step -> list of actions, or None when it is not understood."""
    raw = strip_numbering(line)
    s = raw.strip().rstrip(".")
    if not s:
        return []
    if re.match(rf"^{_SUBJ}\s+(should|must|shall|will|can\s+see|see|sees|saw)\b", s, re.I):
        return parse_expectation(s)                          # BDD "Then I should see ..." used inside the steps
    pre, s = bdd_normalize(s)
    if pre:
        return pre
    low = s.lower()

    # navigation
    url = _URL_RE.search(s)
    if url and re.match(r"^(open|go|navigate|visit|launch|browse|load|enter|type|hit|access)\b", low):
        return [act("goto", raw, value=url.group(0).rstrip(".,)"))]
    if re.match(rf"^(open|go\s+to|navigate\s+to|visit|launch|browse\s+to|load|access)\s+(the\s+)?({_HOME_WORDS}|"
                rf"chrome|edge|firefox)\b", low):
        return [act("goto", raw, value="")]                       # "" = the website URL given in the form
    if re.match(r"^(go\s+back|navigate\s+back|click\s+(the\s+)?browser\s+back)", low):
        return [act("press", raw, value="back")]
    if re.match(r"^(refresh|reload)\b", low):
        return [act("press", raw, value="reload")]

    # sign in / out as one step
    if re.match(r"^(log\s*-?\s*in|login|sign\s*-?\s*in|signin)\b", low) and not re.search(r"\b(page|screen)\b.*" + _DISPLAYED, low) \
            and not re.match(r"^(log\s*-?\s*in|login|sign\s*-?\s*in)\s+(button|link)\b", low):
        bad = re.search(r"\b(invalid|wrong|incorrect|bad|unregistered|non-?existent)\b", low)
        return [act("login", raw, value="invalid" if bad else "valid")]
    if re.match(r"^(log\s*-?\s*out|logout|sign\s*-?\s*out|signout)\b", low):
        return [act("click", raw, target="Logout")]

    # keyboard / waiting / scrolling
    m = re.match(r"^(press|hit|tap)\s+(the\s+)?(enter|return|tab|escape|esc|space|backspace)\b", low)
    if m:
        return [act("press", raw, value={"return": "Enter", "esc": "Escape"}.get(m.group(3), m.group(3).title()))]
    m = re.match(r"^wait\b(.*?(\d+)\s*(s|sec|secs|second|seconds)?\b)?", low)
    if m:
        return [act("wait", raw, value=m.group(2) or "2")]
    m = re.match(r"^scroll\b(\s+(down|up))?(\s+to\s+(?P<t>.+))?", s, re.I)
    if m:
        t = clean_target(m.group("t") or "")
        return [act("scroll", raw, target="" if t.lower() in ("", "bottom", "top", "end") else t,
                    value=(m.group(2) or "down").lower() if not t or t.lower() != "top" else "up")]
    m = re.match(r"^(hover|mouse\s*-?\s*over|move\s+(the\s+)?(mouse|cursor))\s+(on|over|to)?\s*(?P<t>.+)$", s, re.I)
    if m:
        return [act("hover", raw, target=clean_target(m.group("t")))]

    # searching: "Search for "shoes"", "Search with the box left empty"
    if re.match(r"^search\s+(with\s+)?(the\s+|an\s+)?(empty\s+)?(search\s+)?(box|field|bar)\s*(left\s+)?(empty|blank)?\s*$",
                low) and re.search(r"empty|blank", low):
        return [act("search", raw, value="")]
    m = re.match(r"^search\s+(for|with)\s+(?P<v>.+)$", s, re.I)
    if m:
        v = _spoken_value(m.group("v"))
        return [act("search", raw, value=v if v is not None else _value(m.group("v")))]

    # typing
    m = re.match(r"^(leave|keep)\s+(the\s+)?(?P<f>.+?)\s+(field\s+|box\s+)?(as\s+)?(empty|blank)\b", s, re.I) or \
        re.match(r"^(clear)\s+(the\s+)?(?P<f>.+?)(\s+field)?$", s, re.I)
    if m:
        return [act("fill", raw, target=_field_for(m.group("f")), value="")]
    verb = r"(enter|type|input|fill(\s+in)?|fill\s+out|provide|key\s*in|write|put|give|insert|add)"
    # 'Enter "abc" as the username' / 'Enter nothing as the password': the value first, then the field
    m = re.match(rf"^{verb}\s+(?P<v>.+?)\s+(as|for)\s+(the\s+|my\s+)?(?P<f>user\s*name|user\s*id|password|"
                 rf"e-?mail(\s+address)?)(\s+(field|box))?$", s, re.I)
    if m and _spoken_value(m.group("v")) is not None:
        return [act("fill", raw, target=_field_for(m.group("f")), value=_spoken_value(m.group("v")))]
    m = re.match(rf"^{verb}\s+(?P<rest>.+)$", s, re.I)
    if m and len(quoted(m.group("rest"))) >= 2 and re.search(r"\band\b|,", m.group("rest")):
        several = _multi_fill(m.group("rest"), raw)        # 'enter username "a" and password "b"'
        if several:
            return several
    m = re.match(rf"^{verb}\s+(?P<v>.+?)\s+(in|into|in\s+to|on|for|to|inside)\s+(the\s+)?(?P<f>.+)$", s, re.I)
    if m and not re.match(r"^(the\s+)?(user\s*name|username|password|e-?mail)\s*$", m.group("v"), re.I):
        return [act("fill", raw, target=_field_for(m.group("f")), value=_value(m.group("v")))]
    m = re.match(rf"^{verb}\s+(the\s+)?(?P<f>.+?)\s*(\bas\b|\bwith\b|=|:)\s*(?P<v>.+)$", s, re.I)
    if m:
        return [act("fill", raw, target=_field_for(m.group("f")), value=_value(m.group("v")))]
    m = re.match(rf"^{verb}\s+(a\s+|an\s+|the\s+|your\s+)?(?P<d>.+)$", s, re.I)
    if m:
        d = m.group("d")
        cred = _credential(d) if not re.search(r"\band\b|,", d) else None
        if cred:
            return [act("fill", raw, target=_field_for(d), value=cred)]
        if re.search(r"\band\b|,", d) and _credential(re.split(r"\s+and\s+|,", d)[-1]):   # "enter valid username and password"
            parts = [p.strip() for p in re.split(r"\s+and\s+|,", d) if p.strip()]
            lead = re.match(r"(valid|invalid|wrong|incorrect|correct)\s+", parts[0], re.I)
            out = []
            for p in parts:
                p2 = p if not lead or re.match(r"(valid|invalid|wrong|incorrect|correct)\b", p, re.I) else f"{lead.group(1)} {p}"
                c = _credential(p2)
                if not c:
                    return None
                out.append(act("fill", raw, target=_field_for(p2), value=c))
            return out

    # choosing
    if re.search(r"\b(each|every|all)\s+(the\s+)?(drop-?\s*downs?|dropdowns?|lists?|menus?)\b", low):
        return None                     # "choose an option in each dropdown": no single dropdown to name - not guessed
    m = re.match(r"^(select|choose|pick)\s+(?P<v>.+?)\s+(from|in|under|on)\s+(the\s+)?(?P<f>.+?)(\s+(drop-?\s*down|dropdown|list|menu|combo\s*box))?$",
                 s, re.I)
    if m and not re.search(r"\b(check\s*box|checkbox|radio)\b", s, re.I):
        return [act("select", raw, target=clean_target(m.group("f")), value=_value(m.group("v")))]
    if re.match(r"^(uncheck|untick|un-check|deselect)\b", low):
        return [act("uncheck", raw, target=clean_target(re.sub(r"^\S+\s+", "", s)))]
    if re.match(r"^(check|tick|enable|mark)\b", low) and (re.search(r"check\s*box|checkbox|tick\s*box", low) or
                                                         not re.search(r"\b(is|are|should|that|if|whether|displayed|"
                                                                       r"visible|shown|appears?|works?)\b", low)):
        return [act("check", raw, target=clean_target(re.sub(r"^\S+\s+", "", s)))]

    # checking (before clicking: "Check that ..." / "Verify ...")
    if _VERIFY_LEAD.match(s) or re.search(r"\bshould\b|\bmust\b|\bis\s+" + _DISPLAYED, low):
        return parse_expectation(s)

    # clicking
    m = re.match(r"^(click|double[\s-]?click|tap|press|hit|select|choose|open|expand|go\s+to|navigate\s+to|"
                 r"submit|toggle)\s+(on\s+)?(?P<t>.+)$", s, re.I)
    if m:
        verb_ = m.group(1).lower()
        t = m.group("t")
        if re.search(r"\b(page|screen|section|tab)\s*$", t, re.I) and verb_ in ("open", "go to", "navigate to"):
            return [act("open_page", raw, target=clean_target(re.sub(r"\s+(page|screen|section)\s*$", "", t, flags=re.I)))]
        if verb_ in ("go to", "navigate to"):
            return [act("open_page", raw, target=clean_target(t))]
        if verb_ == "submit" and re.match(r"^(the\s+)?(form|details|page)\s*$", t, re.I):
            return [act("press", raw, value="Enter")]
        return [act("click", raw, target=clean_target(t))]
    if re.match(r"^(submit)\s*(the\s+)?(form)?$", low):
        return [act("press", raw, value="Enter")]
    return None


def compile_case(case: dict) -> dict:
    """Adds 'actions' (steps), 'checks' (expected results) and 'not_understood' (lines that are neither)."""
    actions, checks, unknown = [], [], []
    pre = case.get("precondition", "") or ""
    for line in split_lines(pre):
        # a precondition the bot can do (open a page, sign in) is done first; plain context is skipped
        a = parse_step(line)
        if a and not all(x["do"] == "note" for x in a):
            actions += [{**x, "text": f"Precondition: {x['text']}"} for x in a]
        elif re.search(r"\b(logged|signed)\s*-?\s*in\b|\blog\s*in\s+first\b", line, re.I) and \
                not re.search(r"\bnot\s+(logged|signed)", line, re.I):
            actions.append(act("login", f"Precondition: {line.strip()}", value="valid"))
    for i, line in enumerate(case.get("steps") or [], 1):
        a = parse_step(line)
        if a is None:
            unknown.append({"where": f"step {i}", "text": line})
            actions.append(act("unknown", line))
        else:
            actions += a
    for line in case.get("expected") or []:
        c = parse_expectation(line)
        if c is None:
            checks.append(act("manual", line))           # not checkable by a bot: shown for a human look
        else:
            checks += c
    if not case.get("expected"):
        # no separate expected result (e.g. Then-lines left inside the steps): the checks at the end are it
        while actions and actions[-1]["do"].startswith("verify_"):
            checks.insert(0, actions.pop())
    return {**case, "actions": actions, "checks": checks, "not_understood": unknown}


# ----- BDD / Gherkin files ---------------------------------------------------------------------------
_G_STEP = re.compile(r"^\s*(?P<kw>given|when|then|and|but|\*)\s+(?P<text>.+)$", re.I)
_G_BLOCK = re.compile(r"^\s*(?P<kw>feature|rule|background|scenario\s+outline|scenario\s+template|scenario|example|"
                      r"examples|scenarios)\s*:\s*(?P<name>.*)$", re.I)


def looks_gherkin(text: str) -> bool:
    t = text or ""
    return bool(re.search(r"^\s*(feature|scenario(\s+outline)?|background)\s*:", t, re.I | re.M)) or \
        len(re.findall(r"^\s*(given|when|then)\s+", t, re.I | re.M)) >= 2


def gherkin_split(lines: list):
    """[(kw, text)] -> (steps, expected). The Then-block at the end is the expected result; a Then in the
    middle (When .. Then .. When .. Then) stays in the steps and is checked right there."""
    seq, last = [], "given"
    for kw, text in lines:
        kw = kw.lower()
        kw = last if kw in ("and", "but", "*") else kw
        last = kw
        seq.append((kw, text))
    cut = len(seq)
    while cut > 0 and seq[cut - 1][0] == "then":
        cut -= 1
    return [t for _, t in seq[:cut]], [t for _, t in seq[cut:]]


def _table_row(line: str) -> list:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_gherkin(text: str) -> list:
    """Feature files: Background, Scenario, Scenario Outline + Examples (one test case per example row), tags."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    background, scenarios, cur, tags, in_doc, mode = [], [], None, [], False, ""
    for line in lines:
        s = line.strip()
        if s.startswith('"""') or s.startswith("```"):
            in_doc = not in_doc
            continue
        if in_doc or not s or s.startswith("#"):
            continue
        if s.startswith("@"):
            tags += re.findall(r"@([\w.:-]+)", s)
            continue
        b = _G_BLOCK.match(s)
        if b:
            kind = re.sub(r"\s+", " ", b.group("kw").lower())
            if kind in ("feature", "rule"):
                mode, tags = "", []
            elif kind == "background":
                mode = "background"
            elif kind in ("examples", "scenarios"):
                if cur is not None:
                    cur["examples"].append([])
                mode = "examples"
            else:
                cur = {"name": b.group("name").strip(), "tags": tags, "steps": [], "examples": []}
                scenarios.append(cur)
                mode, tags = "scenario", []
            continue
        if s.startswith("|"):
            if mode == "examples" and cur is not None and cur["examples"]:
                cur["examples"][-1].append(_table_row(s))
            continue                                   # a data table under a step: not used
        m = _G_STEP.match(s)
        if m:
            (background if mode == "background" else cur["steps"] if cur is not None else background).append(
                (m.group("kw"), m.group("text").strip()))
    out = []
    for n, sc in enumerate(scenarios, 1):
        tag_id = next((t for t in sc["tags"] if re.search(r"\d", t) and re.match(r"(tc|test|id|sc|case)", t, re.I)), None)
        base_id = tag_id or f"SC{n:02d}"
        steps, expected = gherkin_split(background + sc["steps"])
        rows = [r for table in sc["examples"] if len(table) > 1 for r in table[1:]]
        if not rows:
            out.append({"id": base_id, "title": sc["name"] or base_id, "precondition": "", "steps": steps,
                        "expected": expected, "data": "", "tags": sc["tags"]})
            continue
        k = 0
        for table in sc["examples"]:
            if len(table) < 2:
                continue
            head = table[0]
            for row in table[1:]:
                k += 1
                vals = dict(zip(head, row))
                sub = lambda t: re.sub(r"<([^<>]+)>", lambda m: vals.get(m.group(1).strip(), m.group(0)), t)
                out.append({"id": f"{base_id}.{k}", "title": f"{sub(sc['name']) or base_id} [{', '.join(f'{h}={v}' for h, v in vals.items())}]",
                            "precondition": "", "steps": [sub(t) for t in steps], "expected": [sub(t) for t in expected],
                            "data": "", "tags": sc["tags"]})
    return out


# ----- reading test cases -----------------------------------------------------------------------
_COLS = {
    "id": r"^(tc|test)?\s*(case)?\s*(id|no\.?|number|#|s\.?\s*no\.?|sl\.?\s*no\.?)$|^id$",
    "title": r"title|summary|scenario|test\s*case(\s*name)?$|name|description|objective",
    "precondition": r"pre-?\s*condition|pre-?\s*requisite|setup|given",
    "steps": r"steps?|actions?|procedure|test\s*steps|when",
    "expected": r"expected|result|outcome|then|verification",
    "data": r"test\s*data|data|input",
}


def map_columns(header: list) -> dict:
    """Header cells -> which column holds id / title / steps / expected. Expected wins over 'result'."""
    out = {}
    cells = [(i, (h or "").strip().lower()) for i, h in enumerate(header)]
    for key in ("expected", "precondition", "steps", "id", "data", "title"):
        for i, h in cells:
            if h and i not in out.values() and re.search(_COLS[key], h, re.I):
                if key == "expected" and re.search(r"actual", h):
                    continue
                if key == "title" and re.search(r"step|expect", h):
                    continue
                out[key] = i
                break
    return out


def cases_from_rows(rows: list) -> list:
    rows = [[(c or "").strip() if isinstance(c, str) else ("" if c is None else str(c)) for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    cols = {}
    start = 0
    for k, r in enumerate(rows[:5]):
        cols = map_columns(r)
        if "steps" in cols:
            start = k + 1
            break
    if "steps" not in cols:
        # BDD sheets often keep the whole scenario (Given/When/Then) in one cell
        out = []
        for r in rows:
            for cell in r:
                if looks_gherkin(cell):
                    out += parse_text(cell)
        seen = set()
        for i, c in enumerate(out, 1):
            if c["id"] in seen:
                c["id"] = f"SC{i:02d}"
            seen.add(c["id"])
        return out
    get = lambda r, k: r[cols[k]] if k in cols and cols[k] < len(r) else ""
    out = []
    for r in rows[start:]:
        raw_steps = get(r, "steps")
        then_lines = []
        if looks_gherkin(raw_steps) or _G_STEP.match(raw_steps.strip().split("\n")[0] if raw_steps.strip() else ""):
            steps, then_lines = gherkin_split([(m.group("kw"), m.group("text").strip()) for m in
                                               map(_G_STEP.match, raw_steps.replace("\r", "\n").split("\n")) if m])
        else:
            steps = split_lines(raw_steps)
        cid, title = get(r, "id"), get(r, "title")
        if not steps and out and not cid and not title:
            continue
        if not steps and not title:
            continue
        if not cid and not title and out:          # continuation row: more steps for the case above
            out[-1]["steps"] += steps
            out[-1]["expected"] += split_lines(get(r, "expected"))
            continue
        data = get(r, "data")
        out.append({"id": cid or f"TC{len(out) + 1:02d}", "title": title or (steps[0] if steps else cid),
                    "precondition": get(r, "precondition"), "steps": steps,
                    "expected": split_lines(get(r, "expected")) + then_lines, "data": data})
    return out


_CASE_HEAD = re.compile(r"^\s*(?:#+\s*)?(?:test\s*case\s*(?:id)?\s*[:#-]?\s*)?(?P<id>(?:tc|test)[\s_-]*\d+[\w.-]*)\s*[:.)-]?\s*(?P<title>.*)$", re.I)
_SECTION = re.compile(r"^\s*(?P<k>title|summary|scenario|pre-?\s*conditions?|pre-?\s*requisites?|steps?|test\s+steps|"
                      r"expected(\s+results?)?|expected\s+outcome|result|test\s+data|data)\s*[:\-]\s*(?P<rest>.*)$", re.I)


def parse_text(text: str) -> list:
    """Pasted test cases. Either a table copied from Excel (tabs), or blocks like:
        TC01: Login with valid details
        Precondition: ...
        Steps:
        1. Open the login page
        2. Enter "admin" in Username
        Expected: Dashboard is displayed"""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    if looks_gherkin(text) and not re.search(r"^\s*(steps?|test\s+steps)\s*[:\-]", text, re.I | re.M):
        got = parse_gherkin(text)
        if got:
            return got
        # Given/When/Then lines without a Scenario: heading -> one test case
        steps, expected = gherkin_split([(m.group("kw"), m.group("text").strip()) for m in
                                         map(_G_STEP.match, text.split("\n")) if m])
        return [{"id": "SC01", "title": steps[0] if steps else "Scenario", "precondition": "", "steps": steps,
                 "expected": expected, "data": ""}] if steps or expected else []
    lines = text.split("\n")
    if sum(1 for l in lines[:3] if "\t" in l) >= 1 and "\t" in lines[0]:
        rows = list(csv.reader(io.StringIO(text), delimiter="\t"))
        got = cases_from_rows(rows)
        if got:
            return got
    cases, cur, section = [], None, "steps"

    def new(cid, title):
        c = {"id": cid or f"TC{len(cases) + 1:02d}", "title": title, "precondition": "", "steps": [], "expected": [],
             "data": ""}
        cases.append(c)
        return c

    for line in lines:
        if not line.strip():
            continue
        h = _CASE_HEAD.match(line)
        if h and not _SECTION.match(line):
            cur, section = new(re.sub(r"\s+", "", h.group("id")).upper(), h.group("title").strip(" :-")), "steps"
            continue
        sm = _SECTION.match(line)
        if sm:
            k = sm.group("k").lower()
            if cur is None:
                cur = new("", "")
            rest = sm.group("rest").strip()
            if k.startswith(("title", "summary", "scenario")):
                cur["title"] = rest
                continue
            section = ("precondition" if k.startswith("pre") else "expected" if k.startswith(("expected", "result"))
                       else "data" if "data" in k else "steps")
            if rest:
                if section in ("precondition", "data"):
                    cur[section] = (cur[section] + " " + rest).strip()
                else:
                    cur[section] += split_lines(rest)
            continue
        if cur is None:
            cur = new("", "")
        if section in ("precondition", "data"):
            cur[section] = (cur[section] + " " + line.strip()).strip()
        else:
            cur[section] += split_lines(line)
    for c in cases:
        if not c["title"]:
            c["title"] = c["steps"][0] if c["steps"] else c["id"]
    return [c for c in cases if c["steps"] or c["expected"]]


def _xlsx_rows(data: bytes) -> list:
    """First worksheet of an .xlsx file as rows of text (no extra library needed)."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            return []
        root = ET.fromstring(z.read(sheets[0]))
    rows = []
    for row in root.iter(f"{{{ns['m']}}}row"):
        cells = {}
        for c in row.findall("m:c", ns):
            ref = re.match(r"([A-Z]+)", c.get("r", "A"))
            col = 0
            for ch in ref.group(1):
                col = col * 26 + ord(ch) - 64
            t, v = c.get("t"), c.find("m:v", ns)
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
            else:
                val = v.text if v is not None else ""
            cells[col - 1] = val or ""
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
    return rows


def parse_file(name: str, data: bytes) -> list:
    n = (name or "").lower()
    if n.endswith((".xlsx", ".xlsm")):
        return cases_from_rows(_xlsx_rows(data))
    text = data.decode("utf-8-sig", errors="replace")
    if n.endswith(".csv"):
        return cases_from_rows(list(csv.reader(io.StringIO(text))))
    if n.endswith(".feature"):
        return parse_gherkin(text)
    return parse_text(text)
