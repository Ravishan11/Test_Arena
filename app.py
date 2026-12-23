"""TestArena web UI. Run: python app.py, then open the address it prints."""
import os
import re
import threading
import time
import uuid

import json
from dataclasses import replace

from flask import Flask, Response, abort, jsonify, render_template, request, send_from_directory

from urllib.parse import urlparse

from testarena.agent import AutonomousAgent
from testarena.confluence import ConfluenceError, fetch_page
from testarena.export import export_run
from testarena.knowledge import Brain
from testarena.config import ROOT, RUNS_DIR, SUITES, RunOptions
from testarena.scripted import ScriptedRun
from testarena.testcases import cases_from_rows, compile_case, looks_gherkin, parse_file, parse_text
from testarena.version import VERSION, banner

app = Flask(__name__, template_folder=str(ROOT / "templates"))
_RUNS: dict = {}
_LOCK = threading.Lock()
LLM_CHOICES = {"none", "chatgpt_web", "openai_api", "cli"}
MAX_PAGES_LIMIT = 200


def _truthy(v) -> bool:
    return v is True or str(v).strip().lower() in ("1", "true", "on", "yes")


@app.get("/")
def index():
    return render_template("index.html", version=VERSION, suites=SUITES, max_pages_limit=MAX_PAGES_LIMIT)


@app.get("/brain")
def brain_page():
    b = Brain()
    plans = []
    for d in b.all_plans():
        d["host"] = urlparse(d.get("example_url") or "").netloc or "any site"
        d["updated"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(d.get("updated_at") or d.get("saved_at") or 0))
        plans.append(d)
    return render_template("brain.html", version=VERSION, plans=plans, pages=len(b.pages))


@app.post("/api/run")
def start_run():
    f = request.get_json(silent=True) or request.form
    url = (f.get("url") or "").strip()
    if not re.match(r"^https?://", url):
        return jsonify(error="Enter a full URL starting with http:// or https://"), 400
    if not _truthy(f.get("authorised")):
        return jsonify(error="Please confirm you own this site or have permission to test it."), 400
    try:
        max_pages = max(1, min(int(f.get("max_pages") or 25), MAX_PAGES_LIMIT))
    except (TypeError, ValueError):
        max_pages = 25
    raw = f.get("suites") if request.is_json else request.form.getlist("suites")
    if raw is None:
        suites = None                                  # old clients: choose by depth, as before
    else:
        suites = frozenset(s for s in (raw if isinstance(raw, list) else [raw])
                           if isinstance(s, str) and s in SUITES)
        if not suites:
            return jsonify(error="Choose at least one kind of test."), 400
    with _LOCK:
        if any(r.progress["state"] in ("starting", "running", "stopping") for r in _RUNS.values()):
            return jsonify(error="A run is already in progress."), 409
        run_id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:4]
        llm = f.get("llm") if isinstance(f.get("llm"), str) and f.get("llm") in LLM_CHOICES else "none"
        opts = RunOptions(start_url=url, username=(f.get("username") or "").strip(),
                          password=f.get("password") or "",
                          depth="extended" if f.get("depth") == "extended" else "main",
                          max_pages=max_pages, llm=llm, headless=not _truthy(f.get("show_browser")),
                          safe_account_mode=_truthy(f.get("safe_account_mode", True)), run_id=run_id,
                          suites=suites)
        agent = AutonomousAgent(opts)
        _RUNS[run_id] = agent
        threading.Thread(target=agent.run, daemon=True).start()
    return jsonify(run_id=run_id)


def _common(f):
    """URL, consent and the shared options of both tabs. -> (RunOptions without run_id, error)"""
    url = (f.get("url") or "").strip()
    if not re.match(r"^https?://", url):
        return None, "Enter a full URL starting with http:// or https://"
    if not _truthy(f.get("authorised")):
        return None, "Please confirm you own this site or have permission to test it."
    llm = f.get("llm") if isinstance(f.get("llm"), str) and f.get("llm") in LLM_CHOICES else "none"
    return RunOptions(start_url=url, username=(f.get("username") or "").strip(), password=f.get("password") or "",
                      llm=llm, headless=not _truthy(f.get("show_browser")),
                      safe_account_mode=_truthy(f.get("safe_account_mode", True))), ""


