"""Module 4 - Test Packs: checklists written by people, not by the LLM.

Packs are chosen by the FEATURES found on a page, not only by its single page type: a search page
that also has a contact form gets both the search and the form tests.
"""
from . import forms, generic, search, sign_in


def packs_for(page_type: str, flags: dict) -> list:
    out = list(generic.cases(flags))
    if page_type == "login":
        out += sign_in.cases(flags)
    if flags.get("has_search"):
        out += search.cases()
    if page_type in ("register", "form") or (flags.get("has_data_form")
                                             and page_type not in ("login", "password_reset")):
        out += forms.form_cases()
    if page_type == "password_reset":
        out += forms.reset_cases()
    return out
