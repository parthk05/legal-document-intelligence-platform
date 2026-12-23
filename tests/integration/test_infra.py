"""Needs `docker compose up -d postgres redis s3`. Run with: uv run pytest -m integration"""

import boto3
import psycopg
import pytest
import redis

from legal_document_intelligence_platform.core.config import Settings

pytestmark = pytest.mark.integration


def test_postgres_has_pgvector_and_app_role_cannot_bypass_rls() -> None:
    url = Settings().database_url.get_secret_value().replace("+psycopg", "")
    with psycopg.connect(url) as conn:
        assert conn.execute(
            "select count(*) from pg_extension where extname='vector'"
        ).fetchone() == (1,)
        row = conn.execute(
            "select rolsuper, rolbypassrls from pg_roles where rolname = current_user"
        ).fetchone()
        assert row == (False, False)


def test_redis_answers_ping() -> None:
    assert redis.Redis.from_url(Settings().redis_url.get_secret_value()).ping()


def test_s3_round_trip() -> None:
    settings = Settings()
    assert settings.s3_access_key and settings.s3_secret_key
    s3 = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        region_name="us-east-1",
    )
    bucket = "infra-test"
    s3.create_bucket(Bucket=bucket)
    try:
        s3.put_object(Bucket=bucket, Key="a/b.txt", Body=b"hello")
        assert s3.get_object(Bucket=bucket, Key="a/b.txt")["Body"].read() == b"hello"
    finally:
        s3.delete_object(Bucket=bucket, Key="a/b.txt")
        s3.delete_bucket(Bucket=bucket)
