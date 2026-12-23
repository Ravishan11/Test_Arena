"""Module 11 - Reporter: report.json, report.html and the one-line summary."""
import html
import json
from collections import Counter
from pathlib import Path

from .explain import BLAME_LABELS
from .models import ERROR, FAIL, INCONCLUSIVE, PASS, SKIPPED, SMOKE

COLORS = {PASS: "#1a7f37", FAIL: "#cf222e", SKIPPED: "#6e7781", SMOKE: "#bf8700",
          INCONCLUSIVE: "#8250df", ERROR: "#82071e"}


def summary_line(n_pages: int, results: list, head: str = "") -> str:
    c = Counter(r.status for r in results)
    parts = [f"{c[PASS]} passed", f"{c[FAIL]} failed", f"{c[SKIPPED]} skipped"]
    if c[SMOKE]:
        parts.append(f"{c[SMOKE]} not verified")
    if c[INCONCLUSIVE]:
        parts.append(f"{c[INCONCLUSIVE]} inconclusive")
    if c[ERROR]:
        parts.append(f"{c[ERROR]} bot errors")
    return (head or f"Autonomous: {n_pages} pages") + " | " + ", ".join(parts)


def _rel(path, run_dir: Path):
    if not path:
        return None
    try:
        return Path(path).relative_to(run_dir).as_posix()
    except ValueError:
        return None


def write_reports(run_dir, meta: dict, results: list, pages: list, head: str = "") -> str:
    run_dir = Path(run_dir)
    summary = summary_line(len([p for p in pages if p.get("cases")]), results, head)
    blocked = sum(1 for p in pages if p.get("type") == "challenge")
    if blocked:
        summary += f" | {blocked} page(s) BLOCKED by the site's bot protection - not tested"
    (run_dir / "report.json").write_text(json.dumps(
        {"meta": meta, "summary": summary, "pages": pages, "results": [r.to_dict() for r in results]},
        indent=2, ensure_ascii=False), encoding="utf-8")

    e = html.escape
    rows = []
    for r in results:
        img = _rel(r.screenshot, run_dir)
        steps = "".join(f"<li>{e(s)}</li>" for s in r.steps)
        rows.append(
            f"<tr><td>{e(r.case.id)}</td><td>{e(r.case.name)}<div class=sub>Expected: {e(r.case.expected)}</div></td>"
            f"<td><b style='color:{COLORS.get(r.status, '#000')}'>{e(r.status)}</b></td>"
            f"<td>{e(r.explanation)}<div class=sub>{e(BLAME_LABELS.get(r.blame, ''))}</div>"
            f"<details><summary>Details</summary><p>{e(r.actual)}</p><ol>{steps}</ol></details></td>"
            f"<td>{f'<a href={chr(34)}{e(img)}{chr(34)} target=_blank>view</a>' if img else ''}</td></tr>")
    page_rows = "".join(f"<li>{e(p['url'])} - {e(p.get('type', ''))} ({p.get('cases', 0)} cases"
                        f"{', AI plan from ' + e(p['consultant']) if p.get('consultant') not in (None, 'none') else ''})</li>"
                        for p in pages)
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>TestArena report {e(meta.get('run_id', ''))}</title>
<style>body{{font-family:system-ui,Segoe UI,sans-serif;margin:24px;color:#1f2328}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #d0d7de;padding:8px;vertical-align:top;text-align:left}}.sub{{color:#57606a;font-size:12px;margin-top:4px}}
h1{{margin-bottom:4px}}</style></head><body>
<h1>TestArena report</h1><div class=sub>Version {e(meta.get('version', ''))} - {e(meta.get('start_url', ''))} - {e(meta.get('finished', ''))}</div>
<div class=sub>Tests chosen: {e(', '.join(meta.get('suites') or []))}</div>
<h2>{e(summary)}</h2><h3>Pages</h3><ul>{page_rows}</ul>
<table><tr><th>ID</th><th>Test</th><th>Result</th><th>What it means</th><th>Screenshot</th></tr>{''.join(rows)}</table>
</body></html>"""
    (run_dir / "report.html").write_text(doc, encoding="utf-8")
    return summary
