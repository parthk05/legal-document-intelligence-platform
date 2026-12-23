# Legal Document Intelligence Platform

Cited search, clause extraction and risk review over legal documents, for Indian small and mid-sized law firms. Early build: Phase 0 (infrastructure, database with row-level security, LLM adapter, evaluation harness, dev corpus, cost model, API and frontend health shells) is complete; document features start in Phase 1. See `PROGRESS.md`.

## Set up

Needs [uv](https://docs.astral.sh/uv/); it installs the right Python itself.

```bash
uv sync                      # create .venv and install dependencies
uv run pytest                # offline tests, no API key needed
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run legal-document-intelligence-platform config-check   # validate settings and config/*.yaml
uv run pre-commit install    # optional: run the checks on every commit

docker compose up -d postgres redis s3   # local database, queue and file storage
uv run alembic upgrade head              # create the tables
uv run pytest -m integration             # tests that need those services
docker compose down                      # stop them (data is kept)
```

## Docs

- `PLAN.md`: what we are building and why
- `IMPLEMENTATION.md`: the build, step by step
- `PROGRESS.md`: where we are
- `DECISIONS.md`: technical choices and reasons
- `LEARNING.md`: concepts explained, plus a journal of lessons
