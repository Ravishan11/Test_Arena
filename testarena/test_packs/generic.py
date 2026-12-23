def _c(code, name, expected, depth, check, suite):
    return {"code": code, "name": name, "expected": expected, "kind": "check", "depth": depth,
            "suite": suite, "data": {"check": check}}


def cases(flags: dict) -> list:
    out = [
        _c("G01", "The page opens without a server error", "The page loads normally", "main", "status", "basic"),
        _c("G02", "The page has a title", "A title shows in the browser tab", "main", "title", "basic"),
        _c("G03", "No JavaScript errors while the page loads", "No script errors", "main", "js_errors", "basic"),
        _c("G04", "Links on this page are not broken", "Every link opens a real page", "extended", "links", "links"),
        _c("G05", "Images on this page load", "No broken images", "extended", "images", "links"),
    ]
    if flags.get("has_dropdowns"):
        out.append(_c("D01", "Dropdowns open and an option can be chosen",
                      "The chosen option stays selected", "main", "dropdowns", "functional"))
    return out