def _launch(make):
    """Start a run in the background; only one at a time. make(run_id) -> runner."""
    with _LOCK:
        if any(r.progress["state"] in ("starting", "running", "stopping") for r in _RUNS.values()):
            return jsonify(error="A run is already in progress - wait for it or press Stop."), 409
        run_id = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:4]
        runner = make(run_id)
        _RUNS[run_id] = runner
        threading.Thread(target=runner.run, daemon=True).start()
    return jsonify(run_id=run_id, cases=len(getattr(runner, "cases", []) or []))


def _read_cases(f, files):
    """-> (cases, requirement, source, error). From the 'test cases' or the 'Confluence page' choice."""
    if (f.get("source") or "cases") == "confluence":
        link = (f.get("confluence_url") or "").strip()
        pasted = (f.get("confluence_text") or "").strip()
        if link:
            try:
                page = fetch_page(link, (f.get("confluence_email") or "").strip(),
                                  (f.get("confluence_token") or "").strip() or os.getenv("CONFLUENCE_TOKEN", ""))
            except ConfluenceError as e:
                return None, None, "", str(e)
            title, text, tables = page["title"], page["text"], page["tables"]
        elif pasted:
            title, text, tables = "pasted requirement", pasted, []
        else:
            return None, None, "", "Give the Confluence page link (or paste the page text)."
        for t in tables:                                   # a test-case table on the page is used as it is
            cases = cases_from_rows(t)
            if cases:
                return cases, None, f"test cases from Confluence '{title}'", ""
        cases = parse_text(text) if (re.search(r"\b(steps?)\s*[:\-]", text, re.I) or looks_gherkin(text)) else []
        if cases:
            return cases, None, f"test cases from Confluence '{title}'", ""
        if len(text) < 30:
            return None, None, "", "The Confluence page has almost no text to test from."
        return [], {"title": title, "text": text}, f"requirements from Confluence '{title}'", ""
    up = files.get("file") if files else None
    if up and up.filename:
        cases = parse_file(up.filename, up.read())
        src = f"test cases from {up.filename}"
    else:
        cases = parse_text(f.get("cases_text") or "")
        src = "your test cases"
    if not cases:
        return None, None, "", ("No test cases found. Paste BDD scenarios (Scenario: / Given / When / Then), or "
                                "'TC01: title / Steps: 1. ... / Expected: ...', or upload a .feature, CSV or Excel file.")
    return cases, None, src, ""


@app.post("/api/cases/preview")
def cases_preview():
    """Show how the bot reads the test cases, before running anything."""
    f = request.form if request.form else (request.get_json(silent=True) or {})
    cases, req, src, err = _read_cases(f, request.files)
    if err:
        return jsonify(error=err), 400
    if req is not None:
        return jsonify(requirement=req["title"], chars=len(req["text"]), cases=[],
                       note="No test-case table on this page: an AI will write test cases from its text when you start.")
    out = []
    for c in map(compile_case, cases):
        out.append({"id": c["id"], "title": c["title"],
                    "steps": [{"text": a["text"], "do": a["do"]} for a in c["actions"]],
                    "checks": [{"text": a["text"], "do": a["do"]} for a in c["checks"]],
                    "unclear": len(c["not_understood"])})
    return jsonify(source=src, cases=out)


