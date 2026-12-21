from pathlib import Path

import pytest
from typer.testing import CliRunner

from legal_document_intelligence_platform.cli import app

ROOT = Path(__file__).parents[2]


def test_config_check_accepts_the_repo_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONFIG_DIR", str(ROOT / "config"))
    monkeypatch.setenv("GROQ_API_KEY", "not-a-real-key")

    result = CliRunner().invoke(app, ["config-check"])

    assert result.exit_code == 0, result.output
    assert "Configuration OK" in result.output
    assert "not-a-real-key" not in result.output


def test_config_check_fails_clearly_when_files_are_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))

    result = CliRunner().invoke(app, ["config-check"])

    assert result.exit_code == 1
    assert "Configuration error" in result.output
