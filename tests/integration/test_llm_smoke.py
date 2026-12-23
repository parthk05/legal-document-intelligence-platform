"""REAL calls to Groq. They cost money (a fraction of a cent) so they are OFF by default.

They run only when ALLOW_PAID_LLM_CALLS=true is set for the run, and the daily budget and
per-call limits from config/models.yaml still apply. Each test makes ONE call.

    ALLOW_PAID_LLM_CALLS=true uv run pytest -m integration -k groq_smoke
"""

import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from legal_document_intelligence_platform.core.config import Settings, load_models_config
from legal_document_intelligence_platform.db.models import LlmCall, Tenant
from legal_document_intelligence_platform.db.session import tenant_session
from legal_document_intelligence_platform.llm.base import CallContext
from legal_document_intelligence_platform.llm.client import LLMClient
from legal_document_intelligence_platform.llm.prompts import render, wrap_document
from legal_document_intelligence_platform.llm.recorder import DbCallRecorder
from legal_document_intelligence_platform.llm.schemas import SmokeExtraction

CONFIG_DIR = Path(__file__).parents[2] / "config"
SYNTHETIC_CLAUSE = (
    "14.2 Termination. Either party may terminate this Agreement for convenience by giving "
    "the other party thirty (30) days prior written notice."
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not Settings().allow_paid_llm_calls,
        reason="paid LLM calls are off (set ALLOW_PAID_LLM_CALLS=true to run)",
    ),
]


@pytest.fixture
def tenant_id(owner_engine: Engine) -> uuid.UUID:
    """A firm that is COMMITTED before the test runs, so the app's own connection sees it."""
    with Session(owner_engine) as session, session.begin():
        tenant = Tenant(name="smoke", slug=f"smoke-{uuid.uuid4().hex[:8]}")
        session.add(tenant)
        session.flush()
        return tenant.id


def run_smoke(
    app_engine: Engine, tenant_id: uuid.UUID, *, schema_mode: bool
) -> tuple[SmokeExtraction, Decimal]:
    models = load_models_config(CONFIG_DIR)
    if schema_mode:
        bulk = models.tiers["bulk"].model_copy(update={"supports_json_schema": True})
        models = models.model_copy(update={"tiers": {**models.tiers, "bulk": bulk}})
    client = LLMClient(models, Settings(), DbCallRecorder(app_engine, tenant_id))
    prompt = render("smoke_extract", document=wrap_document(SYNTHETIC_CLAUSE))

    result = client.complete(
        "smoke_test",
        [{"role": "user", "content": prompt.text}],
        SmokeExtraction,
        CallContext(tenant_id=tenant_id),
    )

    assert isinstance(result.parsed, SmokeExtraction)
    print(  # noqa: T201  (shown with -s: this is the number you asked to see)
        f"\n{result.model}: {result.input_tokens} in / {result.output_tokens} out "
        f"tokens, {result.latency_ms} ms, cost ${result.cost_usd:.6f}"
    )
    return result.parsed, result.cost_usd


def assert_good_and_logged(
    app_engine: Engine, tenant_id: uuid.UUID, parsed: SmokeExtraction, cost: Decimal
) -> None:
    assert parsed.notice_days == 30
    # The principle of the whole product: a quote counts only if it is really in the text.
    assert parsed.quote in SYNTHETIC_CLAUSE
    assert 0 < cost < Decimal("0.002")  # a tiny call: a fraction of a cent
    with tenant_session(app_engine, tenant_id) as session:
        row = session.query(LlmCall).one()
        assert (row.task, row.provider, row.status) == ("smoke_test", "groq", "ok")
        assert row.cost_usd == cost and row.prompt_hash
        total = session.execute(text("select count(*) from llm_calls")).scalar_one()
        assert total == 1


def test_groq_smoke_json_mode(app_engine: Engine, tenant_id: uuid.UUID) -> None:
    parsed, cost = run_smoke(app_engine, tenant_id, schema_mode=False)
    assert_good_and_logged(app_engine, tenant_id, parsed, cost)


def test_groq_smoke_schema_mode(app_engine: Engine, tenant_id: uuid.UUID) -> None:
    parsed, cost = run_smoke(app_engine, tenant_id, schema_mode=True)
    assert_good_and_logged(app_engine, tenant_id, parsed, cost)
