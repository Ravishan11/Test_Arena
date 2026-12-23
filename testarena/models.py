from dataclasses import asdict, dataclass, field
from typing import Optional

PASS, FAIL, SKIPPED, SMOKE, INCONCLUSIVE, ERROR = (
    "PASS", "FAIL", "SKIPPED", "SMOKE", "INCONCLUSIVE", "ERROR")
STATUSES = (PASS, FAIL, SKIPPED, SMOKE, INCONCLUSIVE, ERROR)
_SECRET_KEYS = {"pw", "password"}


@dataclass
class TestCase:
    __test__ = False  # stop pytest trying to collect this class
    id: str
    name: str
    expected: str
    kind: str                 # login | search | check | consultant
    page_url: str
    page_type: str
    depth: str = "main"
    source: str = "pack"      # pack | consultant
    data: dict = field(default_factory=dict)

    def public(self) -> dict:
        d = asdict(self)
        secret = _SECRET_KEYS | ({"user"} if self.data.get("real_user") else set())
        d["data"] = {k: ("***" if k in secret and v else v) for k, v in self.data.items()}
        return d


@dataclass
class TestResult:
    __test__ = False
    case: TestCase
    status: str
    actual: str = ""
    steps: list = field(default_factory=list)
    screenshot: Optional[str] = None
    duration_s: float = 0.0
    signals: dict = field(default_factory=dict)
    explanation: str = ""
    blame: str = ""

    def to_dict(self) -> dict:
        return {
            "case": self.case.public(), "status": self.status, "actual": self.actual,
            "steps": self.steps, "screenshot": self.screenshot, "duration_s": self.duration_s,
            "signals": self.signals, "explanation": self.explanation, "blame": self.blame,
        }
