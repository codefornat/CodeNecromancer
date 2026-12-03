"""Example test source; CodeNecromancer does not run these tests."""
from app_pkg.service import label


def test_known_label():
    """Describe the intended label behavior."""
    assert label(1) == "one"
