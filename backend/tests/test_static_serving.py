"""Same-origin SPA serving (register_frontend)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import app as real_app
from app.main import register_frontend
from app.routers import health


@pytest.fixture()
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><div id=root>SPA</div>")
    (d / "assets" / "index-abc.js").write_text("console.log(1)")
    (d / "assets" / "index-abc.css").write_text("body{}")
    (d / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (tmp_path / "secret.txt").write_text("TOP-SECRET")
    return d


@pytest.fixture()
def client(dist):
    test_app = FastAPI()
    test_app.include_router(health.router, prefix="/api")
    register_frontend(test_app, dist)
    return TestClient(test_app)


class TestSpaServing:
    @pytest.mark.parametrize("path", ["/", "/workshop", "/dashboard/x"])
    def test_routes_return_index(self, client, path):
        r = client.get(path)
        assert r.status_code == 200
        assert "SPA" in r.text
        assert "text/html" in r.headers["content-type"]

    def test_assets_have_content_types(self, client):
        js = client.get("/assets/index-abc.js")
        assert js.status_code == 200 and "javascript" in js.headers["content-type"]
        assert "immutable" in js.headers["cache-control"]
        css = client.get("/assets/index-abc.css")
        assert "text/css" in css.headers["content-type"]
        assert client.get("/favicon.svg").status_code == 200

    def test_missing_asset_is_404_not_index(self, client):
        assert client.get("/assets/missing.js").status_code == 404


class TestApiNotShadowed:
    def test_health_still_json(self, client):
        r = client.get("/api/health")
        assert r.status_code == 200 and r.json()["status"]

    @pytest.mark.parametrize("path", ["/api/x", "/api", "/api/x/y"])
    def test_unknown_api_is_json_404(self, client, path):
        r = client.get(path)
        assert r.status_code == 404
        assert "application/json" in r.headers["content-type"]
        assert "SPA" not in r.text


class TestTraversal:
    @pytest.mark.parametrize(
        "path",
        [
            "/..%2f..%2fetc/passwd",
            "/assets/../../x",
            "/..%2fsecret.txt",
            "/assets/..%2f..%2fsecret.txt",
            "/%2e%2e/secret.txt",
            "/..%5csecret.txt",
            "/assets/%00",
        ],
    )
    def test_never_leaks(self, client, path):
        r = client.get(path)
        assert "TOP-SECRET" not in r.text
        assert "root:" not in r.text
        assert r.status_code in (200, 404)
        if r.status_code == 200:
            assert "SPA" in r.text


class TestAbsent:
    def test_real_app_without_dist_unchanged(self):
        # Default dist path /app/frontend/dist does not exist outside the container.
        r = TestClient(real_app).get("/workshop")
        assert r.status_code == 404
        assert "SPA" not in r.text
