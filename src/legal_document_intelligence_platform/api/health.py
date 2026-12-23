"""Health checks: can this server reach what it depends on?

Each check is a function that raises when its dependency is down. `run_checks` turns
that into a status per dependency, so one broken service never hides the others, and
error text is never sent to the caller (it can contain hostnames or passwords).
"""

import time
from collections.abc import Callable, Mapping

from pydantic import BaseModel
from sqlalchemy import text

from legal_document_intelligence_platform.core.config import Settings
from legal_document_intelligence_platform.core.logging import get_logger
from legal_document_intelligence_platform.db.session import get_engine
from legal_document_intelligence_platform.storage.s3 import S3ObjectStore

Check = Callable[[], None]


class CheckResult(BaseModel):
    ok: bool
    latency_ms: float


class HealthReport(BaseModel):
    status: str  # "ok" when every check passed, else "degraded"
    checks: dict[str, CheckResult]


def run_checks(checks: Mapping[str, Check]) -> HealthReport:
    results: dict[str, CheckResult] = {}
    for name, check in checks.items():
        started = time.perf_counter()
        try:
            check()
            ok = True
        except Exception as error:  # a health check must never crash the endpoint
            ok = False
            get_logger().warning("health_check_failed", check=name, error_type=type(error).__name__)
        results[name] = CheckResult(
            ok=ok, latency_ms=round((time.perf_counter() - started) * 1000, 1)
        )
    status = "ok" if all(r.ok for r in results.values()) else "degraded"
    return HealthReport(status=status, checks=results)


def default_checks(settings: Settings) -> dict[str, Check]:
    def database() -> None:
        with get_engine().connect() as conn:
            conn.execute(text("select 1"))

    def redis() -> None:
        import redis as redis_lib

        client = redis_lib.Redis.from_url(settings.redis_url.get_secret_value(), socket_timeout=2)
        try:
            client.ping()
        finally:
            client.close()

    def storage() -> None:
        S3ObjectStore.from_settings(settings).ping()

    return {"database": database, "redis": redis, "storage": storage}
