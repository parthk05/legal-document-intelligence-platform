import pytest
from fastapi.testclient import TestClient

from legal_document_intelligence_platform.api.main import create_app

pytestmark = pytest.mark.integration


def test_health_reaches_real_postgres_redis_and_storage() -> None:
    with TestClient(create_app()) as client:  # `with` runs startup, which creates the bucket
        r = client.get("/health")
    assert r.status_code == 200, r.text
    assert {k: v["ok"] for k, v in r.json()["checks"].items()} == {
        "database": True,
        "redis": True,
        "storage": True,
    }
