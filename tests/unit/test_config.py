from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from legal_document_intelligence_platform.core.config import (
    ModelsConfig,
    Settings,
    Severity,
    ThresholdsConfig,
    load_models_config,
    load_thresholds_config,
)

CONFIG_DIR = Path(__file__).parents[2] / "config"


def raw(name: str) -> Any:
    return yaml.safe_load((CONFIG_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_real_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's own environment out of these tests."""
    for name in ("GROQ_API_KEY", "OPENROUTER_API_KEY", "LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)


def test_settings_read_env_file_and_hide_secrets(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_API_KEY=abc123\nOPENROUTER_API_KEY=\n", encoding="utf-8")

    settings = Settings(_env_file=env_file)

    key = settings.api_key("GROQ_API_KEY")
    assert key is not None
    assert key.get_secret_value() == "abc123"
    assert settings.api_key("OPENROUTER_API_KEY") is None
    assert "abc123" not in repr(settings)


def test_repo_config_files_are_valid() -> None:
    assert load_models_config(CONFIG_DIR).tiers["bulk"].provider == "groq"
    routing = load_thresholds_config(CONFIG_DIR).routing
    assert routing[Severity.CRITICAL].auto_publish is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda c: c["tiers"]["bulk"].update(provider="nope"), "unknown provider"),
        (lambda c: c["tiers"]["bulk"].update(model="unpriced"), "no price entry"),
        (lambda c: c["tiers"]["bulk"].update(temprature=0), "Extra inputs"),
        (lambda c: c["tiers"].pop("hard"), "missing tiers"),
    ],
)
def test_bad_models_config_is_rejected(change: Any, message: str) -> None:
    config = raw("models.yaml")
    change(config)
    with pytest.raises(ValidationError, match=message):
        ModelsConfig.model_validate(config)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda c: c["routing"].pop("low"), "missing severities"),
        (lambda c: c["routing"]["high"].update(human_below=0.99), "lower than auto_publish"),
        (lambda c: c["routing"]["high"].update(audit_sample=10), "less than or equal to 1"),
    ],
)
def test_bad_thresholds_are_rejected(change: Any, message: str) -> None:
    config = raw("thresholds.yaml")
    change(config)
    with pytest.raises(ValidationError, match=message):
        ThresholdsConfig.model_validate(config)
