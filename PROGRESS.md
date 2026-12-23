# PROGRESS.md: Build progress

Status of every implementation step from `IMPLEMENTATION.md`, plus a dated log. Update this after every successful change (CLAUDE.md §1).

Legend: ✅ done · 🟡 in progress · ⬜ not started · ⛔ blocked

## Phase overview

| Phase | Branch | Status | Gate result |
|---|---|---|---|
| 0. Setup | `phase/0-setup` | 🟡 in progress | n/a |
| 1. Ingest and chat | `phase/1-ingest-chat` | ⬜ | n/a |
| 2. Extraction and risk | `phase/2-extraction-risk` | ⬜ | n/a |
| 3. Review and confidence | `phase/3-review-confidence` | ⬜ | n/a |
| 4. Harden and prove | `phase/4-harden-prove` | ⬜ | n/a |

## Phase 0 steps

| Step | Description | Status | Notes |
|---|---|---|---|
| P0.1 | Project docs | ✅ | |
| P0.2 | Python tooling and dependencies | ✅ | `extraction` and `ml` groups resolved, not installed locally |
| P0.3 | Package skeleton and config | ✅ | |
| P0.4 | Docker Compose infrastructure | ✅ | api/worker service start deferred to P0.11 / P1.2 (no app code yet); MinIO replaced by RustFS (D-024) |
| P0.5 | DB schema, migrations, RLS | ✅ | login lookup under RLS is an open point for P1.1 |
| P0.6 | Object storage | ⬜ | |
| P0.7 | LLM adapter | ⬜ | model IDs checked 2026-12-21 (D-022); re-check when building |
| P0.8 | Embedder and reranker | ⬜ | |
| P0.9 | Dev corpus and eval harness skeleton | ⬜ | |
| P0.10 | Cost model (open models) | ⬜ | |
| P0.11 | Minimal API and frontend shells | ⬜ | |

## Phase 1–4 steps
Tracked here as each phase starts (step IDs as in `IMPLEMENTATION.md`).

## Metrics (filled in as measured)

| Metric | Target | Latest | Date |
|---|---|---|---|
| Citation exactness | ≥ 99% | n/a | |
| Gold clause in top 10 | ≥ 95% | n/a | |
| High-severity recall | ≥ 90% | n/a | |
| Chat p95 latency | < 10 s | n/a | |
| OCR CER (scanned English) | ≤ 2% | n/a | |
| Cost per document (Base) | from cost model | n/a | |

## Log

### 2026-12-24: Database schema, migrations and RLS (P0.5)
- Added `db/base.py`, `db/session.py`, `db/models.py` (12 tables), `alembic.ini`, `alembic/env.py`, `alembic/versions/0001_initial_schema.py` (tables, `app_tenant_id()`, RLS policies, grants), `tests/integration/conftest.py`, `tests/integration/test_database.py`, `tests/unit/test_models.py`; new setting `MIGRATION_DATABASE_URL`; mypy override for `pgvector`.
- Verified: migration applied to the dev database `ldip` (revision 0001); `alembic check` reports no drift; 18 integration tests (on a throwaway database) and 14 unit tests pass; ruff and mypy clean.
- Bugs caught on the way: duplicate constraint names from the naming convention, `ON DELETE SET NULL` on composite keys (would null `tenant_id`), a column named `text` shadowing `sqlalchemy.text`.
- Observed: pgvector 1.0.0, `hnsw.iterative_scan` defaults to `strict_order`, `hnsw.ef_search` 40. Re-check filtered search quality in P1.7 with the eval.
- Not done: login lookup before a tenant is known (P1.1); async sessions for the API (later); superuser accounts bypass RLS by design, so never connect the app as one.
- Next: P0.6 (object storage interface).

### 2026-12-23: Docker Compose infrastructure (P0.4)
- Added `docker-compose.yml` (postgres+pgvector, redis, s3/RustFS; api, worker and ollama behind profiles), `docker/api.Dockerfile`, `docker/worker.Dockerfile`, `docker/postgres/init.sh`, `.dockerignore`, `.gitattributes`, `tests/integration/test_infra.py`; expanded `.env.example`; `Settings` defaults now match the compose ports and dev credentials.
- Replaced MinIO with RustFS (D-024) and chose non-default host ports (D-025).
- Verified: postgres, redis and s3 healthy; pgvector 1.0.0 enabled; `ldip_app` is non-superuser without BYPASSRLS; a file round-trips through S3 with boto3; 3 integration tests, 12 unit tests, ruff and mypy pass. Worker image (3.56 GB): Tesseract `eng`, `hin`; LibreOffice 26.8; torch 2.16 CPU (no CUDA); sentence-transformers 6.3. API image 475 MB with no torch.
- Not verified: starting api and worker as services (their code does not exist yet); RustFS beyond basic put/get/delete.
- Next: P0.5 (database schema, migrations, row-level security).

### 2026-12-21: Package skeleton and config (P0.3)
- Added the package folders, `core/config.py`, `core/logging.py`, `cli.py` (`config-check` command), `config/models.yaml`, `config/thresholds.yaml`, `playbooks/`, and tests for config and logging.
- Verified: ruff, mypy and 12 unit tests pass; `config-check` accepts the repo config (no API keys set yet).
- Not yet verified: the OpenRouter fallback model ID and price, and JSON-schema support for any model (check in P0.7).
- Next: P0.4 (Docker Compose; needs Docker Desktop running).

### 2026-12-21: Python tooling (P0.2)
- Added dependencies and groups, ruff/mypy/pytest config (`pyproject.toml`, `uv.lock`), `.gitignore`, `.pre-commit-config.yaml`, `.env.example`, a first test (`tests/unit/test_package.py`) and a real `README.md`.
- Verified: `uv sync`, ruff, mypy and pytest pass. All groups, including torch 2.16 CPU, resolve to prebuilt Python 3.14 wheels on Windows and Linux, so D-018 stands. Torch has not been installed or run yet.
- `qwen/qwen3-32b` was shut down on Groq on 2026-07-17; tiers changed to gpt-oss (D-022).
- Next: P0.3 (package skeleton and config).

### 2026-12-20: Planning and docs (Phase 0, P0.1)
- Read the source technical plan (Claude Doc, 2026-12-15).
- Decided the tech stack with the user: local-first, open models via Groq + Ollama through our own adapter, Celery + Redis, React + Vite, BGE-M3 + bge-reranker, pdfplumber + pypdfium2, Tesseract, built-in JWT auth, package name kept. Logged as D-001…D-021.
- Created `phase/0-setup` branch.
- Added: `CLAUDE.md`, `PLAN.md`, `IMPLEMENTATION.md`, `DECISIONS.md`, `PROGRESS.md`, `LEARNING.md`.
- Next: P0.2 (tooling and dependencies).
