# Legal Document Intelligence Platform

Cited search, clause extraction and risk review over legal documents, for Indian small and mid-sized law firms. Early build: only the Python tooling exists so far. See `PROGRESS.md`.

## Set up

Needs [uv](https://docs.astral.sh/uv/); it installs the right Python itself.

```bash
uv sync                      # create .venv and install dependencies
uv run pytest                # offline tests, no API key needed
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run pre-commit install    # optional: run the checks on every commit
```

## Docs

- `PLAN.md`: what we are building and why
- `IMPLEMENTATION.md`: the build, step by step
- `PROGRESS.md`: where we are
- `DECISIONS.md`: technical choices and reasons
- `LEARNING.md`: concepts explained, plus a journal of lessons
