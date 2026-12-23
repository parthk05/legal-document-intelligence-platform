"""Needs `docker compose up -d s3`. Run with: uv run pytest -m integration"""

import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from legal_document_intelligence_platform.core.config import Settings
from legal_document_intelligence_platform.storage.base import ObjectStore
from legal_document_intelligence_platform.storage.s3 import S3ObjectStore
from storage_contract import StoreContract

pytestmark = pytest.mark.integration


def remove_bucket(store: S3ObjectStore) -> None:
    client: Any = store._client  # noqa: SLF001  (test cleanup only)
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=store._bucket):  # noqa: SLF001
        for item in page.get("Contents", []):
            client.delete_object(Bucket=store._bucket, Key=item["Key"])  # noqa: SLF001
    client.delete_bucket(Bucket=store._bucket)  # noqa: SLF001


@pytest.fixture(scope="module")
def s3_store() -> Iterator[S3ObjectStore]:
    """A real store on a bucket created for this test run and removed afterwards."""
    settings = Settings(s3_bucket=f"ldip-test-{uuid.uuid4().hex[:8]}")  # type: ignore[call-arg]
    store = S3ObjectStore.from_settings(settings)
    store.ensure_bucket()
    yield store
    remove_bucket(store)


class TestS3Store(StoreContract):
    @pytest.fixture
    def store(self, s3_store: S3ObjectStore) -> ObjectStore:
        return s3_store


def test_ensure_bucket_can_run_twice(s3_store: S3ObjectStore) -> None:
    s3_store.ensure_bucket()
    s3_store.ensure_bucket()


def test_presigned_url_downloads_without_credentials(s3_store: S3ObjectStore) -> None:
    s3_store.put("links/hello.txt", b"hello", content_type="text/plain")
    response = httpx.get(s3_store.presigned_url("links/hello.txt", expires_seconds=60))
    assert response.status_code == 200
    assert response.content == b"hello"
    assert response.headers["content-type"].startswith("text/plain")


def test_unsigned_request_is_refused(s3_store: S3ObjectStore) -> None:
    url = s3_store.presigned_url("links/hello.txt").split("?")[0]
    assert httpx.get(url).status_code in (401, 403)


def test_delete_prefix_handles_more_objects_than_one_batch(s3_store: S3ObjectStore) -> None:
    """Batch size 1000 is the S3 limit; a small batch size exercises the same loop quickly."""
    small = S3ObjectStore(s3_store._client, s3_store._bucket, delete_batch_size=3)  # noqa: SLF001
    for n in range(8):
        small.put(f"batches/{n}.txt", b"x")
    assert small.delete_prefix("batches/") == 8
    assert small.delete_prefix("batches/") == 0
