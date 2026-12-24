"""Build the TestArena POC (end-to-end flow) PDF."""
import sys
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

PROJECT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
RUN = PROJECT / "data" / "runs" / "20261221_220549_876a" / "shots"

pdfmetrics.registerFont(TTFont("Arial", r"C:\Windows\Fonts\arial.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Bold", r"C:\Windows\Fonts\arialbd.ttf"))
pdfmetrics.registerFont(TTFont("Arial-Italic", r"C:\Windows\Fonts\ariali.ttf"))
pdfmetrics.registerFont(TTFont("Consolas", r"C:\Windows\Fonts\consola.ttf"))
from reportlab.pdfbase.pdfmetrics import registerFontFamily  # noqa: E402
registerFontFamily("Arial", normal="Arial", bold="Arial-Bold", italic="Arial-Italic", boldItalic="Arial-Bold")

NAVY = colors.HexColor("#1F3A5F")
TEAL = colors.HexColor("#0F766E")
TEAL_L = colors.HexColor("#E6F4F2")
GREY_L = colors.HexColor("#F3F4F6")
GREY = colors.HexColor("#6B7280")
LINE = colors.HexColor("#D1D5DB")
AMBER_L = colors.HexColor("#FEF3C7")
GREEN = colors.HexColor("#15803D")
RED = colors.HexColor("#B91C1C")
AMBER = colors.HexColor("#B45309")

W, H = A4
MARGIN = 18 * mm
CW = W - 2 * MARGIN

S = {
    "title": ParagraphStyle("title", fontName="Arial-Bold", fontSize=28, leading=34, textColor=NAVY),
    "subtitle": ParagraphStyle("subtitle", fontName="Arial", fontSize=14, leading=19, textColor=TEAL),
    "h1": ParagraphStyle("h1", fontName="Arial-Bold", fontSize=17, leading=22, textColor=NAVY,
                         spaceBefore=12, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="Arial-Bold", fontSize=12.5, leading=16, textColor=TEAL,
                         spaceBefore=10, spaceAfter=5),
    "body": ParagraphStyle("body", fontName="Arial", fontSize=9.8, leading=14, spaceAfter=5),
    "small": ParagraphStyle("small", fontName="Arial", fontSize=8.5, leading=11.5, textColor=GREY),
    "cell": ParagraphStyle("cell", fontName="Arial", fontSize=8.6, leading=11.2),
    "cellb": ParagraphStyle("cellb", fontName="Arial-Bold", fontSize=8.6, leading=11.2),
    "head": ParagraphStyle("head", fontName="Arial-Bold", fontSize=8.8, leading=11.2, textColor=colors.white),
    "bullet": ParagraphStyle("bullet", fontName="Arial", fontSize=9.8, leading=14, leftIndent=14,
                             bulletIndent=3, spaceAfter=2.5),
    "code": ParagraphStyle("code", fontName="Consolas", fontSize=8.6, leading=12, backColor=GREY_L,
                           borderPadding=(6, 6, 6, 6), leftIndent=6, rightIndent=6, spaceBefore=4, spaceAfter=10),
    "callout": ParagraphStyle("callout", fontName="Arial", fontSize=9.6, leading=13.5, backColor=TEAL_L,
                              borderPadding=(8, 8, 8, 8), leftIndent=8, rightIndent=8, spaceBefore=6,
                              spaceAfter=12, borderColor=TEAL, borderWidth=0),
    "caption": ParagraphStyle("caption", fontName="Arial-Italic", fontSize=8.3, leading=11, textColor=GREY,
                              alignment=TA_CENTER, spaceBefore=3, spaceAfter=10),
}


def P(text, style="body"):
    return Paragraph(text, S[style])


def bullets(items):
    return [Paragraph(t, S["bullet"], bulletText="\u2022") for t in items]


def numbered(items):
    return [Paragraph(t, S["bullet"], bulletText=f"{i}.") for i, t in enumerate(items, 1)]


def code(text):
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
    return Paragraph(esc.replace("  ", "&nbsp;&nbsp;"), S["code"])


def table(rows, widths, head=True, zebra=True, extra=None):
    data = []
    for i, r in enumerate(rows):
        st = "head" if (head and i == 0) else "cell"
        data.append([c if not isinstance(c, str) else Paragraph(c, S[st]) for c in r])
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("GRID", (0, 0), (-1, -1), 0.4, LINE),
             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
             ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]
    if head:
        style.append(("BACKGROUND", (0, 0), (-1, 0), NAVY))
    if zebra:
        for i in range(1 if head else 0, len(rows)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), GREY_L))
    t.setStyle(TableStyle(style + (extra or [])))
    return t


# ---------------------------------------------------------------- diagrams
def _arrow(d, x1, y1, x2, y2, color=GREY):
    d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=1.2))
    import math
    a = math.atan2(y2 - y1, x2 - x1)
    s = 5
    p1 = (x2 - s * math.cos(a - 0.45), y2 - s * math.sin(a - 0.45))
    p2 = (x2 - s * math.cos(a + 0.45), y2 - s * math.sin(a + 0.45))
    d.add(Polygon([x2, y2, p1[0], p1[1], p2[0], p2[1]], fillColor=color, strokeColor=color))


