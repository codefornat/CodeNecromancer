import os

import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.fixture(autouse=True)
def _clean_necromancer_env(monkeypatch):
    for name in [n for n in os.environ if n.upper().startswith("NECROMANCER_")]:
        monkeypatch.delenv(name, raising=False)


def test_defaults():
    s = Settings(_env_file=None)
    assert s.deployment_mode == "local"
    assert s.session_secret is None
    assert s.effective_workspace_ttl_seconds is None


def test_invalid_deployment_mode_rejected(monkeypatch):
    monkeypatch.setenv("NECROMANCER_DEPLOYMENT_MODE", "staging")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_public_mode_ttl_and_secret_masked(monkeypatch):
    monkeypatch.setenv("NECROMANCER_DEPLOYMENT_MODE", "public")
    monkeypatch.setenv("NECROMANCER_SESSION_SECRET", "x" * 40)
    s = Settings(_env_file=None)
    assert s.effective_workspace_ttl_seconds == 86_400
    assert "x" * 40 not in repr(s)
