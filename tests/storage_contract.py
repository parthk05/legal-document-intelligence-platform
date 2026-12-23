"""Behaviour every ObjectStore must have. Subclass, provide a `store` fixture, and the
tests below run against that implementation. The in-memory fake and the real S3 store
share them, so the fake cannot quietly drift from the real thing."""

import pytest

from legal_document_intelligence_platform.storage.base import ObjectNotFoundError, ObjectStore


class StoreContract:
    """Not collected by pytest itself (the name does not start with `Test`)."""

    @pytest.fixture
    def store(self) -> ObjectStore:
        raise NotImplementedError

    @pytest.fixture
    def folder(self) -> str:
        """A folder for this test alone, so tests never see each other's objects."""
        import uuid

        return f"contract-{uuid.uuid4().hex[:8]}"

    def test_round_trip(self, store: ObjectStore, folder: str) -> None:
        store.put(f"{folder}/a.bin", b"\x00hello\xff", content_type="application/octet-stream")
        assert store.get(f"{folder}/a.bin") == b"\x00hello\xff"

    def test_put_replaces(self, store: ObjectStore, folder: str) -> None:
        store.put(f"{folder}/a", b"one")
        store.put(f"{folder}/a", b"two")
        assert store.get(f"{folder}/a") == b"two"

    def test_empty_object(self, store: ObjectStore, folder: str) -> None:
        store.put(f"{folder}/empty", b"")
        assert store.get(f"{folder}/empty") == b""

    def test_missing_key_raises(self, store: ObjectStore, folder: str) -> None:
        with pytest.raises(ObjectNotFoundError):
            store.get(f"{folder}/nope")

    def test_delete_prefix_removes_only_that_folder(self, store: ObjectStore, folder: str) -> None:
        store.put(f"{folder}/m1/doc/original.pdf", b"1")
        store.put(f"{folder}/m1/doc/pages/1.png", b"2")
        store.put(f"{folder}/m10/doc/original.pdf", b"3")  # starts with "m1" but is not in m1/
        store.put(f"{folder}/m2/doc/original.pdf", b"4")

        assert store.delete_prefix(f"{folder}/m1/") == 2

        with pytest.raises(ObjectNotFoundError):
            store.get(f"{folder}/m1/doc/original.pdf")
        assert store.get(f"{folder}/m10/doc/original.pdf") == b"3"
        assert store.get(f"{folder}/m2/doc/original.pdf") == b"4"

    def test_delete_prefix_of_nothing_is_zero(self, store: ObjectStore, folder: str) -> None:
        assert store.delete_prefix(f"{folder}/nothing/") == 0

    @pytest.mark.parametrize("prefix", ["", "/", "a/b", "a/../", "../"])
    def test_delete_prefix_refuses_dangerous_prefixes(
        self, store: ObjectStore, prefix: str
    ) -> None:
        """An empty prefix would wipe the bucket; 'a/b' without a slash would hit 'a/bc'."""
        with pytest.raises(ValueError, match="prefix|key"):
            store.delete_prefix(prefix)

    @pytest.mark.parametrize("key", ["", "/abs", "a/../b", "../b", "a//b", "a/"])
    def test_invalid_keys_are_refused(self, store: ObjectStore, key: str) -> None:
        with pytest.raises(ValueError, match="invalid object key"):
            store.put(key, b"x")
        with pytest.raises(ValueError, match="invalid object key"):
            store.get(key)
        with pytest.raises(ValueError, match="invalid object key"):
            store.presigned_url(key)

    def test_presigned_url_names_the_key(self, store: ObjectStore, folder: str) -> None:
        store.put(f"{folder}/a.png", b"x")
        assert f"{folder}/a.png" in store.presigned_url(f"{folder}/a.png", expires_seconds=60)
