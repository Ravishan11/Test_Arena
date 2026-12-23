def _c(code, name, expected, depth, suite, **data):
    return {"code": code, "name": name, "expected": expected, "kind": "search", "depth": depth,
            "suite": suite, "data": data}


def cases() -> list:
    return [
        _c("S01", "Search for a common word", "Shows results or a clear 'no results' message",
           "main", "functional", term="test", expect_change=True),
        _c("S02", "Search with the box left empty", "The page does not break", "main", "functional", term=""),
        _c("S03", "Search with special characters", "The page does not break and no pop-up appears",
           "extended", "security", term="<>\"'%;()&+"),
        _c("S04", "Search with a very long text", "The page does not break", "extended", "edge", term="a" * 500),
    ]
