"""The one door to every model provider.

What it does for each call, in order:
 1. looks up the task in config/models.yaml: which model, how long an answer, how hard to think
 2. refuses if paid calls are switched off, or a spending limit would be crossed
 3. sends the request to the provider (openai SDK; Groq, OpenRouter and Ollama all speak it)
 4. validates the answer against a Pydantic model, with ONE repair attempt
 5. falls back to another provider if the first is down
 6. writes every attempt to the call log, with tokens and cost
"""

import json
import re
import time
from decimal import Decimal
from typing import Any

import openai
from pydantic import BaseModel, ValidationError

from legal_document_intelligence_platform.core.config import (
    ModelsConfig,
    Provider,
    Settings,
    Task,
    Tier,
)
from legal_document_intelligence_platform.llm.base import (
    BudgetExceededError,
    CallContext,
    InvalidOutputError,
    LLMError,
    LLMResult,
    Messages,
    OutputTruncatedError,
    PaidCallsDisabledError,
)
from legal_document_intelligence_platform.llm.recorder import (
    CallRecord,
    CallRecorder,
    messages_to_text,
)

# Used only to guess the size of a prompt before sending it. Legal English is ~4 characters
# per token; assuming 3 makes the guess pessimistic, which is what a spending guard wants.
CHARS_PER_TOKEN_ESTIMATE = 3
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def strip_code_fence(text: str) -> str:
    return _FENCE.sub("", text.strip())


def parse_output(text: str, output_model: type[BaseModel]) -> BaseModel:
    return output_model.model_validate_json(strip_code_fence(text))


def schema_instruction(output_model: type[BaseModel]) -> str:
    schema = json.dumps(output_model.model_json_schema())
    return (
        "Respond with a single JSON object that matches this JSON schema, "
        f"and nothing else:\n{schema}"
    )


def _cost(models: ModelsConfig, tier: Tier, input_tokens: int, output_tokens: int) -> Decimal:
    price = models.prices.get(f"{tier.provider}/{tier.model}")
    if price is None:  # local models have no price entry
        return Decimal(0)
    return (
        Decimal(str(price.input)) * input_tokens + Decimal(str(price.output)) * output_tokens
    ) / Decimal(1_000_000)


