"""Where every model call is written down (CLAUDE.md: every call is logged)."""

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from sqlalchemy import Engine, func, select

from legal_document_intelligence_platform.db.models import LlmCall
from legal_document_intelligence_platform.db.session import tenant_session
from legal_document_intelligence_platform.llm.base import Messages


@dataclass(frozen=True)
class CallRecord:
    tenant_id: uuid.UUID
    matter_id: uuid.UUID | None
    document_id: uuid.UUID | None
    task: str
    tier: str
    provider: str
    model: str
    region: str | None
    prompt: str
    output: str | None
    status: str
    error: str | None
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int | None
    cost_usd: Decimal
    retrieved_chunk_ids: list[str] = field(default_factory=list)

    @property
    def prompt_hash(self) -> str:
        return hashlib.sha256(self.prompt.encode()).hexdigest()


def messages_to_text(messages: Messages) -> str:
    return json.dumps(messages, ensure_ascii=False, sort_keys=True)


class CallRecorder(Protocol):
    def record(self, call: CallRecord) -> None: ...

    def spent_today(self) -> Decimal:
        """Money spent since midnight UTC, as far as this recorder can see."""
        ...


class InMemoryRecorder:
    def __init__(self) -> None:
        self.calls: list[CallRecord] = []

    def record(self, call: CallRecord) -> None:
        self.calls.append(call)

    def spent_today(self) -> Decimal:
        return sum((call.cost_usd for call in self.calls), Decimal(0))


class DbCallRecorder:
    """Writes to the `llm_calls` table as one firm. Budgets are therefore per firm: the
    app role cannot see other firms' rows, which is the point of row-level security."""

    def __init__(self, engine: Engine, tenant_id: uuid.UUID) -> None:
        self._engine = engine
        self._tenant_id = tenant_id

    def record(self, call: CallRecord) -> None:
        with tenant_session(self._engine, self._tenant_id) as session:
            session.add(
                LlmCall(
                    tenant_id=call.tenant_id,
                    matter_id=call.matter_id,
                    document_id=call.document_id,
                    task=call.task,
                    tier=call.tier,
                    provider=call.provider,
                    model=call.model,
                    region=call.region,
                    prompt_hash=call.prompt_hash,
                    prompt=call.prompt,
                    retrieved_chunk_ids=call.retrieved_chunk_ids,
                    output=call.output,
                    status=call.status,
                    error=call.error,
                    input_tokens=call.input_tokens,
                    output_tokens=call.output_tokens,
                    latency_ms=call.latency_ms,
                    cost_usd=call.cost_usd,
                )
            )

    def spent_today(self) -> Decimal:
        with tenant_session(self._engine, self._tenant_id) as session:
            total = session.execute(
                select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(
                    LlmCall.created_at >= func.date_trunc("day", func.now(), "UTC")
                )
            ).scalar_one()
        return Decimal(total)
