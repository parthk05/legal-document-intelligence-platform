"""An in-memory ObjectStore for unit tests: no network, no Docker."""

from legal_document_intelligence_platform.storage.base import (
    ObjectNotFoundError,
    validate_key,
    validate_prefix,
)


class InMemoryObjectStore:
    def __init__(self) -> None:
        self._objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        validate_key(key)
        self._objects[key] = data

    def get(self, key: str) -> bytes:
        validate_key(key)
        try:
            return self._objects[key]
        except KeyError:
            raise ObjectNotFoundError(key) from None

    def presigned_url(self, key: str, expires_seconds: int = 300) -> str:
        validate_key(key)
        return f"memory://{key}?expires_in={expires_seconds}"

    def delete_prefix(self, prefix: str) -> int:
        validate_prefix(prefix)
        doomed = [key for key in self._objects if key.startswith(prefix)]
        for key in doomed:
            del self._objects[key]
        return len(doomed)