class LLMClient:
    def __init__(
        self,
        models: ModelsConfig,
        settings: Settings,
        recorder: CallRecorder,
        *,
        sdk_clients: dict[str, Any] | None = None,
    ) -> None:
        self._models = models
        self._settings = settings
        self._recorder = recorder
        # Tests pass fake SDK clients here; real ones are built on first use.
        self._sdk_clients: dict[str, Any] = dict(sdk_clients or {})

    # ---- public ------------------------------------------------------------------

    def complete(
        self,
        task: str,
        messages: Messages,
        output_model: type[BaseModel] | None = None,
        context: CallContext | None = None,
    ) -> LLMResult:
        spec = self._models.tasks.get(task)
        if spec is None:
            raise LLMError(f"unknown task '{task}': add it under `tasks:` in config/models.yaml")
        tier_name = spec.tier
        try:
            return self._attempt(task, tier_name, spec, messages, output_model, context)
        except openai.APIError:
            # Retries inside the SDK are used up. Try the fallback tier once, if it differs.
            fallback = self._models.tiers["fallback"]
            if (
                tier_name == "fallback"
                or fallback.provider == self._models.tiers[tier_name].provider
            ):
                raise
            return self._attempt(task, "fallback", spec, messages, output_model, context)

    # ---- one provider attempt ------------------------------------------------------

    def _attempt(
        self,
        task: str,
        tier_name: str,
        spec: Task,
        messages: Messages,
        output_model: type[BaseModel] | None,
        context: CallContext | None,
    ) -> LLMResult:
        tier = self._models.tiers[tier_name]
        provider = self._models.providers[tier.provider]
        self._check_allowed(task, tier, provider, spec, messages)

        request_messages = list(messages)
        use_schema_mode = bool(output_model and tier.supports_json_schema)
        if output_model and not use_schema_mode:
            request_messages.append({"role": "user", "content": schema_instruction(output_model)})

        result = self._send(task, tier_name, tier, provider, spec, request_messages, output_model,
                            use_schema_mode, context)  # fmt: skip
        if output_model is None:
            return result
        try:
            parsed = parse_output(result.text, output_model)
        except (ValidationError, ValueError) as error:
            # One repair attempt: show the model its own answer and the exact problem.
            request_messages += [
                {"role": "assistant", "content": result.text},
                {
                    "role": "user",
                    "content": f"That did not match the schema: {error}\n"
                    "Return only the corrected JSON.",
                },
            ]
            self._check_allowed(task, tier, provider, spec, request_messages)
            repaired = self._send(task, tier_name, tier, provider, spec, request_messages,
                                  output_model, use_schema_mode, context)  # fmt: skip
            try:
                parsed = parse_output(repaired.text, output_model)
            except (ValidationError, ValueError) as second:
                raise InvalidOutputError(
                    f"task '{task}': answer invalid after repair: {second}"
                ) from second
            return _with_parsed(repaired, parsed, result)
        return _with_parsed(result, parsed, None)

    def _check_allowed(
        self, task: str, tier: Tier, provider: Provider, spec: Task, messages: Messages
    ) -> None:
        if provider.api_key_env is None:  # local model: free
            return
        if not self._settings.allow_paid_llm_calls:
            raise PaidCallsDisabledError(
                f"task '{task}' would call {tier.provider}/{tier.model}, which costs money. "
                "Paid calls are off. Set ALLOW_PAID_LLM_CALLS=true for a run you have approved."
            )
        limits = self._models.limits
        spent = self._recorder.spent_today()
        if spent >= Decimal(str(limits.daily_budget_usd)):
            raise BudgetExceededError(
                f"daily budget ${limits.daily_budget_usd} reached (spent ${spent:.4f})"
            )
        # Worst case for this call: a full prompt plus a full-length answer.
        prompt_tokens = len(messages_to_text(messages)) // CHARS_PER_TOKEN_ESTIMATE + 1
        worst_case = _cost(self._models, tier, prompt_tokens, spec.max_output_tokens)
        if worst_case > Decimal(str(limits.max_cost_per_call_usd)):
            raise BudgetExceededError(
                f"task '{task}' could cost up to ${worst_case:.4f} "
                f"(~{prompt_tokens} prompt tokens), over the ${limits.max_cost_per_call_usd} "
                "per-call limit. Send less text."
            )

    def _send(
        self,
        task: str,
        tier_name: str,
        tier: Tier,
        provider: Provider,
        spec: Task,
        messages: Messages,
        output_model: type[BaseModel] | None,
        use_schema_mode: bool,
        context: CallContext | None,
    ) -> LLMResult:
        request: dict[str, Any] = {
            "model": tier.model,
            "messages": messages,
            "temperature": tier.temperature,
            provider.max_tokens_param: spec.max_output_tokens,
        }
        extra: dict[str, Any] = {}
        if spec.reasoning_effort and tier.supports_reasoning_effort:
            extra["reasoning_effort"] = spec.reasoning_effort
            extra["include_reasoning"] = False  # we only want the answer, not the thinking text
        if extra:
            request["extra_body"] = extra
        if output_model is not None:
            request["response_format"] = (
                {
                    "type": "json_schema",
                    "json_schema": {
                        "name": output_model.__name__,
                        "strict": False,  # strict mode needs every field required
                        "schema": output_model.model_json_schema(),
                    },
                }
                if use_schema_mode
                else {"type": "json_object"}
            )

        started = time.perf_counter()
        status, error_text, text = "ok", None, ""
        input_tokens = output_tokens = 0
        try:
            response = self._sdk(provider, tier.provider).chat.completions.create(**request)
            choice = response.choices[0]
            text = choice.message.content or ""
            usage = response.usage
            input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            if choice.finish_reason == "length":
                status = "truncated"
        except openai.APIError as error:
            status, error_text = "error", f"{type(error).__name__}: {error}"
            self._log(task, tier_name, tier, provider, messages, None, status, error_text,
                      0, 0, started, context)  # fmt: skip
            raise
        cost = _cost(self._models, tier, input_tokens, output_tokens)
        self._log(task, tier_name, tier, provider, messages, text, status, None,
                  input_tokens, output_tokens, started, context, cost)  # fmt: skip
        if status == "truncated":
            raise OutputTruncatedError(
                f"task '{task}' hit its {spec.max_output_tokens}-token cap "
                f"(used {output_tokens}). Raise max_output_tokens for this task in config."
            )
        return LLMResult(
            text=text, parsed=None, task=task, tier=tier_name, provider=tier.provider,
            model=tier.model, input_tokens=input_tokens, output_tokens=output_tokens,
            latency_ms=int((time.perf_counter() - started) * 1000), cost_usd=cost,
        )  # fmt: skip

    def _log(self, task: str, tier_name: str, tier: Tier, provider: Provider,
             messages: Messages, output: str | None, status: str, error: str | None,
             input_tokens: int, output_tokens: int, started: float,
             context: CallContext | None, cost: Decimal = Decimal(0)) -> None:  # fmt: skip
        if context is None:
            return  # nothing to attach the log row to; callers in real flows always pass one
        self._recorder.record(
            CallRecord(
                tenant_id=context.tenant_id, matter_id=context.matter_id,
                document_id=context.document_id, task=task, tier=tier_name,
                provider=tier.provider, model=tier.model, region=provider.region,
                prompt=messages_to_text(messages), output=output, status=status, error=error,
                input_tokens=input_tokens, output_tokens=output_tokens,
                latency_ms=int((time.perf_counter() - started) * 1000), cost_usd=cost,
                retrieved_chunk_ids=context.retrieved_chunk_ids,
            )
        )  # fmt: skip

    def _sdk(self, provider: Provider, name: str) -> Any:
        if name not in self._sdk_clients:
            key = None
            if provider.api_key_env:
                secret = self._settings.api_key(provider.api_key_env)
                if secret is None:
                    raise LLMError(f"{provider.api_key_env} is not set")
                key = secret.get_secret_value()
            base_url = self._settings.ollama_base_url if name == "ollama" else provider.base_url
            self._sdk_clients[name] = openai.OpenAI(
                base_url=base_url, api_key=key or "none", max_retries=2, timeout=60
            )
        return self._sdk_clients[name]


def _with_parsed(result: LLMResult, parsed: BaseModel, first: LLMResult | None) -> LLMResult:
    """Attach the parsed object; if a repair happened, report the cost of both attempts."""
    if first is None:
        return LLMResult(**{**result.__dict__, "parsed": parsed})
    return LLMResult(
        **{
            **result.__dict__,
            "parsed": parsed,
            "input_tokens": result.input_tokens + first.input_tokens,
            "output_tokens": result.output_tokens + first.output_tokens,
            "cost_usd": result.cost_usd + first.cost_usd,
        }
    )
