from testarena.consultant import parse_llm_json


def test_fenced_json_with_prose():
    text = 'Sure!\n```json\n[{"name": "Open the Forgot password link", "action": "click", "target": "Forgot password"}]\n```\nDone.'
    items, blocked = parse_llm_json(text)
    assert len(items) == 1 and items[0]["id"] == "LL01" and items[0]["action"] == "click"


def test_garbage_returns_nothing():
    assert parse_llm_json("no json here") == ([], 0)


def test_missing_names_dropped_and_ids_renumbered():
    items, _ = parse_llm_json('[{"id":"X9"},{"name":"A"},{"name":"B"}]')
    assert [i["id"] for i in items] == ["LL01", "LL02"]


def test_destructive_suggestions_blocked():
    items, blocked = parse_llm_json('[{"name":"Click Log out","action":"click","target":"Log out"},{"name":"Fine"}]')
    assert blocked == 1 and len(items) == 1


def test_unknown_action_and_check_fall_back():
    items, _ = parse_llm_json('[{"name":"A","action":"hack","check":{"type":"magic"}}]')
    assert items[0]["action"] == "observe" and items[0]["check"]["type"] == "stays_responsive"


def test_max_eight_items():
    items, _ = parse_llm_json("[" + ",".join('{"name":"n%d"}' % i for i in range(12)) + "]")
    assert len(items) == 8


def test_brackets_inside_strings():
    items, _ = parse_llm_json('[{"name":"Type [x] in the box"}]')
    assert items[0]["name"] == "Type [x] in the box"