@app.post("/api/cases/run")
def start_cases_run():
    f = request.form if request.form else (request.get_json(silent=True) or {})
    opts, err = _common(f)
    if err:
        return jsonify(error=err), 400
    cases, req, src, err = _read_cases(f, request.files)
    if err:
        return jsonify(error=err), 400
    if req is not None and opts.llm == "none":
        return jsonify(error="This Confluence page has requirements but no test-case table. Choose an AI under "
                             "'Ask an AI' so it can write the test cases from it."), 400
    risky = _truthy(f.get("allow_risky"))
    return _launch(lambda rid: ScriptedRun(replace(opts, run_id=rid), cases, source=src, allow_risky=risky,
                                           requirement=req))


@app.post("/api/run/<run_id>/rerun")
def rerun_case(run_id):
    """Run ONE test case again, slowly, with the live video - to see where it goes wrong."""
    if not re.fullmatch(r"[\w\-]+", run_id):
        abort(404)
    f = request.get_json(silent=True) or {}
    try:
        cases = json.loads((RUNS_DIR / run_id / "cases.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return jsonify(error="That run's test cases are not on disk any more."), 404
    case = next((c for c in cases if c["id"] == f.get("case_id")), None)
    if case is None:
        return jsonify(error="No such test case in that run."), 404
    parent = _RUNS.get(run_id)
    if parent is not None:
        opts = parent.opts
    else:
        try:
            meta = json.loads((RUNS_DIR / run_id / "report.json").read_text(encoding="utf-8"))["meta"]
        except (OSError, ValueError, KeyError):
            return jsonify(error="That run's details are not on disk any more."), 404
        opts = RunOptions(start_url=meta["start_url"], llm="none")
    # credentials typed in the form now win (after a restart the old ones are gone: never stored on disk)
    if (f.get("username") or "").strip():
        opts = replace(opts, username=f["username"].strip(), password=f.get("password") or "")
    opts = replace(opts, headless=not _truthy(f.get("show_browser")), llm="none")
    risky = bool(getattr(parent, "allow_risky", False))
    return _launch(lambda rid: ScriptedRun(replace(opts, run_id=rid), [case], source=f"re-run of {case['id']}",
                                           watch=True, allow_risky=risky, parent=run_id))


@app.get("/api/run/<run_id>/frame")
def run_frame(run_id):
    """Latest picture of the test browser (the live view polls this)."""
    r = _RUNS.get(run_id)
    frame = getattr(r, "frame", None) if r else None
    if frame:
        return Response(frame, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})
    if re.fullmatch(r"[\w\-]+", run_id) and (RUNS_DIR / run_id / "live.png").exists():
        return send_from_directory(RUNS_DIR / run_id, "live.png", max_age=0)
    abort(404)


@app.get("/api/run/<run_id>")
def run_status(run_id):
    agent = _RUNS.get(run_id) or abort(404)
    p = dict(agent.progress)
    p["log"] = p["log"][-60:]
    p["frame_seq"] = getattr(agent, "frame_seq", 0)
    return jsonify(p)


@app.post("/api/run/<run_id>/stop")
def stop_run(run_id):
    (_RUNS.get(run_id) or abort(404)).stop()
    return jsonify(ok=True)


@app.get("/api/run/<run_id>/export")
def run_export(run_id):
    """BDD features (one per kind of testing) and automation scripts in every language, for a finished run."""
    if not re.fullmatch(r"[\w\-]+", run_id):
        abort(404)
    if not (RUNS_DIR / run_id / "report.json").exists():
        return jsonify(error="That run has no report yet - wait for it to finish."), 404
    try:
        return jsonify(export_run(RUNS_DIR / run_id))
    except (OSError, ValueError, KeyError) as e:
        return jsonify(error=f"Could not build the scripts for that run: {e}"), 500


@app.get("/runs/<run_id>/<path:fname>")
def run_file(run_id, fname):
    if not re.fullmatch(r"[\w\-]+", run_id):
        abort(404)
    return send_from_directory(RUNS_DIR / run_id, fname, max_age=0)


def main():
    host, port = os.getenv("HOST", "127.0.0.1"), int(os.getenv("PORT", "8899"))
    print(f"{banner()}  ->  http://{host}:{port}")
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=8)
    except ImportError:
        app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
