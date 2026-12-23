from testarena.safety import clean_for_prompt, is_destructive, is_destructive_url


def test_destructive_words():
    for t in ["Log out", "Sign out", "Delete account", "Buy now", "Book now", "Checkout"]:
        assert is_destructive(t), t
    for t in ["Login", "Sign in", "Search", "Forgot password"]:
        assert not is_destructive(t), t


def test_destructive_urls():
    assert is_destructive_url("https://x.com/account/logout")
    assert not is_destructive_url("https://x.com/login")


def test_prompt_cleaning_redacts_personal_data():
    out = clean_for_prompt("Hi john.doe@mail.com your card 4111 1111 1111 1111", 200)
    assert "[email]" in out and "4111" not in out
