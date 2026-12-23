import json
import time

from testarena import config
from testarena.knowledge import Brain


def test_plan_roundtrip_and_no_empty_cache(tmp_path):
    b = Brain(root=tmp_path)
    b.save_consultant_plan("empty", [], {})
    assert b.get_consultant_plan("empty") is None
    b.save_consultant_plan("sig1", [{"id": "LL01", "name": "x"}], {"page_type": "login"})
    assert b.get_consultant_plan("sig1")["items"][0]["name"] == "x"


def test_plan_expires(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSULTANT_CACHE_DAYS", 30)
    b = Brain(root=tmp_path)
    b.save_consultant_plan("old", [{"id": "LL01", "name": "x"}], {})
    p = tmp_path / "consultants" / "old.json"
    data = json.loads(p.read_text())
    data["saved_at"] = time.time() - 31 * 86400
    p.write_text(json.dumps(data))
    assert b.get_consultant_plan("old") is None


def test_plans_that_never_fit_lose_confidence(tmp_path):
    b = Brain(root=tmp_path)
    b.save_consultant_plan("s", [{"id": "LL01", "name": "x"}], {})
    for _ in range(5):
        b.update_consultant_confidence("s", passed=0, failed=0, smoke=0, total=3)   # all skipped
    assert b.get_consultant_plan("s") is None
