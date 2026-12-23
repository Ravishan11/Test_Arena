from testarena.executor import judge_login


def sig(**kw):
    base = dict(form_present=False, error_visible=False, validation_blocked=False, path_left=False, auth_marker=False)
    base.update(kw)
    return base


def test_valid_login_leaves_signin_page():
    assert judge_login(True, sig(path_left=True))[0] == "PASS"


def test_redirect_uri_query_change_is_not_a_login():
    # V0.6.0 regression: same sign-in path with ?redirect-uri=... and the form still there
    assert judge_login(True, sig(form_present=True))[0] == "FAIL"


def test_spa_login_with_logout_marker():
    assert judge_login(True, sig(auth_marker=True))[0] == "PASS"


def test_form_gone_without_evidence_is_inconclusive():
    assert judge_login(True, sig())[0] == "INCONCLUSIVE"


def test_negative_with_error_passes():
    assert judge_login(False, sig(form_present=True, error_visible=True))[0] == "PASS"


def test_negative_blocked_by_browser_passes():
    assert judge_login(False, sig(form_present=True, validation_blocked=True))[0] == "PASS"


def test_negative_accepted_is_a_security_fail():
    status, reason = judge_login(False, sig(auth_marker=True))
    assert status == "FAIL" and "ACCEPTED" in reason


def test_reason_names_the_signals():
    assert "left sign-in page" in judge_login(True, sig(form_present=True))[1]