def _wrap(text, font, size, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if pdfmetrics.stringWidth(t, font, size) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _box(d, x, y, w, h, title, sub="", fill=TEAL_L, stroke=TEAL, num=None):
    d.add(Rect(x, y, w, h, rx=5, ry=5, fillColor=fill, strokeColor=stroke, strokeWidth=0.9))
    tl = _wrap(title, "Arial-Bold", 8.2, w - 10)
    sl = _wrap(sub, "Arial", 6.9, w - 10) if sub else []
    total = len(tl) * 9.6 + len(sl) * 8.2
    ty = y + h / 2 + total / 2 - 7.6
    for line in tl:
        d.add(String(x + w / 2, ty, line, fontName="Arial-Bold", fontSize=8.2, fillColor=NAVY, textAnchor="middle"))
        ty -= 9.6
    for line in sl:
        d.add(String(x + w / 2, ty, line, fontName="Arial", fontSize=6.9, fillColor=GREY, textAnchor="middle"))
        ty -= 8.2
    if num is not None:
        d.add(Rect(x - 5, y + h - 9, 15, 13, rx=6, ry=6, fillColor=NAVY, strokeColor=NAVY))
        d.add(String(x + 2.5, y + h - 5.5, str(num), fontName="Arial-Bold", fontSize=7.5,
                     fillColor=colors.white, textAnchor="middle"))


def snake_flow(steps, per_row=4, bw=None, bh=52, gap_x=20, gap_y=26):
    """Numbered boxes in rows, left to right; an elbow arrow joins the end of one row to the start of the next."""
    bw = bw or (CW - (per_row - 1) * gap_x - 10) / per_row
    rows = [steps[i:i + per_row] for i in range(0, len(steps), per_row)]
    height = len(rows) * bh + (len(rows) - 1) * gap_y + 10
    d = Drawing(CW, height)
    x0 = 8
    coords = []
    for r, row in enumerate(rows):
        y = height - 6 - bh - r * (bh + gap_y)
        for c, (t, s) in enumerate(row):
            x = x0 + c * (bw + gap_x)
            coords.append((x, y))
            fill = AMBER_L if t.startswith("!") else TEAL_L
            _box(d, x, y, bw, bh, t.lstrip("!"), s, fill=fill, num=len(coords))
            if c > 0:
                _arrow(d, x - gap_x + 1, y + bh / 2, x - 1, y + bh / 2)
        if r + 1 < len(rows):
            lx, ly = coords[-1]
            mid = ly - gap_y / 2
            nx = x0 + bw / 2
            d.add(Line(lx + bw / 2, ly, lx + bw / 2, mid, strokeColor=GREY, strokeWidth=1.2))
            d.add(Line(lx + bw / 2, mid, nx, mid, strokeColor=GREY, strokeWidth=1.2))
            _arrow(d, nx, mid, nx, mid - gap_y / 2 + 1)
    return d


def architecture():
    layers = [
        ("USER", [("Web UI  (Flask + waitress)", "templates/index.html - tab 1 Explore, tab 2 My test cases, /brain")]),
        ("RUNNERS", [("AutonomousAgent", "agent.py - crawl & test a site"),
                     ("ScriptedRun", "scripted.py - follow your test cases")]),
        ("ENGINE", [("Page Inspector", "page_inspector.py"), ("Classifier", "classifier/"),
                    ("Planner + Test packs", "planner.py, test_packs/"), ("Consultant", "consultant.py"),
                    ("Executor + Healing", "executor.py, healing/")]),
        ("SERVICES", [("Playwright browser", "Chromium / Chrome / Edge"),
                      ("AI transports", "ChatGPT web, OpenAI-compatible API, CLI"),
                      ("Brain", "knowledge.py - data/brain/"), ("Confluence", "confluence.py - REST API")]),
        ("OUTPUT", [("Reports", "report.html, report.json, shots/"),
                    ("Export", "export.py - BDD .feature + scripts in 4 languages")]),
    ]
    lw, bh, gy = 58, 40, 20
    height = len(layers) * bh + (len(layers) - 1) * gy + 8
    d = Drawing(CW, height)
    area = CW - lw - 6
    for i, (name, boxes) in enumerate(layers):
        y = height - 4 - bh - i * (bh + gy)
        d.add(Rect(0, y, lw - 6, bh, rx=4, ry=4, fillColor=NAVY, strokeColor=NAVY))
        d.add(String((lw - 6) / 2, y + bh / 2 - 3, name, fontName="Arial-Bold", fontSize=7.6,
                     fillColor=colors.white, textAnchor="middle"))
        g = 8
        bw = (area - (len(boxes) - 1) * g) / len(boxes)
        for j, (t, s) in enumerate(boxes):
            _box(d, lw + j * (bw + g), y, bw, bh, t, s)
        if i + 1 < len(layers):
            cx = lw + area / 2
            _arrow(d, cx, y - 1, cx, y - gy + 1)
    return d


def brain_loop():
    d = Drawing(CW, 150)
    bw, bh = 120, 42
    pos = {
        "page": (10, 96), "fit": (178, 96), "run": (346, 96),
        "ask": (178, 14), "fail": (346, 14),
    }
    _box(d, *pos["page"], bw, bh, "New page inspected", "signature = page type + features")
    _box(d, *pos["fit"], bw, bh, "Brain: remembered tests that fit", "this site, then other sites")
    _box(d, *pos["run"], bw, bh, "Run tests, record pass/fail", "confidence + per-test history")
    _box(d, *pos["ask"], bw, bh, "Ask the AI (fewer than 3 fit)", "answer ADDED to the brain", fill=AMBER_L)
    _box(d, *pos["fail"], bw, bh, "Remembered test failed?", "AI recheck: real bug or wrong test", fill=AMBER_L)
    _arrow(d, 130, 117, 177, 117)
    _arrow(d, 298, 117, 345, 117)
    _arrow(d, 238, 95, 238, 57)
    d.add(String(244, 75, "too few fit", fontName="Arial", fontSize=6.8, fillColor=GREY))
    _arrow(d, 298, 35, 345, 35)
    d.add(String(301, 40, "new tests", fontName="Arial", fontSize=6.8, fillColor=GREY))
    _arrow(d, 406, 95, 406, 57)
    d.add(String(411, 75, "on failure", fontName="Arial", fontSize=6.8, fillColor=GREY))
    d.add(Line(466, 35, 482, 35, strokeColor=GREY, strokeWidth=1.2))
    d.add(Line(482, 35, 482, 146, strokeColor=GREY, strokeWidth=1.2))
    d.add(Line(482, 146, 238, 146, strokeColor=GREY, strokeWidth=1.2))
    _arrow(d, 238, 146, 238, 139)
    d.add(String(360, 149, "corrected test replaces the old one, or it is dropped", fontName="Arial",
                 fontSize=6.8, fillColor=GREY, textAnchor="middle"))
    return d


def shot(path, width, caption):
    ir = ImageReader(str(path))
    iw, ih = ir.getSize()
    img = Image(str(path), width=width, height=width * ih / iw)
    img.hAlign = "CENTER"
    return [img, P(caption, "caption")]


# ---------------------------------------------------------------- page decoration
def on_page(c, doc):
    if doc.page == 1:
        c.saveState()
        c.setFillColor(NAVY)
        c.rect(0, H - 9 * mm, W, 9 * mm, stroke=0, fill=1)
        c.setFillColor(TEAL)
        c.rect(0, 0, W, 5 * mm, stroke=0, fill=1)
        c.restoreState()
        return
    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.5)
    c.line(MARGIN, H - 12 * mm, W - MARGIN, H - 12 * mm)
    c.setFont("Arial", 7.8)
    c.setFillColor(GREY)
    c.drawString(MARGIN, H - 10 * mm, "TestArena  |  Proof of Concept: end-to-end flow")
    c.drawRightString(W - MARGIN, H - 10 * mm, "Version Dec_O_15_A")
    c.line(MARGIN, 12 * mm, W - MARGIN, 12 * mm)
    c.drawString(MARGIN, 8 * mm, "24 December 2026")
    c.drawRightString(W - MARGIN, 8 * mm, f"Page {doc.page}")
    c.restoreState()


