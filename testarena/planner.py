"""Module 5 - Planner: turns pack templates (and LLM items) into concrete test cases."""
import random
import string

from .config import RunOptions
from .models import TestCase
from .page_inspector import PageInfo
from .test_packs import packs_for

WRONG_PW = "Wrong_Pass_93!"
WRONG_PW2 = "Another_Wrong_71?"


def _fake_user() -> str:
    tail = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
    return f"ta.nouser.{tail}@example.com"


def _resolve(value, subs: dict):
    if isinstance(value, str) and value.startswith("{") and value.endswith("}") and value[1:-1] in subs:
        return subs[value[1:-1]]
    return value


def build(info: PageInfo, page_type: str, opts: RunOptions, page_index: int) -> list:
    fake = _fake_user()
    valid_or_fake = opts.username or fake
    subs = {
        "valid_user": opts.username, "valid_pw": opts.password,
        "valid_user_or_fake": valid_or_fake,
        # Safe mode: only TC02 uses the real username with a wrong password -> one failed attempt at most.
        "valid_user_safe": fake if opts.safe_account_mode else valid_or_fake,
        "fake_user": fake, "wrong_pw": WRONG_PW, "wrong_pw2": WRONG_PW2,
        "valid_pw_or_wrong": opts.password or WRONG_PW2,
    }
    cases = []
    for t in packs_for(page_type, info.flags):
        if opts.suites is not None:
            # The correct login always runs when credentials are given: it unlocks the signed-in pages.
            if t["suite"] not in opts.suites and not (t["code"] == "TC01" and opts.username and opts.password):
                continue
        elif opts.depth == "main" and t["depth"] != "main":
            continue
        data = {k: _resolve(v, subs) for k, v in t["data"].items()}
        if opts.username and data.get("user") == opts.username:
            data["real_user"] = True    # masked in the report: the real username is a credential too
        if t["code"] == "TC01" and not (opts.username and opts.password):
            data["skip_reason"] = "No valid username and password were given, so the correct-login test was not tried."
        cases.append(TestCase(id=f"P{page_index}-{t['code']}", name=t["name"], expected=t["expected"],
                              kind=t["kind"], page_url=info.url, page_type=page_type,
                              depth=t["depth"], data=data))
    # Correct login first: if later negative tries lock the account, the main check has already run.
    cases.sort(key=lambda c: 0 if c.id.endswith("-TC01") else 1)
    return cases


def consultant_cases(items: list, info: PageInfo, page_type: str, page_index: int, signature: str) -> list:
    return [TestCase(id=f"P{page_index}-{it['id']}", name=it["name"], expected=it["expected"],
                     kind="consultant", page_url=info.url, page_type=page_type, source="consultant",
                     data={"item": it, "signature": signature}) for it in items]
