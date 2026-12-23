"""Sign-in pack: login cases in plain English. TC01 always runs first (see planner)."""


def _c(code, name, expected, mode, depth, suite, user=None, pw=None):
    data = {"mode": mode}
    if user is not None:
        data["user"] = user
    if pw is not None:
        data["pw"] = pw
    return {"code": code, "name": name, "expected": expected, "kind": "login", "depth": depth,
            "suite": suite, "data": data}


def _check(code, name, expected, depth, suite, check):
    return {"code": code, "name": name, "expected": expected, "kind": "check", "depth": depth,
            "suite": suite, "data": {"check": check}}


REFUSED = "Shows an error and stays on the login page"


def cases(flags: dict | None = None) -> list:
    flags = flags or {}
    out = [
        _c("TC01", "Login with the correct username and password", "Logs in and leaves the login page",
           "valid", "main", "functional", "{valid_user}", "{valid_pw}"),
        _c("TC02", "Login with a wrong password", REFUSED, "negative", "main", "functional",
           "{valid_user_or_fake}", "{wrong_pw}"),
        _c("TC03", "Login with a username that does not exist", REFUSED, "negative", "main", "functional",
           "{fake_user}", "{valid_pw_or_wrong}"),
        _c("TC04", "Login with a wrong username and a wrong password", REFUSED, "negative", "main", "functional",
           "{fake_user}", "{wrong_pw2}"),
        _c("TC05", "Login with the username left empty", "Is not accepted and asks for the username",
           "negative", "main", "functional", "", "{wrong_pw}"),
        _c("TC06", "Login with the password left empty", "Is not accepted and asks for the password",
           "negative", "main", "functional", "{valid_user_safe}", ""),
        _c("TC07", "Submit the login form completely empty", "Is not accepted and shows what is missing",
           "negative", "main", "functional", "", ""),
        _c("TC08", "Login with only spaces in both boxes", REFUSED, "negative", "extended", "edge", "   ", "   "),
        _c("TC09", "Login with a very long username", "Is refused without breaking the page",
           "negative", "extended", "edge", "a" * 1000 + "@example.com", "{wrong_pw}"),
        _c("TC10", "Login with special characters (script and SQL injection text)",
           "Is refused safely; no pop-up or error page appears",
           "negative", "extended", "security", "<script>alert(1)</script>'\"--", "' OR '1'='1"),
        _c("TC11", "The password is hidden while typing", "Typed characters show as dots", "mask", "main", "security"),
        _c("TC12", "Pressing Enter submits the login form", "The form is sent and an error is shown",
           "enter", "extended", "edge", "{fake_user}", "{wrong_pw}"),
        _check("SEC01", "The login page uses a secure (HTTPS) address", "The address starts with https://",
               "extended", "security", "https"),
    ]
    if flags.get("has_forgot_link"):
        out.append(_check("TC13", "The 'Forgot password' link opens the reset page",
                          "A page asking for your email or username opens", "main", "functional", "forgot_link"))
    return out
