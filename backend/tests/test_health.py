import time

import pytest
from fastapi.testclient import TestClient

from app.main import app


# ---------------------------------------------------------------------------
# TestClient fixture with a test-only route for the exception handler test
# ---------------------------------------------------------------------------

def _make_client_with_error_route() -> TestClient:
    """
    Returns a TestClient with a test-only route that raises a bare RuntimeError.
    This route is added to the app solely for testing the global exception handler.
    It is NOT part of production code.

    raise_server_exceptions=False prevents the TestClient (httpx transport) from
    re-raising the exception after Starlette's ServerErrorMiddleware catches it,
    so the HTTP 500 response returned by the global exception handler is received
    normally by the test.
    """
    # Add the test route to the shared app instance.
    # FastAPI routes are mutable, so we can add during test setup.
    @app.get("/test-error-route")
    async def _raise_error():
        raise RuntimeError("test-only error")

    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# Health endpoint — example-based tests
# ---------------------------------------------------------------------------

class TestHealthEndpoint:
    def test_returns_200(self, client: TestClient) -> None:
        response = client.get("/api/health")
        assert response.status_code == 200

    def test_response_body(self, client: TestClient) -> None:
        response = client.get("/api/health")
        body = response.json()
        assert body["status"] == "ok"
        assert "version" in body
        assert isinstance(body["version"], str)
        assert len(body["version"]) > 0

    def test_response_time_under_500ms(self, client: TestClient) -> None:
        start = time.perf_counter()
        client.get("/api/health")
        elapsed = time.perf_counter() - start
        assert elapsed < 0.5, f"Response took {elapsed:.3f}s (expected < 0.5s)"

    def test_csp_header_present(self, client: TestClient) -> None:
        response = client.get("/api/health")
        assert "content-security-policy" in response.headers

    def test_x_content_type_options(self, client: TestClient) -> None:
        assert client.get("/api/health").headers.get("x-content-type-options") == "nosniff"

    def test_x_frame_options(self, client: TestClient) -> None:
        assert client.get("/api/health").headers.get("x-frame-options") == "DENY"


# ---------------------------------------------------------------------------
# Global exception handler — test-only route
# ---------------------------------------------------------------------------

class TestGlobalExceptionHandler:
    def test_unhandled_exception_returns_500(self) -> None:
        """
        Verifies the global exception handler returns HTTP 500 with an error field
        when a non-HTTPException is raised. Uses a test-only route registered in
        this test module; production code is not modified.
        """
        client = _make_client_with_error_route()
        response = client.get("/test-error-route")
        assert response.status_code == 500
        body = response.json()
        assert "error" in body
        assert len(body["error"]) > 0

    def test_404_not_caught_by_global_handler(self, client: TestClient) -> None:
        """
        Verifies that HTTPException (404) is NOT caught by the global exception
        handler — it should pass through FastAPI's built-in handler.
        """
        response = client.get("/nonexistent-route")
        assert response.status_code == 404
