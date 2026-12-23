"""A scripted stand-in for the model: free, instant and deterministic. Used by unit tests."""

from decimal import Decimal

from pydantic import BaseModel

from legal_document_intelligence_platform.llm.base import (
    CallContext,
    InvalidOutputError,
    LLMResult,
    Messages,
)
from legal_document_intelligence_platform.llm.client import parse_output


class FakeLLM:
    """`responses` maps a task name to the answers to give, in order (the last one repeats).
    An answer is raw text, or a pydantic object that is turned into JSON."""

    def __init__(self, responses: dict[str, list[str | BaseModel]]) -> None:
        self._responses = {task: list(answers) for task, answers in responses.items()}
        self.calls: list[tuple[str, Messages]] = []

    def complete(
        self,
        task: str,
        messages: Messages,
        output_model: type[BaseModel] | None = None,
        context: CallContext | None = None,
    ) -> LLMResult:
        self.calls.append((task, messages))
        answers = self._responses.get(task)
        if not answers:
            raise KeyError(f"FakeLLM has no scripted answer for task '{task}'")
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        text = answer.model_dump_json() if isinstance(answer, BaseModel) else answer
        parsed = None
        if output_model is not None:
            try:
                parsed = parse_output(text, output_model)
            except ValueError as error:
                raise InvalidOutputError(str(error)) from error
        return LLMResult(
            text=text, parsed=parsed, task=task, tier="fake", provider="fake", model="fake",
            input_tokens=0, output_tokens=0, latency_ms=0, cost_usd=Decimal(0),
        )  # fmt: skip