# ---------------------------------------------------------------- content
story = []

# Cover
story += [Spacer(1, 50 * mm),
          P("TestArena", "title"),
          Spacer(1, 4),
          P("Proof of Concept: the complete end-to-end flow", "subtitle"),
          Spacer(1, 10 * mm),
          P("An autonomous web-testing agent. Give it a website address (and, optionally, a test login). It opens "
            "the site in a real browser, explores it like a visitor, runs the right tests on each page, asks an AI "
            "for extra tests on page types it has not seen before, remembers what it learned, and writes a "
            "plain-English report with screenshots, BDD test cases and ready-to-run automation scripts."),
          Spacer(1, 14 * mm)]
story.append(table([
    ["Item", "Detail"],
    ["Product version", "Dec_O_15_A"],
    ["Document date", "24 December 2026"],
    ["Technology", "Python 3, Flask + waitress (web UI), Playwright (browser automation), optional LLM "
                   "(ChatGPT website, OpenAI-compatible API, or a command-line tool)"],
    ["Evidence in this document", "A real run against the public OrangeHRM demo site "
                                  "(run 20261221_220549_876a) and the project's automated test suite "
                                  "(114 tests, all passing)"],
], [45 * mm, CW - 45 * mm]))
story.append(PageBreak())

# Contents
story.append(P("Contents", "h1"))
toc = ["Executive summary", "Objectives and success criteria", "Architecture", "Flow A: Explore a website (autonomous run)",
       "Flow B: Run your own test cases or a Confluence page", "Flow C: The learning brain and AI recheck",
       "Flow D: Results, BDD test cases and automation scripts", "Built-in test catalogue", "Safety and security controls",
       "POC evidence: results", "How to run the POC demo", "Limitations, risks and next steps",
       "Appendix: API endpoints, files and settings"]
story += numbered(toc)
story.append(PageBreak())

# 1 Executive summary
story.append(P("1. Executive summary", "h1"))
story.append(P("<b>The problem.</b> Manual smoke and regression testing of web applications is slow and "
               "repetitive. Writing automation scripts takes skilled engineers and they break when the page changes. "
               "Test cases kept in Confluence or Excel are rarely turned into automated checks."))
story.append(P("<b>The solution.</b> TestArena is a single tool that covers the whole path from <i>\"here is a "
               "URL\"</i> to <i>\"here is a report, the BDD scenarios and the automation code\"</i>:"))
story += bullets([
    "<b>Explore mode:</b> crawls the site, works out what each page is (login, search, form, dashboard...), and "
    "runs the matching built-in tests: basic health, functional, security, links and images, edge cases.",
    "<b>Test-case mode:</b> reads your own test cases (Gherkin/BDD, Excel, CSV, plain text) or a Confluence page, "
    "follows each step in the browser and checks every expected result.",
    "<b>AI assistance with memory:</b> for page types it has never seen, it asks an AI for extra tests, stores the "
    "answer in its \"brain\", and reuses it, so a site with 20 similar screens costs one AI question, not 20.",
    "<b>Self-correcting:</b> when a remembered AI test fails, the AI rechecks it: either it is a real site bug "
    "(reported as such) or the test was wrong (corrected and re-run straight away).",
    "<b>Outputs:</b> an HTML/JSON report with screenshots, Gherkin feature files, and automation scripts in Python, "
    "Java, JavaScript/TypeScript and C# (Playwright).",
])
story.append(P("<b>What the POC demonstrates.</b> On the public OrangeHRM demo site the agent signed in, explored "
               "the login page and the dashboard, and ran 21 tests in one unattended run: <b>18 passed, 0 failed, "
               "2 skipped, 1 inconclusive</b>. Two AI test plans were reused from the brain with no new AI calls. "
               "The project's own suite of 114 automated tests passes, and the generated automation scripts were compiled and run against the live site.", "callout"))

# 2 Objectives
story.append(P("2. Objectives and success criteria", "h1"))
story.append(table([
    ["#", "Objective", "Success criterion", "Status"],
    ["1", "Test a site from just a URL", "Pages are found, classified and tested without a script", "Met"],
    ["2", "Handle sign-in", "Logs in with the given test account and continues testing behind the login", "Met"],
    ["3", "Run the user's own test cases", "Gherkin, Excel/CSV, plain text and Confluence are read and executed "
                                           "step by step, with each expected result checked", "Met"],
    ["4", "Use AI economically", "AI is asked once per kind of page; answers are reused across pages and sites", "Met"],
    ["5", "Reports a tester trusts", "Each result has a plain-English reason, a screenshot and who is likely at fault; "
                                     "nothing passes without a real check", "Met"],
    ["6", "Reusable automation", "BDD features and scripts in 4 languages generated from any finished run", "Met"],
    ["7", "Safe on real accounts", "No destructive clicks; at most one wrong-password try on the real account", "Met"],
], [8 * mm, 42 * mm, CW - 8 * mm - 42 * mm - 18 * mm, 18 * mm]))
story.append(PageBreak())

# 3 Architecture
story.append(P("3. Architecture", "h1"))
story.append(P("TestArena is a local Python web application. The user works in the browser at "
               "http://127.0.0.1:8899. Each run happens in a background thread with its own Playwright browser, "
               "and only one run happens at a time."))
