from fastapi.testclient import TestClient

from legal_document_intelligence_platform.api.main import create_app
from legal_document_intelligence_platform.core.config import Settings


def _client(checks: dict) -> TestClient:  # type: ignore[type-arg]
    return TestClient(create_app(Settings(), checks), raise_server_exceptions=False)


def _ok() -> None:
    return None


def _down() -> None:
    raise ConnectionError("postgres://user:secret@host/db refused")


def test_health_ok_when_every_check_passes() -> None:
    r = _client({"database": _ok, "redis": _ok}).get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert set(r.json()["checks"]) == {"database", "redis"}


def test_health_degraded_names_the_broken_service_without_leaking_the_error() -> None:
    r = _client({"database": _down, "redis": _ok}).get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"]["ok"] is False
    assert body["checks"]["redis"]["ok"] is True
    assert "secret" not in r.text


def test_request_id_is_generated_and_a_good_one_is_kept() -> None:
    client = _client({"x": _ok})
    assert len(client.get("/health").headers["X-Request-ID"]) == 32
    assert (
        client.get("/health", headers={"X-Request-ID": "abc-12345678"}).headers["X-Request-ID"]
        == "abc-12345678"
    )


def test_bad_request_id_is_replaced() -> None:
    r = _client({"x": _ok}).get("/health", headers={"X-Request-ID": "<script>alert(1)"})
    assert r.headers["X-Request-ID"] != "<script>alert(1)"


def test_unhandled_error_returns_json_with_request_id_only() -> None:
    app = create_app(Settings(), {})

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("password=hunter2")

    r = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert r.status_code == 500
    assert r.json()["error"] == "internal_error"
    assert r.json()["request_id"] == r.headers["X-Request-ID"]
    assert "hunter2" not in r.text


def test_cors_allows_the_vite_dev_server_only() -> None:
    client = _client({"x": _ok})
    ok = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = client.get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers
