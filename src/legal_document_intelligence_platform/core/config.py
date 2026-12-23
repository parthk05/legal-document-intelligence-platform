"""Typed configuration.

Two sources, on purpose:
- `Settings`: secrets and per-machine values, from environment variables or `.env`.
- `config/*.yaml`: choices we review in git (models, prices, thresholds).

Both are validated on load, so a typo fails at startup and not halfway through a document.
"""

from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: `GROQ_API_KEY=` means "not set", not "the empty string".
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    # SecretStr hides the value in logs and tracebacks. URLs can contain passwords.
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://ldip_app:ldip_app_dev@127.0.0.1:5433/ldip"
    )
    # Migrations connect as the table owner (the app role cannot create tables).
    migration_database_url: SecretStr = SecretStr(
        "postgresql+psycopg://ldip_owner:ldip_owner_dev@127.0.0.1:5433/ldip"
    )
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6379/0")
    s3_endpoint_url: str = "http://127.0.0.1:9100"
    s3_access_key: SecretStr | None = SecretStr("ldipdev")
    s3_secret_key: SecretStr | None = SecretStr("ldipdev-secret")
    # Address put into download links, when browsers reach storage differently than the
    # server does (e.g. inside Docker). Unset means: same as s3_endpoint_url.
    s3_public_endpoint_url: str | None = None
    s3_bucket: str = "documents"
    jwt_secret: SecretStr | None = None

    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    google_api_key: SecretStr | None = None  # Gemini API (Google AI Studio)
    ollama_base_url: str = "http://localhost:11434/v1"

    # The master switch for spending money. Off by default: the LLM client refuses to call
    # any hosted provider until you turn this on, on purpose, for a run you approved.
    allow_paid_llm_calls: bool = False

    log_level: str = "INFO"
    config_dir: Path = Path("config")
    playbooks_dir: Path = Path("playbooks")

    def api_key(self, env_name: str) -> SecretStr | None:
        """The key a provider names in models.yaml, e.g. `GROQ_API_KEY`."""
        value = getattr(self, env_name.lower(), None)
        return value if isinstance(value, SecretStr) else None


class StrictModel(BaseModel):
    """Base for YAML config: unknown keys are errors, so typos don't pass silently."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Provider(StrictModel):
    base_url: str
    api_key_env: str | None
    region: str
    supports_batch: bool = False
    # The name this provider uses for "maximum answer length".
    max_tokens_param: str = "max_completion_tokens"


class Tier(StrictModel):
    provider: str
    model: str
    temperature: float = Field(default=0.0, ge=0, le=2)
    supports_json_schema: bool = False
    supports_reasoning_effort: bool = False


class Task(StrictModel):
    """One kind of job, and the settings that suit it."""

    tier: str
    max_output_tokens: int = Field(gt=0, le=65536)  # a hard cap on what one call can cost
    reasoning_effort: Literal["low", "medium", "high"] | None = None


class Limits(StrictModel):
    daily_budget_usd: float = Field(gt=0)  # calls are refused once today's spend reaches this
    max_cost_per_call_usd: float = Field(gt=0)  # refuse a call whose worst case exceeds this


class LocalModel(StrictModel):
    """A model we run ourselves with sentence-transformers."""

    model: str
    batch_size: int = Field(gt=0)
    max_seq_length: int = Field(default=1024, gt=0)  # longer inputs are cut: memory grows fast


class Price(StrictModel):
    """USD per 1 million tokens."""

    input: float = Field(ge=0)
    output: float = Field(ge=0)
    as_of: date


class ModelsConfig(StrictModel):
    providers: dict[str, Provider]
    tiers: dict[str, Tier]
    tasks: dict[str, Task]
    limits: Limits
    embedding: LocalModel
    reranker: LocalModel
    prices: dict[str, Price]  # keyed "provider/model"

    @model_validator(mode="after")
    def check_references(self) -> Self:
        missing = {"bulk", "hard", "local", "fallback"} - self.tiers.keys()
        if missing:
            raise ValueError(f"missing tiers: {sorted(missing)}")
        for name, tier in self.tiers.items():
            provider = self.providers.get(tier.provider)
            if provider is None:
                raise ValueError(f"tier '{name}' uses unknown provider '{tier.provider}'")
            # A paid model without a price would be logged as free.
            key = f"{tier.provider}/{tier.model}"
            if provider.api_key_env is not None and key not in self.prices:
                raise ValueError(f"tier '{name}' has no price entry for '{key}'")
        for name, task in self.tasks.items():
            task_tier = self.tiers.get(task.tier)
            if task_tier is None:
                raise ValueError(f"task '{name}' uses unknown tier '{task.tier}'")
            if task.reasoning_effort and not task_tier.supports_reasoning_effort:
                raise ValueError(
                    f"task '{name}' sets reasoning_effort but tier '{task.tier}' ignores it"
                )
        return self


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


Fraction = Annotated[float, Field(ge=0, le=1)]


class SeverityThresholds(StrictModel):
    auto_publish: Fraction | None  # None: never publish without a human
    human_below: Fraction
    audit_sample: Fraction

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if self.auto_publish is not None and self.human_below >= self.auto_publish:
            raise ValueError("human_below must be lower than auto_publish")
        return self


class ThresholdsConfig(StrictModel):
    routing: dict[Severity, SeverityThresholds]

    @model_validator(mode="after")
    def check_all_severities(self) -> Self:
        missing = set(Severity) - self.routing.keys()
        if missing:
            raise ValueError(f"missing severities: {sorted(missing)}")
        return self


def _read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as file:
        return yaml.safe_load(file)


def load_models_config(config_dir: Path) -> ModelsConfig:
    return ModelsConfig.model_validate(_read_yaml(config_dir / "models.yaml"))


def load_thresholds_config(config_dir: Path) -> ThresholdsConfig:
    return ThresholdsConfig.model_validate(_read_yaml(config_dir / "thresholds.yaml"))