story.append(architecture())
story.append(P("Figure 1: Layers of the application and the modules behind them", "caption"))
story.append(table([
    ["Module", "Role in the flow"],
    ["app.py", "Web server and REST API: validates input, starts and stops runs, serves live view, reports, export"],
    ["agent.py (AutonomousAgent)", "Orchestrator for Explore mode: page queue, test order, session keeping, AI recheck"],
    ["scripted.py (ScriptedRun)", "Orchestrator for test-case mode: prepares cases, runs steps, checks expected results"],
    ["page_inspector.py", "Reads every visible field, button, link, form and dropdown; computes flags and a layout fingerprint"],
    ["classifier/", "Names the page: challenge, register, login, password_reset, search, dashboard, form, content"],
    ["planner.py + test_packs/", "Picks built-in tests for the page type and chosen suites; fills in test data"],
    ["consultant.py + llm/", "Gets extra tests from the brain or the AI; asks the AI to recheck failed AI tests"],
    ["executor.py + healing/", "Runs each test in a fresh browser context; finds elements by label/placeholder/name with retries"],
    ["knowledge.py (Brain)", "Stores learned AI plans, per-test history, page layouts, recheck verdicts (data/brain/)"],
    ["testcases.py, ai_writer.py, confluence.py", "Parse and compile user test cases; AI writes/rewrites cases; fetch Confluence pages"],
    ["explain.py, reporting.py", "Plain-English reason and blame per result; write report.html and report.json"],
    ["export.py", "Turn a finished run into Gherkin features and Python/Java/JS/TS/C# Playwright scripts"],
    ["safety.py", "Deny-list for destructive actions and URLs; redaction of personal data before anything goes to an AI"],
], [52 * mm, CW - 52 * mm]))
story.append(PageBreak())

# 4 Flow A
story.append(P("4. Flow A: Explore a website (autonomous run)", "h1"))
story.append(P("Started from tab <b>1. Explore the website</b>. The figure shows what happens from the click on "
               "<i>Start</i> to the finished report. Amber boxes are where the AI may be involved."))
story.append(snake_flow([
    ("Enter URL & options", "URL, login, suites, max pages, AI, consent"),
    ("Validate & start run", "POST /api/run - one run at a time"),
    ("Launch browser", "Playwright; live video via screencast"),
    ("Open next page", "queue starts with the start URL"),
    ("Inspect page", "fields, buttons, links, forms, fingerprint"),
    ("Classify page", "login, search, form, dashboard..."),
    ("Plan built-in tests", "test packs x chosen suites"),
    ("!Add AI tests", "from brain, or ask the AI"),
    ("Execute each test", "fresh context, evidence, screenshot"),
    ("Explain result", "status, reason, likely blame"),
    ("!Recheck AI failures", "real bug or wrong test?"),
    ("Learn & queue links", "save brain; feature links first"),
], per_row=4))
story.append(P("Figure 2: Explore mode, step by step. Steps 4 to 12 repeat for every page until the page limit is "
               "reached, the queue is empty or Stop is pressed. Then the report is written.", "caption"))

story.append(P("Step-by-step detail", "h2"))
story.append(table([
    ["Step", "What happens", "Where"],
    ["1. Input", "User gives the URL, optional username/password, ticks the suites (Basic, Functional, Security, "
                 "Links and images, Edge cases), the page limit (1 to 200), the AI option, \"show browser\", "
                 "\"protect the account\" and the permission box.", "templates/index.html"],
    ["2. Start", "The URL must start with http(s)://, permission must be ticked, at least one suite must be chosen, "
                 "and no other run may be active. A run id such as 20261221_220549_876a is created and the agent "
                 "starts in a background thread.", "app.py /api/run"],
    ["3. Browser", "Bundled Chromium starts, falling back to the installed Chrome and then Edge. The browser is "
                   "streamed to the UI as live frames.", "browser_utils.py"],
    ["4. Crawl queue", "Pages are visited breadth-first, on the same host only. Links to login, forgot password, register, "
                       "search, contact and account pages jump the queue. Destructive links (logout, delete, pay...) "
                       "and files (pdf, images, office documents) are never queued.", "agent.py harvest()"],
    ["5. Inspect", "Every visible element is read with its label, placeholder and name. Flags such as has_search, "
                   "has_forgot_link and has_dropdowns, plus a layout fingerprint, are computed. A page with the same "
                   "layout as one already tested only has its links collected.", "page_inspector.py"],
    ["6. Classify", "A bot-protection page is reported as BLOCKED and nothing is tested on it. Otherwise the page is named "
                    "register / login / password_reset / search / dashboard / form / content.", "classifier/"],
    ["7. Plan", "The test packs for that page type are filtered by the chosen suites. The correct-login test (TC01) "
                "always runs first when credentials are given. A site-wide search box is tested only once.",
     "planner.py"],
    ["8. AI tests", "The consultant adds learned tests that fit this page. It asks the AI only when fewer than 3 fit "
                    "(see Flow C).", "consultant.py"],
    ["9. Execute", "Each test runs in a fresh browser context that shares the saved login state. Console errors, "
                   "network errors, dialogs and steps are recorded, and a screenshot is taken. Element lookups are "
                   "retried; submits never are.", "executor.py"],
    ["10. Explain", "Each result gets a status (PASS, FAIL, SKIPPED, SMOKE, INCONCLUSIVE, ERROR), a plain-English reason "
                    "and a likely owner (website, config/credentials, needs review, none).", "explain.py"],
    ["11. Recheck", "If a test from the brain or the AI failed, the AI decides whether it is a real site bug or a wrong "
                    "test, and a corrected test runs immediately.", "agent.py _recheck()"],
    ["12. Learn and continue", "Outcomes are saved to the brain. After a successful login the post-login page and "
                               "/dashboard, /account, /profile are queued. If the session expires, the agent signs in "
                               "again by itself.", "agent.py, knowledge.py"],
    ["End", "report.html, report.json and shots/ are written to data/runs/&lt;run_id&gt;/ and the UI shows the summary.",
     "reporting.py"],
], [24 * mm, CW - 24 * mm - 34 * mm, 34 * mm]))

story.append(P("How sign-in is judged", "h2"))
story.append(P("A login only counts as successful when <b>all</b> of these hold: the login form is gone, no error is "
               "shown, and either the address left the sign-in path or a logged-in marker is present (the marker can "
               "be set with TESTARENA_AUTH_MARKER). A negative login (wrong password, injection text and so on) that "
               "<i>does</i> get in is reported as a security FAIL. When the signals disagree, the result is "
               "INCONCLUSIVE rather than a guess."))
