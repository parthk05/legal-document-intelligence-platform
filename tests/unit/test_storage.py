import uuid
from typing import Any

import pytest

from legal_document_intelligence_platform.storage import keys
from legal_document_intelligence_platform.storage.base import ObjectStore
from legal_document_intelligence_platform.storage.memory import InMemoryObjectStore
from legal_document_intelligence_platform.storage.s3 import S3ObjectStore, _client
from storage_contract import StoreContract


class TestInMemoryStore(StoreContract):
    @pytest.fixture
    def store(self) -> ObjectStore:
        return InMemoryObjectStore()


TENANT, MATTER, DOCUMENT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def test_keys_nest_tenant_then_matter_then_document() -> None:
    original = keys.original_key(TENANT, MATTER, DOCUMENT, ".pdf")
    assert original == f"{TENANT}/{MATTER}/{DOCUMENT}/original.pdf"
    page = keys.page_image_key(TENANT, MATTER, DOCUMENT, 3)
    assert page == f"{TENANT}/{MATTER}/{DOCUMENT}/pages/3.png"
    assert keys.page_image_key(TENANT, MATTER, DOCUMENT, 3, preview=True).endswith("3.preview.png")
    # Deleting a matter, or one document, is a prefix delete.
    assert original.startswith(keys.document_prefix(TENANT, MATTER, DOCUMENT))
    assert keys.document_prefix(TENANT, MATTER, DOCUMENT).startswith(
        keys.matter_prefix(TENANT, MATTER)
    )


@pytest.mark.parametrize(
    "extension", ["pdf", ".PDF", "../x", ".pdf/../x", "", ".", ".toolongextension"]
)
def test_keys_refuse_unsafe_extensions(extension: str) -> None:
    with pytest.raises(ValueError, match="invalid extension"):
        keys.original_key(TENANT, MATTER, DOCUMENT, extension)


def test_presigned_url_uses_the_public_address_when_given() -> None:
    """Signing needs no network, so this runs without a server."""
    internal = _client("http://s3:9000", "key", "secret")
    public = _client("http://localhost:9100", "key", "secret")
    store: Any = S3ObjectStore(internal, "documents", signing_client=public)

    url = store.presigned_url("t/m/d/original.pdf", expires_seconds=60)

    assert url.startswith("http://localhost:9100/documents/t/m/d/original.pdf?")
    assert "X-Amz-Expires=60" in url
    assert "secret" not in url
