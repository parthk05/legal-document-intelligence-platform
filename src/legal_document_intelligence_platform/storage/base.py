"""The storage contract. Pipeline code depends on this, never on boto3 or a vendor."""

from typing import Protocol


class ObjectNotFoundError(Exception):
    """The key does not exist."""


def validate_key(key: str) -> None:
    """Reject keys that are empty, absolute or climb out with `..`.

    Keys are built from ids (see keys.py), never from user-supplied file names. This is a
    second line of defence, not the first.
    """
    parts = key.split("/")
    if not key or key.startswith("/") or ".." in parts or "" in parts:
        raise ValueError(f"invalid object key: {key!r}")


def validate_prefix(prefix: str) -> None:
    """A prefix to delete must end in '/', or deleting 'a/b' would also remove 'a/bc'."""
    if not prefix.endswith("/") or prefix == "/":
        raise ValueError(f"prefix must be a folder ending in '/': {prefix!r}")
    validate_key(prefix.rstrip("/"))


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        """Store `data` under `key`, replacing anything already there."""
        ...

    def get(self, key: str) -> bytes:
        """Return the bytes. Raises ObjectNotFoundError if the key does not exist."""
        ...

    def presigned_url(self, key: str, expires_seconds: int = 300) -> str:
        """A temporary link a browser can open without credentials."""
        ...

    def delete_prefix(self, prefix: str) -> int:
        """Delete every object whose key starts with `prefix` (a folder ending in '/').

        Returns how many were deleted. Used when a matter or document is removed.
        """
        ...