story.append(PageBreak())

# 5 Flow B
story.append(P("5. Flow B: Run your own test cases or a Confluence page", "h1"))
story.append(P("Started from tab <b>2. My test cases / Confluence page</b>. The bot follows the steps exactly as "
               "written, on the website at the top of the form, and checks each expected result."))
story.append(snake_flow([
    ("Provide test cases", "paste, upload .feature/.xlsx/.csv/.txt, or Confluence link"),
    ("Parse", "Gherkin, Outline + Examples, Background, classic TC format, table columns"),
    ("Preview (optional)", "\"Check how the bot reads them\" - every line"),
    ("Compile steps", "goto, click, fill, select, check, press, wait, login..."),
    ("!AI fills gaps", "writes cases from requirements; rewrites unclear steps"),
    ("Run each case", "fresh browser; risky clicks need permission"),
    ("Verify expected results", "text shown, URL, logged in, error, disabled..."),
    ("!Recheck AI-written cases", "real bug, or correct the case and re-run"),
], per_row=4))
story.append(P("Figure 3: Test-case mode. Results appear per case and per step with ticks and crosses.", "caption"))
story.append(table([
    ["Input", "How it is read"],
    ["BDD / Gherkin", "Feature, Background (run before every scenario), Scenario, Scenario Outline with Examples (one case "
                      "per row, e.g. SC02.1), tags such as @TC01 used as the test id. The last Then lines are the expected "
                      "result; a Then in the middle is checked at that point."],
    ["Classic format", "TC01: title / Steps: 1. ... / Expected: ..., pasted or as Excel/CSV with columns such as "
                       "Test Case ID, Title, Precondition, Steps, Expected Result."],
    ["Confluence page", "Fetched over the REST API (Cloud: e-mail + API token; Server/DC: personal access token). A test-case "
                        "table on the page is used as it is. Otherwise the chosen AI writes cases from the requirement "
                        "text, and they are kept in data/brain/testcase_ai/ so the same page is never sent twice."],
], [32 * mm, CW - 32 * mm]))
story.append(P("Example input", "h2"))
story.append(code("""Feature: Login
  Background:
    Given I am on the login page

  @TC01
  Scenario: Login with valid details
    When I enter valid username and password
    And I click "Login"
    Then I should be logged in
    And I should see "Dashboard\""""))
story.append(P("Rules that keep the results honest", "h2"))
story += bullets([
    "A step the bot does not understand is never guessed: the case is reported as <b>not run</b>, unless an AI is chosen, "
    "in which case the AI rewrites the step.",
    "An expected result too vague to check (\"the system behaves correctly\") is marked for a person to look at "
    "(INCONCLUSIVE), never as a pass.",
    "A missing button or field is reported together with what the page has instead, e.g. <i>What the page has: "
    "'Home', 'About', 'Sign in'</i>.",
    "Every screenshot carries a green or red bar saying what happened.",
    "<b>Run again - watch live</b> replays one case slowly on a large live screen, outlining each element in red "
    "before touching it, with the step list ticking along beside it.",
])
story.append(PageBreak())

# 6 Flow C
story.append(P("6. Flow C: The learning brain and AI recheck", "h1"))
story.append(P("The AI is used as a consultant, not as the test engine. Built-in tests always run. The AI only "
               "adds tests for kinds of pages, and its answers are remembered."))
story.append(brain_loop())
story.append(P("Figure 4: How the brain decides whether to ask the AI, and how it corrects itself", "caption"))
story += bullets([
    "<b>Asks once per kind of page.</b> Pages are grouped by what they offer (login, search, dropdowns, forms, forgot "
    "link...), not by small layout details.",
    "<b>Reuses what fits.</b> Only remembered tests whose button, link or field is actually on the page are run. The AI "
    "is asked again only when fewer than 3 fit, and new answers are <i>added</i>, never replacing what is known.",
    "<b>Shares across sites.</b> A new site's login page first borrows tests learned on other login pages.",
    "<b>Keeps what works.</b> Pass/fail/skip history is stored per test. Good tests rise to the top; tests whose element "
    "is never found are dropped after 3 tries.",
    "<b>Rechecks its own failures.</b> Real bug: the failure stays, marked <i>\"Rechecked by the AI: this looks like a "
    "REAL site problem\"</i>, and the verdict is remembered for 7 days. Wrong test: the corrected test runs at once and "
    "replaces the old one; with no fix, the old test is dropped. Test cases a user wrote are never changed.",
    "<b>Only verified checks pass.</b> An AI test that ran but had nothing specific to verify is reported as SMOKE, "
    "which is not counted as a pass.",
])
story.append(P("AI options", "h2"))
story.append(table([
    ["Option", "Set-up", "Notes"],
    ["ChatGPT website", "None: used as a logged-out visitor. Optional sign-in with scripts/chatgpt_login.py --test",
     "Pastes a short page summary, copies the answer, starts a fresh chat. Fragile if the site changes, and may conflict "
     "with OpenAI's terms. Use it for the demo only."],
    ["OpenAI-compatible API", "OPENAI_BASE_URL, OPENAI_API_KEY, OPENAI_MODEL",
     "Supported route. Works with OpenAI, Azure, LM Studio and Ollama."],
    ["Command-line tool", "TESTARENA_LLM_CMD=\"tool --prompt {prompt}\"", "No shell is used, so there is no injection risk."],
    ["Off", "Nothing", "Built-in tests run, and saved AI plans in the brain are still reused."],
], [34 * mm, 56 * mm, CW - 90 * mm]))
story.append(PageBreak())

# 7 Flow D
story.append(P("7. Flow D: Results, BDD test cases and automation scripts", "h1"))
story.append(P("While a run is going, the UI polls the run status every few seconds: counts per status, the last 60 "
               "log lines, the current URL and the live browser video. When the run ends, the results area gets "
               "two more tabs. Nothing is generated until the user clicks <b>Generate BDD test cases</b> or "
               "<b>Generate code</b> (one click builds both, from the saved report.json)."))
