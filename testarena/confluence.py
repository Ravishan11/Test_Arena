"""Read a Confluence page: its title, its text (the requirements) and any tables on it (often test cases).

Confluence Cloud: give your Atlassian e-mail + an API token (id.atlassian.com > Security > API tokens).
Confluence Server / Data Center: give a personal access token and leave the e-mail empty.
Public pages work with neither. The token is used for this run only and never written to disk."""
import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser


class ConfluenceError(RuntimeError):
    pass


def page_ref(url: str):
    """-> (api_base, page_id, space, title). Raises ConfluenceError for links it cannot use."""
    u = urllib.parse.urlparse((url or "").strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ConfluenceError("Enter the full Confluence page link, starting with https://")
    path = u.path
    q = urllib.parse.parse_qs(u.query)
    root = f"{u.scheme}://{u.netloc}"
    m = re.search(r"^(.*?)/spaces/[^/]+/pages/(?:edit-v2/|edit/)?(\d+)", path)
    if m:
        return root + m.group(1), m.group(2), "", ""
    if q.get("pageId"):
        prefix = re.sub(r"/pages/.*$", "", path)
        return root + prefix, q["pageId"][0], "", ""
    m = re.search(r"^(.*?)/display/([^/]+)/([^/?#]+)", path)
    if m:
        return root + m.group(1), "", urllib.parse.unquote(m.group(2)), urllib.parse.unquote_plus(m.group(3))
    if re.search(r"/x/[\w-]+$", path):
        raise ConfluenceError("Short /x/ links can't be read. Open the page and copy the full link from the "
                              "address bar (it contains /pages/<number>/).")
    raise ConfluenceError("This does not look like a Confluence page link (expected .../pages/<number>/... "
                          "or .../display/SPACE/Title).")


def _get(url: str, email: str, token: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "TestArena"})
    if token and email:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode())
    elif token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", errors="replace")
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ConfluenceError("Confluence refused access (HTTP %d). Check the e-mail and API token, and that "
                                  "this account can open the page." % e.code)
        if e.code == 404:
            raise ConfluenceError("Confluence says the page does not exist, or this account can't see it (HTTP 404).")
        raise ConfluenceError(f"Confluence answered HTTP {e.code}.")
    except urllib.error.URLError as e:
        raise ConfluenceError(f"Could not reach Confluence: {e.reason}")
    if "json" not in ctype:
        raise ConfluenceError("Confluence sent a web page instead of data - it probably wants you to sign in. "
                              "Add your e-mail and API token.")
    return json.loads(body)


def fetch_page(url: str, email: str = "", token: str = "") -> dict:
    """-> {"title", "html", "text", "tables"}"""
    base, pid, space, title = page_ref(url)
    if pid:
        data = _get(f"{base}/rest/api/content/{pid}?expand=body.storage,version", email, token)
    else:
        found = _get(f"{base}/rest/api/content?" + urllib.parse.urlencode(
            {"spaceKey": space, "title": title, "expand": "body.storage,version"}), email, token)
        if not found.get("results"):
            raise ConfluenceError(f"No page called '{title}' in space {space} (or no access to it).")
        data = found["results"][0]
    html = ((data.get("body") or {}).get("storage") or {}).get("value", "")
    text, tables = html_to_text(html)
    return {"title": data.get("title", ""), "html": html, "text": text, "tables": tables}


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.tables, self._row, self._cell, self._in_cell = [], [], None, [], 0
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        if tag == "table":
            self.tables.append([])
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._in_cell += 1
            self._cell = []
        elif tag in ("br", "p", "li") and self._in_cell:
            self._cell.append("\n")
        if tag == "li":
            self.out.append("\n- ")
        elif tag in ("h1", "h2", "h3", "h4"):
            self.out.append("\n## ")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        if tag in ("td", "th") and self._in_cell:
            self._in_cell -= 1
            if self._row is not None:
                self._row.append(re.sub(r"[ \t]+", " ", "".join(self._cell)).strip())
            self.out.append("\t")
        elif tag == "tr" and self._row is not None:
            if self.tables:
                self.tables[-1].append(self._row)
            self._row = None
            self.out.append("\n")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def unknown_decl(self, data):
        # Confluence keeps code blocks (often the Gherkin feature text) as <![CDATA[...]]>
        if data.startswith("CDATA["):
            self.handle_data("\n" + data[6:] + "\n")

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_cell:
            self._cell.append(data)
        self.out.append(data)


def html_to_text(html: str):
    p = _Text()
    p.feed(html or "")
    text = "".join(p.out)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, [t for t in p.tables if t]
