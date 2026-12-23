"""Command-line entry point. Later steps add `eval`, `seed` and `ingest`."""

from pathlib import Path

import typer
import yaml

from legal_document_intelligence_platform.core.config import (
    Settings,
    load_models_config,
    load_thresholds_config,
)
from legal_document_intelligence_platform.eval.dataset import StubSystem, load_suite
from legal_document_intelligence_platform.eval.runner import run_suite, save_report

app = typer.Typer(no_args_is_help=True)


@app.callback()
def root() -> None:
    """Legal document intelligence platform."""


@app.command()
def config_check() -> None:
    """Validate .env and the YAML files, and show what would be used. Prints no secrets."""
    try:
        settings = Settings()
        models = load_models_config(settings.config_dir)
        load_thresholds_config(settings.config_dir)
    except (OSError, ValueError, yaml.YAMLError) as error:
        typer.echo(f"Configuration error: {error}", err=True)
        raise typer.Exit(code=1) from error

    for name, tier in models.tiers.items():
        key_env = models.providers[tier.provider].api_key_env
        key = "not needed" if key_env is None else "set" if settings.api_key(key_env) else "MISSING"
        typer.echo(f"{name:<9} {tier.provider}/{tier.model}  (API key: {key})")
    typer.echo("Configuration OK")


@app.command(name="eval")
def run_eval(
    suite: str = typer.Option("toy", help="Folder name of the suite"),
    suites_dir: Path = typer.Option(Path("tests/fixtures/eval"), help="Where suites live"),
    out_dir: Path = typer.Option(Path("eval_runs"), help="Where the JSON record is written"),
) -> None:
    """Score a suite and print the metrics. For now the system is a recorded stub; the real
    pipeline plugs in from Phase 1."""
    try:
        report = run_suite(load_suite(suites_dir, suite), StubSystem(suites_dir))
    except (OSError, ValueError) as error:
        typer.echo(f"Evaluation error: {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(report.table())
    for cause, ids in report.failures.items():
        typer.echo(f"  {cause}: {', '.join(ids)}")
    typer.echo(f"Saved {save_report(report, out_dir)}")