story.append(snake_flow([
    ("Run finishes", "report.json + report.html + shots/"),
    ("Generate", "GET /api/run/<id>/export"),
    ("BDD features", "one feature per kind of testing; id tags, last result"),
    ("Automation scripts", "Python, Java, JS/TS, C# with Playwright"),
], per_row=4, bh=48))
story.append(P("Figure 5: From a finished run to reusable assets", "caption"))
story.append(table([
    ["Language", "File", "How to run it"],
    ["Python (Playwright + pytest)", "test_testarena.py", "pip install pytest pytest-playwright; playwright install chromium; "
                                                         "pytest test_testarena.py --headed"],
    ["Java (Playwright + JUnit 5)", "TestArenaTest.java", "Maven: com.microsoft.playwright:playwright and junit-jupiter; mvn test"],
    ["JavaScript / TypeScript", "testarena.spec.js / .ts", "npm init playwright@latest; put the file in tests/; npx playwright test"],
    ["C# (Playwright + NUnit)", "TestArenaTests.cs", "dotnet add package Microsoft.Playwright.NUnit; dotnet test"],
], [44 * mm, 38 * mm, CW - 82 * mm]))
story += bullets([
    "Login tests read TEST_USERNAME and TEST_PASSWORD from the environment, so no password is written into a script.",
    "Fields are found by label, placeholder or name, the same way the bot finds them. The helpers sit at the top of the "
    "file, so a precise selector can be added in one place.",
    "A step the bot could not read becomes a <b>skipped</b> test with a note, never a test that passes without checking.",
])
story.append(P("Result statuses", "h2"))
story.append(table([
    ["Status", "Meaning"],
    ["PASS", "Ran and verified the expected outcome"],
    ["FAIL", "Ran and the outcome was wrong; the report says why and whose problem it likely is"],
    ["SKIPPED", "Not run: the element is missing, there are no credentials, or a safety rule applied"],
    ["SMOKE", "AI suggestion ran and the page kept working, but nothing specific was verified. Not counted as a pass."],
    ["INCONCLUSIVE", "The signals disagreed, so a person should look"],
    ["ERROR", "The bot itself failed"],
], [30 * mm, CW - 30 * mm]))
story.append(PageBreak())

# 8 Catalogue
story.append(P("8. Built-in test catalogue", "h1"))
story.append(P("Tests are picked by what is on each page, so a page with a search box and a contact form gets both. "
               "Ids in reports are prefixed with the page number, e.g. P1-TC01."))
story.append(table([
    ["Id", "Test", "Suite", "Page"],
    ["G01", "The page opens without a server error", "Basic", "every"],
    ["G02", "The page has a title", "Basic", "every"],
    ["G03", "No JavaScript errors while the page loads", "Basic", "every"],
    ["G04", "Links on this page are not broken", "Links and images", "every"],
    ["G05", "Images on this page load", "Links and images", "every"],
    ["D01", "Dropdowns open and an option can be chosen", "Functional", "with dropdowns"],
    ["TC01", "Login with the correct username and password (always first)", "Functional", "login"],
    ["TC02", "Login with a wrong password", "Functional", "login"],
    ["TC03", "Login with a username that does not exist", "Functional", "login"],
    ["TC04", "Login with a wrong username and a wrong password", "Functional", "login"],
    ["TC05 to TC07", "Username empty / password empty / whole form empty", "Functional", "login"],
    ["TC08", "Only spaces in both boxes", "Edge cases", "login"],
    ["TC09", "Very long username (1,000+ characters)", "Edge cases", "login"],
    ["TC10", "Script and SQL injection text", "Security", "login"],
    ["TC11", "The password is hidden while typing", "Security", "login"],
    ["TC12", "Pressing Enter submits the login form", "Edge cases", "login"],
    ["TC13", "The 'Forgot password' link opens the reset page", "Functional", "login with link"],
    ["SEC01", "The login page uses HTTPS", "Security", "login"],
    ["S01 / S02", "Search for a common word / with the box empty", "Functional", "search"],
    ["S03", "Search with special characters", "Security", "search"],
    ["S04", "Search with a very long text", "Edge cases", "search"],
    ["F01", "Submit the form with every field empty", "Functional", "form"],
    ["R01 / R02", "Password reset with empty / invalid email", "Functional", "password reset"],
    ["LLxx", "AI-suggested tests (from the brain or the AI)", "AI-suggested", "any kind"],
], [24 * mm, CW - 24 * mm - 32 * mm - 30 * mm, 32 * mm, 30 * mm]))

# 9 Safety
story.append(P("9. Safety and security controls", "h1"))
story.append(table([
    ["Risk", "Control"],
    ["Testing a site without permission", "A run cannot start until \"I own this site or have permission\" is ticked; the crawl "
                                          "stays on the same host"],
    ["Destructive actions", "Deny-list: never clicks or opens delete, pay, buy, book, checkout, cancel, unsubscribe or log out. "
                            "This applies to links, form buttons and AI suggestions. Risky steps a user wrote run only "
                            "with \"Allow risky steps\" ticked"],
    ["Locking the real account", "Protect-the-account mode (on by default): one wrong-password try at most with the real "
                                 "username; logins 3 seconds apart; login tests stop on a lock-out message"],
    ["Credential leakage", "Credentials and cookies are kept in memory only. They are masked (***) in reports and are never "
                           "written to the brain or to generated scripts"],
    ["Data sent to an AI", "Short page summaries only: no raw HTML, no passwords, no typed values. E-mails, long numbers "
                           "and tokens are redacted, and signed-in pages send even less"],
    ["Prompt injection", "The prompt tells the model that page text is data, not instructions; AI output passes the same "
                         "safety deny-list"],
    ["Shell injection", "The CLI transport uses no shell; the prompt is passed as one argument or on stdin"],
    ["Bot protection / CAPTCHA", "Detected and reported as BLOCKED; the bot never tries to get past it"],
    ["Password reset abuse", "Reset tests never submit a real e-mail address"],
], [42 * mm, CW - 42 * mm]))
story.append(PageBreak())

# 10 Evidence
story.append(P("10. POC evidence: results", "h1"))
story.append(P("<b>Run 20261221_220549_876a</b>: public OrangeHRM demo, start URL "
               "opensource-demo.orangehrmlive.com/web/index.php/auth/login. Suites: Basic checks, Main functional "
               "testing, Links and images. Test account given. AI option: off, so the brain reused 2 learned plans "
               "and made 0 AI calls. Two pages were tested: the login page (classified <i>login</i>, 17 tests) and "
               "the dashboard reached after sign-in (classified <i>search</i> because of its sidebar search box, "
               "4 tests)."))
