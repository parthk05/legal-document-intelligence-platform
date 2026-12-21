"""Command-line entry point. Later steps add `eval`, `seed` and `ingest`."""

import typer
import yaml

from legal_document_intelligence_platform.core.config import (
    Settings,
    load_models_config,
    load_thresholds_config,
)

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
