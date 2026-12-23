"""Module 7 - Brain: plain JSON memory under data/brain/ that gets better every run."""
import json
import os
import threading
import time
from collections import Counter
from pathlib import Path

from . import config


MAX_PLAN_ITEMS = 40


def item_key(it: dict) -> str:
    """Two AI tests are the same if they do the same thing to the same element and check the same way."""
    chk = it.get("check") or {}
    return "|".join(str(x).strip().lower() for x in (it.get("action", ""), it.get("target", ""),
                                                      chk.get("type", ""), chk.get("value", "")))


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except ValueError:
        try:
            path.replace(path.with_suffix(".corrupt.json"))
        except OSError:
            pass
        return default


def _save(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)   # atomic: a crash never leaves a half-written file


class Brain:
    def __init__(self, root=None):
        self.root = Path(root or config.BRAIN_DIR)
        self.cons_dir = self.root / "consultants"
        self.cons_dir.mkdir(parents=True, exist_ok=True)
        self.pages_path = self.root / "pages.json"
        self.domains_path = self.root / "domains.json"
        self.pages = _load(self.pages_path, {})
        self.domains = _load(self.domains_path, {})
        self._lock = threading.Lock()

    # ----- pages ---------------------------------------------------------------
    def recall_page(self, fp: str) -> dict:
        return self.pages.get(fp, {})

    def preferred_locator(self, fp: str, field: str):
        return self.pages.get(fp, {}).get("locators", {}).get(field)

    def remember_locator(self, fp: str, field: str, strategy: str):
        """Only called after a VERIFIED pass, so a wrong element is never cached."""
        with self._lock:
            self.pages.setdefault(fp, {}).setdefault("locators", {})[field] = strategy

    def record_page(self, fp: str, url: str, page_type: str, results: list):
        counts = Counter(r.status for r in results)
        with self._lock:
            rec = self.pages.setdefault(fp, {})
            rec.update({"url": url, "page_type": page_type, "runs": rec.get("runs", 0) + 1,
                        "last_seen": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "last_result": dict(counts), "last_plan": [r.case.name for r in results][:40]})
            worked, failed = rec.setdefault("worked", {}), rec.setdefault("failed", {})
            for r in results:
                code = r.case.id.split("-", 1)[-1]
                if r.status == "PASS":
                    worked[code] = worked.get(code, 0) + 1
                elif r.status == "FAIL":
                    failed[code] = failed.get(code, 0) + 1

    def record_domain(self, host: str, page_type: str, error_phrases: list):
        with self._lock:
            d = self.domains.setdefault(host, {"page_types": [], "error_phrases": []})
            if page_type not in d["page_types"]:
                d["page_types"].append(page_type)
            for p in error_phrases:
                if p and p not in d["error_phrases"]:
                    d["error_phrases"].append(p[:120])
            d["error_phrases"] = d["error_phrases"][-50:]

    # ----- consultant plans ----------------------------------------------------
    def _plan_path(self, sig: str) -> Path:
        return self.cons_dir / f"{sig}.json"

    def get_consultant_plan(self, sig: str):
        data = _load(self._plan_path(sig), None)
        if not data or not data.get("items"):
            return None
        if (time.time() - data.get("saved_at", 0)) / 86400 > config.CONSULTANT_CACHE_DAYS:
            return None
        if data.get("confidence", 0.6) < config.CONSULTANT_MIN_CONFIDENCE:
            return None
        return data

    def save_consultant_plan(self, sig: str, items: list, meta: dict):
        if not items:
            return   # never cache an empty or failed answer
        _save(self._plan_path(sig), {"signature": sig, "items": items, "saved_at": time.time(),
                                     "confidence": 0.6, "runs": 0, **meta})

    def merge_consultant_plan(self, sig: str, items: list, meta: dict) -> list:
        """ADD new items to what the brain already knows for this kind of page (never throw knowledge
        away). Items already known (same action, target and check) are kept with their history."""
        if not items:
            return []
        data = _load(self._plan_path(sig), None) or {}
        if (time.time() - data.get("saved_at", 0)) / 86400 > config.CONSULTANT_CACHE_DAYS:
            data = {}                                     # too old: start again
        known = data.get("items", [])
        keys = {item_key(it) for it in known}
        added = [dict(it) for it in items if item_key(it) not in keys]
        merged = (known + added)[:MAX_PLAN_ITEMS]
        for n, it in enumerate(merged, 1):
            it["id"] = f"LL{n:02d}"
        _save(self._plan_path(sig), {**data, "signature": sig, "items": merged,
                                     "saved_at": data.get("saved_at", time.time()), "updated_at": time.time(),
                                     "confidence": max(data.get("confidence", 0.6), 0.6),
                                     "runs": data.get("runs", 0), **meta})
        return added

    def plans_for_type(self, page_type: str, exclude: str = "") -> list:
        """Plans learned for the same kind of page on OTHER sites (to borrow from)."""
        out = []
        for p in self.cons_dir.glob("*.json"):
            if p.stem == exclude:
                continue
            data = _load(p, None)
            if data and data.get("page_type") == page_type and data.get("items") and \
                    data.get("confidence", 0.6) >= config.CONSULTANT_MIN_CONFIDENCE:
                out.append(data)
        return sorted(out, key=lambda d: -d.get("confidence", 0))

    def record_item_results(self, sig: str, outcomes: list):
        """Per-test learning: outcomes is [(item, status)]. Tests that work move to the front; tests whose
        element was never found on any page are dropped after a few tries."""
        p = self._plan_path(sig)
        data = _load(p, None)
        if not data or not outcomes:
            return
        by_key = {item_key(it): it for it in data.get("items", [])}
        for item, status in outcomes:
            it = by_key.get(item_key(item))
            if it is None:
                continue
            st = it.setdefault("stats", {})
            st[status] = st.get(status, 0) + 1
        keep = [it for it in data["items"]
                if not (it.get("stats", {}).get("SKIPPED", 0) >= 3
                        and not it["stats"].get("PASS") and not it["stats"].get("FAIL"))]
        keep.sort(key=lambda it: -(it.get("stats", {}).get("PASS", 0) + it.get("stats", {}).get("FAIL", 0)))
        for n, it in enumerate(keep, 1):
            it["id"] = f"LL{n:02d}"
        data["items"] = keep
        _save(p, data)

    def replace_item(self, sig: str, old: dict, new: dict | None, why: str = "") -> bool:
        """The AI rechecked a remembered test and said it was wrong: swap in its fix (or drop it)."""
        p = self._plan_path(sig)
        data = _load(p, None)
        if not data:
            return False
        items = data.get("items", [])
        k = item_key(old)
        idx = next((i for i, it in enumerate(items) if item_key(it) == k), None)
        if idx is None:
            return False
        if new is not None and item_key(new) not in {item_key(it) for it in items}:
            items[idx] = {**{x: v for x, v in new.items() if x != "stats"},
                          "fixed_from": old.get("name", ""), "fixed_why": why[:200], "fixed_at": time.time()}
        else:
            items.pop(idx)
        for n, it in enumerate(items, 1):
            it["id"] = f"LL{n:02d}"
        data["items"], data["updated_at"] = items, time.time()
        _save(p, data)
        return True

    def note_recheck(self, sig: str, item: dict, verdict: str, reason: str, failure: str):
        """Remember the AI's verdict on a failed remembered test, so the same failure isn't asked twice."""
        p = self._plan_path(sig)
        data = _load(p, None)
        if not data:
            return
        for it in data.get("items", []):
            if item_key(it) == item_key(item):
                it["recheck"] = {"verdict": verdict, "reason": reason[:300], "failure": failure[:200], "at": time.time()}
        _save(p, data)

    def recheck_of(self, sig: str, item: dict):
        data = _load(self._plan_path(sig), None) or {}
        for it in data.get("items", []):
            if item_key(it) == item_key(item):
                return it.get("recheck")
        return None

    def summary(self, host: str = "") -> dict:
        plans = [d for d in (_load(p, None) for p in self.cons_dir.glob("*.json")) if d and d.get("items")]
        return {"plans": len(plans), "tests": sum(len(d["items"]) for d in plans),
                "site_plans": sum(1 for d in plans if host and host in (d.get("example_url") or "")),
                "site_pages": sum(1 for r in self.pages.values() if host and host in (r.get("url") or ""))}

    def all_plans(self) -> list:
        plans = [d for d in (_load(p, None) for p in self.cons_dir.glob("*.json")) if d and d.get("items")]
        return sorted(plans, key=lambda d: -d.get("updated_at", d.get("saved_at", 0)))

    def update_consultant_confidence(self, sig: str, passed: int, failed: int, smoke: int, total: int):
        """A plan is 'useful' when its items could run and be verified. A FAIL still counts as
        useful (it may have found a real bug); SKIPPED items mean the plan doesn't fit the page."""
        if total <= 0:
            return
        p = self._plan_path(sig)
        data = _load(p, None)
        if not data:
            return
        useful = (passed + failed + 0.5 * smoke) / total
        data["confidence"] = round(0.7 * data.get("confidence", 0.6) + 0.3 * useful, 3)
        data["runs"] = data.get("runs", 0) + 1
        data["last_used"] = time.time()
        _save(p, data)

    def save(self):
        with self._lock:
            _save(self.pages_path, self.pages)
            _save(self.domains_path, self.domains)
