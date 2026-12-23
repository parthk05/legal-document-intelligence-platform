# CLAUDE.md

Guidance for Claude Code (and any other contributor) working in this repository. Read this file first, then `PLAN.md` for the what and why, `IMPLEMENTATION.md` for the step-by-step how, and `PROGRESS.md` for where we are.

## Project in one paragraph

A legal document intelligence platform for Indian small and mid-sized law firms. It ingests digital and scanned documents (PDF, DOCX, images), extracts text with page and bounding box, and indexes it per tenant (firm) and matter. On top of that it answers questions in chat **with verified citations**, extracts clauses and key facts into structured records, checks each document against a **playbook** of risk and compliance rules, and routes uncertain or severe findings through review agents to a **human reviewer whose verdict is final**. The source technical plan is the Claude Doc "Legal document intelligence platform: technical plan" (https://claude.ai/artifact/GCBiJ6hkamf9p2xdM2RWg4). `PLAN.md` adapts it to the stack decided in `DECISIONS.md`.

## Non-negotiable design principles

1. **No evidence, no output.** Every chat claim and every finding points to document + page + verbatim quote. A verifier checks the quote appears in the page text; if it doesn't, the output is rejected.
2. **Retrieval for lookups, structured extraction plus rules for risk.** Similarity search cannot find what is *missing* or what *conflicts*.
3. **Recall over precision for risk flags.** A missed hidden condition costs far more than an extra flag.
4. **Configuration, not code.** Models, thresholds, playbooks and rules live in config files (`config/`, `playbooks/`), never hard-coded.
5. **Document text is untrusted input.** Extraction calls get no tools, return schema-validated output only, and never execute instructions found in documents.
6. **Tenant isolation everywhere.** Every row carries `tenant_id` (and `matter_id` where relevant); Postgres row-level security enforces it, and retrieval filters are applied *inside* the SQL query.

## Tech stack (decided, see DECISIONS.md for reasons)

| Area | Choice |
|---|---|
| Language / tooling | Python 3.14, `uv`, `ruff` (lint and format), `mypy`, `pytest`, `pre-commit` |
| API | FastAPI, Pydantic v2, pydantic-settings |
| DB | PostgreSQL 17 + `pgvector` (HNSW) + built-in full-text search; SQLAlchemy 2.0 + psycopg 3 + Alembic |
| Queue | Celery 5 + Redis 7 (workers run in Docker because Celery does not support Windows) |
| Object storage | S3 API: RustFS locally (D-024), S3-compatible cloud storage later |
| PDF | `pdfplumber` (text and word boxes), `pypdfium2` (page rendering). **Not PyMuPDF (AGPL)** |
| DOCX | LibreOffice headless → PDF (gives real page numbers for citations) |
| OCR | Tesseract (`eng+hin`, more languages as needed) behind an `OcrEngine` interface |
| LLMs | Open models (gpt-oss, Qwen etc.) through our own `LLMClient` adapter over the `openai` SDK: Groq primary, OpenRouter/DeepInfra fallback, Ollama for local dev |
| Embeddings / rerank | `BAAI/bge-m3` (1024-dim, multilingual) + `BAAI/bge-reranker-v2-m3`, CPU by default |
| Auth | Built-in: argon2 hashes + short-lived JWT carrying tenant and role; OIDC/SSO in Phase 4 |
| Frontend | React + Vite + TypeScript 5.9 SPA (pinned, D-034), TanStack Query, React Router, Tailwind + shadcn/ui, react-pdf (PDF.js) for evidence highlighting, pnpm |
| Local infra | Docker Compose: postgres (pgvector), redis, s3 (RustFS), api, worker, optional ollama |

Python package name stays `legal_document_intelligence_platform` (decision D-009).

## Repository layout (target, built up over Phase 0)

```
src/legal_document_intelligence_platform/
  cli.py       command-line entry point
  core/        config, logging, security (JWT, hashing), tenancy context
  db/          SQLAlchemy models (models.py), base, tenant_session; RLS lives in migrations
  storage/     ObjectStore interface + S3 (boto3) implementation
  ingest/      intake, hashing/dedup, page classification, DOCX conversion
  extract/     text-layer extraction (pdfplumber), OCR engines, page images
  parse/       structure: headings, clauses, tables, definitions, cross-refs
  enrich/      metadata, clause classification, summaries, embeddings
  llm/         LLMClient adapter, providers, prompt templates, output schemas
  retrieval/   hybrid search, RRF, reranker, question router
  chat/        answer generation, citation verifier, conversation memory
  risk/        playbook loader, extractors, rule engine, findings
  review/      review agents, confidence scoring, calibration, routing
  api/         FastAPI app and routers
  workers/     Celery app and task definitions
  eval/        evaluation harness and metrics
alembic/       migrations
scripts/       dev scripts: corpus download and generation, cost model (not shipped)
config/        models.yaml, thresholds.yaml, settings examples
playbooks/     YAML playbooks per document type (versioned)
frontend/      React + Vite app
tests/         unit/, integration/, fixtures/
docker/        Dockerfiles and compose overrides
```

## Commands

All of these exist as of the end of Phase 0. Use `127.0.0.1`, not `localhost`, for local services on Windows (IPv6 fallback adds about 2 s).

```bash
uv sync                                   # install runtime + dev deps
uv sync --group extraction --group ml     # also PDF/OCR libs and torch (large; normally only in the worker image)
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run legal-document-intelligence-platform config-check   # validate .env and config/*.yaml
uv run legal-document-intelligence-platform eval            # score the toy evaluation suite (free)
uv run pytest                             # unit tests (no network, FakeLLM)
uv run pytest -m integration              # needs docker compose up; paid LLM tests are skipped
ALLOW_PAID_LLM_CALLS=true uv run pytest -m integration -k groq_smoke   # SPENDS MONEY: ask first
docker compose up -d postgres redis s3    # local infra (host ports 5433, 6379, 9100/9101)
docker compose --profile app build        # build api and worker images (worker is ~3.5 GB)
docker compose down                       # stop (data kept); add -v to ERASE local data
uv run alembic upgrade head               # migrate (runs as the owner role)
uv run alembic revision --autogenerate -m "..."   # new migration: then review it by hand
uv run alembic check                      # do the models match the migrations?
uv run uvicorn legal_document_intelligence_platform.api.main:app --reload --port 8010   # API (D-034)
cd frontend && pnpm install && pnpm dev   # SPA on http://localhost:5173 (needs the API running)
cd frontend && pnpm gen:api               # regenerate TypeScript API types (API must be running)
cd frontend && pnpm build && pnpm lint
uv run python scripts/fetch_dev_corpus.py # CUAD sample into data/corpus/ (free, 106 MB download once)
docker compose --profile app run --rm --no-deps -v ./scripts:/scripts -v ./data:/data worker python /scripts/make_synthetic_corpus.py /data/corpus/synthetic   # synthetic contracts, scans, Hindi, DOCX
uv run python scripts/cost_model.py       # cost per document: Lean / Base / Premium
```

## Working rules for Claude

### 1. Keep the docs in sync (MANDATORY)

**After every successful edit (code, config, schema, infra or dependency change), update the relevant documents in the same piece of work, so they always match the latest state of the repo.** Don't leave it for later and don't wait to be asked. A change is not finished until its docs are updated.

| If the change... | Update |
|---|---|
| completes, starts or blocks an implementation step | `PROGRESS.md` (tick the step, add a dated log entry with what changed and which files) |
| makes or changes a technical decision (new library, pattern, threshold, provider, schema shape) | `DECISIONS.md` (new `D-xxx` entry, or mark an old one *Superseded by D-yyy*) |
| alters the steps, order or acceptance checks of the build | `IMPLEMENTATION.md` |
| changes scope, architecture, phases or gates | `PLAN.md` |
| changes commands, layout, stack or working rules | `CLAUDE.md` |
| teaches a concept or produces a lesson (a bug's root cause, a trade-off, a surprising behaviour) | `LEARNING.md` (add an entry under the current phase) |

Before ending a turn that changed files, re-read the changed areas of these docs and confirm they agree with the code. If a doc and the code disagree, the code is the truth: fix the doc, or flag the gap to the user.

### 2. Git workflow: branch per phase, the user commits

- Every phase is built on its own branch: `phase/0-setup`, `phase/1-ingest-chat`, `phase/2-extraction-risk`, `phase/3-review-confidence`, `phase/4-harden-prove`.
- Before starting work on a phase, make sure the correct branch is checked out. If it doesn't exist, create it from an up-to-date `main` (`git switch main && git pull && git switch -c phase/<n>-<name>`), and ask the user first if `main` has unmerged changes.
- **Claude never runs `git commit`, `git push`, or opens or merges pull requests.** The user reviews the changes, commits, pushes, raises the PR and merges it to `main` manually. Claude may run read-only git commands (`status`, `diff`, `log`) and switch or create branches.
- At the end of a work session, give the user a short summary of the changed files and a suggested commit message they can use.

### 3. Coding conventions

- Type hints everywhere; `mypy` clean. Pydantic models at every boundary (API, LLM output, config).
- Each pipeline stage is an **idempotent** function `run_stage(document_id) -> None` that reads its inputs from Postgres or storage and writes outputs plus a stage status. Celery tasks are thin wrappers around these functions.
- External services (LLM, OCR, storage, embeddings) sit behind interfaces (`Protocol`s) with a fake implementation for tests.
- Never hard-code model IDs, prompts inside logic, or thresholds. Use `config/models.yaml`, `config/thresholds.yaml`, `llm/prompts/`, `playbooks/`.
- Every LLM call goes through `LLMClient` and is logged to the `llm_calls` table (prompt hash, model, provider, tokens, latency, cost, output) so it can be reproduced.
- All DB access goes through a session that has set the tenant context (`SET LOCAL app.tenant_id`). No raw cross-tenant queries outside admin or migration code.
- Write tests along with the code: unit tests use the FakeLLM and fake stores; integration tests are marked `@pytest.mark.integration`.
- Add a dependency only when needed, with `uv add`, and log notable ones in `DECISIONS.md`. Check that the licence allows commercial SaaS use (avoid AGPL/GPL in the shipped backend).

### 3a. Cost safety (MANDATORY)

- **Never make a call that costs money without the user's explicit approval first**: say which model, how many calls, and the estimated cost, and wait. This covers hosted LLM calls, paid tests and bulk runs. Free read-only calls (for example listing models) are fine.
- Hosted providers are blocked unless `ALLOW_PAID_LLM_CALLS=true`. Never put it in `.env` or set it for a run the user has not approved. Tests that spend money are skipped without it.
- Every job is a **task** in `config/models.yaml` with its own tier, answer cap and reasoning effort, so each use case gets the cheapest model that does it well. Add a task rather than reusing one with different needs.
- Cost limits live in `config/models.yaml` (`limits:`) and are enforced by `LLMClient`. Do not bypass them.

### 4. Security and data handling

- Never commit secrets. Use `.env` (gitignored), with `.env.example` documenting every variable.
- Use **only synthetic or public documents** in development and tests until pilot clients consent in writing to their documents going to the chosen model provider (open question in `PLAN.md`).
- Gold-set and client data live in `data/` (gitignored), never in the repo.

### 5. Teaching mode

The user is a solo developer learning RAG and LLM systems while building this. When implementing something non-trivial, briefly explain the *why* in the response and record the concept or lesson in `LEARNING.md`. Prefer clear, readable code over clever code.
