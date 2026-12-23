def form_cases() -> list:
    return [{"code": "F01", "name": "Submit the form with every field empty",
             "expected": "The form is not accepted and shows what is missing",
             "kind": "check", "depth": "main", "suite": "functional", "data": {"check": "empty_submit"}}]


def reset_cases() -> list:
    # Never submits a real address, so no reset emails are ever sent.
    return [
        {"code": "R01", "name": "Ask for a password reset with the email left empty",
         "expected": "Shows an error and sends nothing", "kind": "check", "depth": "main", "suite": "functional",
         "data": {"check": "reset_validation", "value": ""}},
        {"code": "R02", "name": "Ask for a password reset with an invalid email",
         "expected": "Shows an error and sends nothing", "kind": "check", "depth": "main", "suite": "functional",
         "data": {"check": "reset_validation", "value": "not-an-email"}},
    ]
