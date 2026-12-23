"""ObjectStore on the S3 API: RustFS locally (D-024), any S3-compatible service later."""

from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from legal_document_intelligence_platform.core.config import Settings
from legal_document_intelligence_platform.storage.base import (
    ObjectNotFoundError,
    validate_key,
    validate_prefix,
)

_MISSING_CODES = {"NoSuchKey", "404", "NotFound"}


def _client(endpoint_url: str, access_key: str, secret_key: str) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="us-east-1",
        # Path style (host/bucket/key) works with local servers that have no wildcard DNS.
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


class S3ObjectStore:
    def __init__(
        self,
        client: Any,
        bucket: str,
        *,
        signing_client: Any | None = None,
        delete_batch_size: int = 1000,  # the S3 limit for one delete request
    ) -> None:
        self._client = client
        # Links given to a browser must name an address the browser can reach (for
        # example localhost), which can differ from the address the server uses (s3:9000
        # inside Docker). Signing is local arithmetic, so a second client costs nothing.
        self._signing_client = signing_client or client
        self._bucket = bucket
        self._batch_size = delete_batch_size

    @classmethod
    def from_settings(cls, settings: Settings) -> S3ObjectStore:
        if settings.s3_access_key is None or settings.s3_secret_key is None:
            raise ValueError("S3_ACCESS_KEY and S3_SECRET_KEY must be set")
        access = settings.s3_access_key.get_secret_value()
        secret = settings.s3_secret_key.get_secret_value()
        signing = None
        if settings.s3_public_endpoint_url:
            signing = _client(settings.s3_public_endpoint_url, access, secret)
        return cls(
            _client(settings.s3_endpoint_url, access, secret),
            settings.s3_bucket,
            signing_client=signing,
        )

    def ping(self) -> None:
        """Raise if the bucket cannot be reached. Used by the health check."""
        self._client.head_bucket(Bucket=self._bucket)

    def ensure_bucket(self) -> None:
        """Create the bucket if it is missing. Safe to call on every start."""
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError as error:
            if error.response["Error"]["Code"] not in _MISSING_CODES:
                raise
            self._client.create_bucket(Bucket=self._bucket)

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        validate_key(key)
        extra = {"ContentType": content_type} if content_type else {}
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data, **extra)

    def get(self, key: str) -> bytes:
        validate_key(key)
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
        except ClientError as error:
            if error.response["Error"]["Code"] in _MISSING_CODES:
                raise ObjectNotFoundError(key) from error
            raise
        body: bytes = response["Body"].read()
        return body

    def presigned_url(self, key: str, expires_seconds: int = 300) -> str:
        validate_key(key)
        url: str = self._signing_client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires_seconds,
        )
        return url

    def delete_prefix(self, prefix: str) -> int:
        validate_prefix(prefix)
        deleted = 0
        paginator = self._client.get_paginator("list_objects_v2")
        # Each page lists up to 1000 keys. Deleting while paging is safe here because
        # we only ever remove keys we have already been shown.
        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
            keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            for start in range(0, len(keys), self._batch_size):
                batch = keys[start : start + self._batch_size]
                response = self._client.delete_objects(
                    Bucket=self._bucket, Delete={"Objects": batch, "Quiet": True}
                )
                if response.get("Errors"):
                    raise RuntimeError(f"could not delete some objects: {response['Errors'][:3]}")
                deleted += len(batch)
        return deleted
