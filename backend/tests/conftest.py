import fastapi.testclient
import pytest
from starlette.testclient import TestClient as _BaseTestClient

from app.main import app

_STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}


class CsrfTestClient(_BaseTestClient):
    """TestClient that obtains a session via GET /api/session and sends the CSRF headers.

    CSRF enforcement is never bypassed: state-changing requests carry a real
    session cookie, X-CSRF-Token and X-Requested-With. Explicit X-CSRF-Token
    headers set by a test are respected.
    """

    def request(self, method, url, *args, **kwargs):
        if method.upper() in _STATE_CHANGING:
            headers = dict(kwargs.get("headers") or {})
            lowered = {k.lower() for k in headers}
            if "x-csrf-token" not in lowered:
                token = super().request("GET", "/api/session").json()["csrf_token"]
                headers["X-CSRF-Token"] = token
                if "x-requested-with" not in lowered:
                    headers["X-Requested-With"] = "XMLHttpRequest"
                kwargs["headers"] = headers
        return super().request(method, url, *args, **kwargs)


# Test modules do `from fastapi.testclient import TestClient`; conftest is imported
# first, so they receive the CSRF-aware client without any per-test change.
fastapi.testclient.TestClient = CsrfTestClient
TestClient = CsrfTestClient


@pytest.fixture
def client() -> TestClient:
    """FastAPI TestClient fixture. Uses httpx transport internally."""
    with TestClient(app) as c:
        yield c
