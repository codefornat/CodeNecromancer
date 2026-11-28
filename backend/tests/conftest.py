import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> TestClient:
    """FastAPI TestClient fixture. Uses httpx transport internally."""
    with TestClient(app) as c:
        yield c