STATUS_COLOR = {"PASS": GREEN, "FAIL": RED, "SKIPPED": GREY, "INCONCLUSIVE": AMBER}
res = [
    ("P1-TC01", "Login with the correct username and password", "PASS", "Logged in; left the sign-in page for /dashboard/index"),
    ("P1-G01", "The page opens without a server error", "PASS", "Opened normally (HTTP 200)"),
    ("P1-G02", "The page has a title", "PASS", "Title: 'OrangeHRM'"),
    ("P1-G03", "No JavaScript errors while the page loads", "PASS", "No script errors"),
    ("P1-G04", "Links on this page are not broken", "SKIPPED", "No links to check on this page"),
    ("P1-G05", "Images on this page load", "PASS", "All 3 images load"),
    ("P1-TC02", "Login with a wrong password", "PASS", "Refused; error \"Invalid credentials\" shown"),
    ("P1-TC03", "Login with a username that does not exist", "PASS", "Refused; error \"Invalid credentials\" shown"),
    ("P1-TC04", "Login with a wrong username and a wrong password", "INCONCLUSIVE",
     "Signals disagreed (form gone, no error), so it was flagged for a person"),
    ("P1-TC05", "Login with the username left empty", "PASS", "Refused; \"Required\" shown"),
    ("P1-TC06", "Login with the password left empty", "PASS", "Refused; \"Required\" shown"),
    ("P1-TC07", "Submit the login form completely empty", "PASS", "Refused; \"Required\" shown"),
    ("P1-TC13", "The 'Forgot password' link opens the reset page", "PASS", "Reset page /auth/requestPasswordResetCode opened"),
    ("P1-LL01", "Submit the login form with both fields empty (AI, from brain)", "PASS", "'Required' appeared on the page"),
    ("P1-LL02", "Enter a username (AI, from brain)", "PASS", "The field holds 'Admin'"),
    ("P1-LL03", "Enter a password (AI, from brain)", "PASS", "The field holds the typed value"),
    ("P1-LL04", "Open the OrangeHRM, Inc link (AI, from brain)", "PASS", "Address check passed (/auth/login)"),
    ("P2-G01", "The page opens without a server error", "PASS", "Opened normally (HTTP 200)"),
    ("P2-G02", "The page has a title", "PASS", "Title: 'OrangeHRM'"),
    ("P2-G03", "No JavaScript errors while the page loads", "PASS", "No script errors"),
    ("P2-G04", "Links on this page are not broken", "SKIPPED", "Stopped by the user before this test finished"),
]
rows = [["Id", "Test", "Result", "What the bot saw"]]
extra = []
for i, (tid, name, st, why) in enumerate(res, 1):
    rows.append([tid, name, f"<b>{st}</b>", why])
    extra.append(("TEXTCOLOR", (2, i), (2, i), STATUS_COLOR[st]))
t = table(rows, [18 * mm, 60 * mm, 27 * mm, CW - 105 * mm])
for i, (_, _, st, _) in enumerate(res, 1):
    t._cellvalues[i][2] = Paragraph(f'<font color="{STATUS_COLOR[st].hexval().replace("0x", "#")}"><b>{st}</b></font>',
                                    S["cell"])
story.append(t)
story.append(Spacer(1, 6))
story.append(table([
    ["Total", "Passed", "Failed", "Skipped", "Inconcl.", "AI calls", "Brain reuse", "Duration"],
    ["21", "18", "0", "2", "1", "0", "2 plans", "about 11 min"],
], [CW / 8] * 8, zebra=False))
story.append(P("Reading the result honestly", "h2"))
story += bullets([
    "<b>P1-TC04 INCONCLUSIVE</b> shows the judging rule working. The signals disagreed, so the bot asked for a person "
    "to look instead of guessing a pass. Its screenshot should be reviewed before the case is closed.",
    "<b>The two SKIPPED results are not defects.</b> The login page has no ordinary links to check, and the last "
    "dashboard test was cut short because Stop was pressed.",
    "The run was limited to 2 pages and stopped early. A full exploration of the site with all five suites is the "
    "natural next run.",
])
story.append(PageBreak())
story.append(P("Screenshots from the run", "h2"))
story += shot(RUN / "P1-TC02.png", CW * 0.78,
              "Figure 6: P1-TC02 (wrong password). The bot saw the form stay on screen and \"Invalid credentials\" "
              "appear: PASS")
story += shot(RUN / "P1-TC01.png", CW * 0.78,
              "Figure 7: P1-TC01 (correct login). The bot reached the dashboard, then went on to test pages "
              "behind the login")
story.append(P("Automated tests of the tool itself", "h2"))
story.append(P("<b>python -m pytest -q</b> gives <b>114 passed in 1.94 s</b> (run on 24 December 2026). The tests "
               "cover the BDD reader, the brain and learning, the page classifier, the CLI transport, AI answer "
               "parsing, the login judge, the planner, AI recheck, the safety rules, the suite selection, test-case "
               "parsing, export and the version string."))
story.append(P("Generated automation code", "h2"))
story.append(P("All 36 saved runs were exported. Every generated Python file compiles, every JavaScript file passes "
               "node --check, every TypeScript file passes tsc in strict mode, and every C# file builds against "
               "Microsoft.Playwright.NUnit with 0 errors and 0 warnings. Java was not compiled on this machine "
               "(no JDK installed). Run live against the OrangeHRM demo, the generated Python tests passed 21 of 21, "
               "and the generated JavaScript tests passed 20 of 21: the one failure passed when re-run on its own."))
story.append(PageBreak())

