"""Types shared by the real client and the fake."""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol, TypeVar

from pydantic import BaseModel

Messages = list[dict[str, str]]
OutputT = TypeVar("OutputT", bound=BaseModel)


class LLMError(Exception):
    """Base class for every error the LLM layer raises on purpose."""


class PaidCallsDisabledError(LLMError):
    """ALLOW_PAID_LLM_CALLS is off, so no hosted provider may be called."""


class BudgetExceededError(LLMError):
    """A spending limit in config/models.yaml would be crossed."""


class OutputTruncatedError(LLMError):
    """The model hit max_output_tokens before finishing. Raise the task's cap, not the retries."""


class InvalidOutputError(LLMError):
    """The answer did not match the requested schema, even after one repair attempt."""


@dataclass(frozen=True)
class CallContext:
    """Who and what a call is for, so the log can be filtered and matters deleted."""

    tenant_id: uuid.UUID
    matter_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    retrieved_chunk_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LLMResult:
    text: str
    parsed: BaseModel | None
    task: str
    tier: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cost_usd: Decimal


class LLM(Protocol):
    def complete(
        self,
        task: str,
        messages: Messages,
        output_model: type[BaseModel] | None = None,
        context: CallContext | None = None,
    ) -> LLMResult:
        """Run one job. With `output_model`, `result.parsed` is a validated instance."""
        ...
