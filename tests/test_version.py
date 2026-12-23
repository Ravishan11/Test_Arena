from testarena.version import VERSION, banner


def test_version():
    assert VERSION == "Dec_O_15_A"
    assert banner().endswith("Dec_O_15_A")