# 11 Demo
story.append(P("11. How to run the POC demo", "h1"))
story.append(P("About 15 minutes on a Windows laptop with Python 3.10 or later."))
story.append(P("Set-up (once)", "h2"))
story.append(code("""pip install -r requirements.txt
playwright install chromium        # if a proxy blocks this, set
                                   # $env:TESTARENA_BROWSER_CHANNEL="chrome"
python app.py                      # then open http://127.0.0.1:8899"""))
story.append(P("Demo script", "h2"))
story.append(table([
    ["#", "Do this", "Point out"],
    ["1", "Tab 1: paste https://opensource-demo.orangehrmlive.com/web/index.php/auth/login, enter the demo login shown "
          "on that page, tick all five suites, set max pages to 5, tick \"Show browser\" and the permission box, then Start.",
     "Only a URL and a login are needed; no script is written"],
    ["2", "Watch the live view and the log.", "Page type detected, tests planned, correct login first, brain reuse"],
    ["3", "Open the report when it finishes.", "Plain-English reasons, screenshots with status, likely blame"],
    ["4", "Click Generate BDD test cases, then Automation scripts; pick Python and download.",
     "Gherkin per suite; Playwright code reading credentials from the environment"],
    ["5", "Tab 2: paste the Gherkin example from section 5 and click Check how the bot reads them.",
     "Each line mapped to an action or a check before anything runs"],
    ["6", "Start the run, then click Run again - watch live on one case.", "Slow replay with each element outlined in red"],
    ["7", "(Optional) Choose an AI and run tab 1 on a new site; then open /brain.",
     "AI asked once per kind of page; learned tests and their history"],
], [8 * mm, 88 * mm, CW - 96 * mm]))

# 12 Limits
story.append(P("12. Limitations, risks and next steps", "h1"))
story.append(table([
    ["Limitation / risk", "Impact", "Mitigation / next step"],
    ["Multi-factor and CAPTCHA logins can't be automated", "Signed-in areas of such sites are not reached",
     "Use a QA test account without MFA, or allow the test machine's IP address"],
    ["Bot protection (Cloudflare, Vercel) blocks pages", "Pages are reported as BLOCKED", "A firewall bypass rule for the "
                                                                                       "test machine on the QA environment"],
    ["One run at a time", "No parallel runs per machine", "Queue runs; containerise to run several agents"],
    ["ChatGPT website automation", "Breaks when the page changes; may conflict with OpenAI terms",
     "Use the OpenAI-compatible API (or a local model) for anything beyond the demo"],
    ["Local web app without user accounts", "Not ready to share as a service", "Add authentication, store results "
                                                                               "centrally, and use a secrets vault"],
    ["Live view refreshes after each test in some modes", "Video is not continuous there", "Use the screencast stream "
                                                                                           "everywhere"],
], [50 * mm, 48 * mm, CW - 98 * mm]))
story.append(P("Recommended next steps", "h2"))
story += numbered([
    "Pilot on one internal QA application with a dedicated test account. Run all five suites with a page limit of "
    "25 to 50.",
    "Switch the AI to the OpenAI-compatible API (or an approved internal model) and measure AI calls per run as the "
    "brain fills up.",
    "Add the generated Python or Java scripts to CI (pytest or mvn test) and compare them with existing regression packs.",
    "Feed one real Confluence requirements page through tab 2, and review the AI-written cases with the business "
    "analysts.",
    "Decide on hosting (a shared VM or containers), access control and report retention for wider roll-out.",
])
story.append(PageBreak())

# Appendix
story.append(P("Appendix: API endpoints, files and settings", "h1"))
story.append(P("REST API (app.py)", "h2"))
story.append(table([
    ["Method & path", "Purpose"],
    ["GET /", "Main UI"],
    ["GET /brain", "What the brain has learned: plans, tests, history"],
    ["POST /api/run", "Start Explore mode (url, username, password, suites, max_pages, llm, show_browser, safe_account_mode, authorised)"],
    ["POST /api/cases/preview", "Show how test cases are read, without running them"],
    ["POST /api/cases/run", "Start test-case mode (pasted, uploaded or Confluence)"],
    ["POST /api/run/&lt;id&gt;/rerun", "Re-run one case slowly with the live video"],
    ["GET /api/run/&lt;id&gt;", "Status: state, counts, last 60 log lines, current URL"],
    ["GET /api/run/&lt;id&gt;/frame", "Latest browser frame for the live view"],
    ["POST /api/run/&lt;id&gt;/stop", "Stop: finish the current test and write the report"],
    ["GET /api/run/&lt;id&gt;/export", "BDD features and scripts in every language"],
    ["GET /runs/&lt;id&gt;/&lt;file&gt;", "Report files and screenshots"],
], [52 * mm, CW - 52 * mm]))
story.append(P("Files on disk", "h2"))
story.append(table([
    ["Path", "Contents"],
    ["data/runs/&lt;run_id&gt;/report.html", "Human-readable report"],
    ["data/runs/&lt;run_id&gt;/report.json", "meta, pages, results (with steps, signals, explanation, blame)"],
    ["data/runs/&lt;run_id&gt;/shots/", "One screenshot per test"],
    ["data/runs/&lt;run_id&gt;/cases.json", "Compiled test cases (tab 2), used by Run again"],
    ["data/brain/consultants/", "Learned AI test plans per kind of page (delete to forget)"],
    ["data/brain/testcase_ai/", "Test cases the AI wrote from Confluence pages"],
    ["data/profiles/chatgpt/", "Browser profile for the ChatGPT website option"],
], [62 * mm, CW - 62 * mm]))
story.append(P("Settings (environment variables)", "h2"))
story.append(table([
    ["Variable", "Default", "Purpose"],
    ["HOST / PORT", "127.0.0.1 / 8899", "Where the UI listens"],
    ["TESTARENA_BROWSER_CHANNEL", "(bundled)", "Force chrome or msedge"],
    ["TESTARENA_AUTH_MARKER", "(none)", "CSS selector that exists only when logged in"],
    ["TESTARENA_DATA", "./data", "Where runs and the brain are stored"],
    ["OPENAI_BASE_URL / _API_KEY / _MODEL", "(none)", "OpenAI-compatible AI"],
    ["TESTARENA_LLM_CMD", "(none)", "Command-line AI tool"],
    ["CONSULTANT_CACHE_SCOPE", "host", "Learned plans per site (host) or shared (global)"],
    ["CONSULTANT_CACHE_DAYS", "30", "How long learned plans are kept"],
    ["CHATGPT_TEMPORARY / _CHANNEL / _SELECTORS_FILE", "1 / - / -", "ChatGPT website options"],
    ["CONFLUENCE_TOKEN", "(none)", "Default Confluence token"],
], [66 * mm, 30 * mm, CW - 96 * mm]))

doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=18 * mm,
                        bottomMargin=17 * mm, title="TestArena - Proof of Concept: end-to-end flow",
                        author="TestArena team", subject="POC end-to-end flow, version Dec_O_15_A")
doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
print("written", OUT)

