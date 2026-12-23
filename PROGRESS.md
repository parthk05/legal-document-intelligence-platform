# PROGRESS.md: Build progress

Status of every implementation step from `IMPLEMENTATION.md`, plus a dated log. Update this after every successful change (CLAUDE.md §1).

Legend: ✅ done · 🟡 in progress · ⬜ not started · ⛔ blocked

## Phase overview

| Phase | Branch | Status | Gate result |
|---|---|---|---|
| 0. Setup | `phase/0-setup` | ✅ built, awaiting your review, commit and merge | gate passed 2026-12-24 (see below) |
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
| P0.6 | Object storage | ✅ | `put` takes bytes; streaming deferred to P1.2 if needed |
| P0.7 | LLM adapter | ✅ | live Groq smoke test passed 2026-12-24 (approved); Ollama and OpenRouter paths untested live |
| P0.8 | Embedder and reranker | ✅ | real models verified in the worker container. **Open issue: CPU embedding is slow (2.3 s per clause); decide a speed-up before Phase 1 ingestion** |
| P0.9 | Dev corpus and eval harness skeleton | ✅ | harness and toy suite; dev corpus in `data/corpus/` (20 CUAD, 5 synthetic, 2 scans, 1 Hindi, 1 DOCX). Hindi text layer is unreadable by pdfplumber (D-033) |
| P0.10 | Cost model (open models) | ✅ | `scripts/cost_model.py`; result in the log. Human review is over 90% of cost per document |
| P0.11 | Minimal API and frontend shells | ✅ | `/health` checks Postgres, Redis, S3; React health page verified in a browser; API also verified as a compose service |

### Phase 0 gate (2026-12-24)

| Gate item | Result |
|---|---|
| `docker compose up` works | ✅ postgres, redis, s3 healthy; `api` service also starts and answers `/health` |
| Migrations apply | ✅ revisions 0001, 0002; `alembic check` clean |
| RLS test passes | ✅ in `tests/integration/test_database.py` |
| FakeLLM and Groq smoke tests pass | ✅ (Groq run approved and done 2026-12-24) |
| Eval harness runs on the toy set | ✅ |
| Cost model produced | ✅ numbers below |
| Phase 1+ re-estimated in PLAN.md | ✅ PLAN.md section 8 |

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

### 2026-12-24: P0.10 and P0.11 done; Phase 0 complete
- **Cost model** (`scripts/cost_model.py`, prices read from `config/models.yaml`, Groq gpt-oss prices dated 2026-12-21). Assumptions, all to be replaced by measurements: 30-page document; INR 88 per USD; reviewer INR 1,000 per hour reading a finding for 4 minutes; hidden "thinking" is 1.5x / 3x / 6x the visible answer at low / medium / high effort (only `low` on a tiny clause has been measured). Per 30-page document:

  | Scenario | LLM USD | LLM INR | Human INR | Total INR |
  |---|---|---|---|---|
  | Lean | 0.047 | 4.11 | 40.00 | 44.11 |
  | Base | 0.069 | 6.10 | 106.67 | 112.77 |
  | Premium | 0.134 | 11.79 | 233.33 | 245.12 |

  Base total by pages (price x1 / x2 / x4): 10 pages 112 / 118 / 129; 100 pages 115 / 123 / 140; 300 pages 121 / 136 / 166. Human share of findings read (Base): 5% INR 32; 20% INR 113; 60% INR 327. Local CPU: about 2.3 minutes of embedding per 30-page document. **Reading:** model cost is a rounding error (even at 4x prices); the person reading findings is the cost, so the confidence and routing work in Phase 3 is where money is saved.
- **API** (`api/main.py`, `api/health.py`, `storage/s3.py: ping`): `/health` returns per-service status and latency (200 ok, 503 degraded, errors never leaked); request-id middleware (a caller's id is kept only if it looks safe); JSON error handler that returns only the request id; CORS for the Vite dev server; startup creates the storage bucket. Tests: `tests/unit/test_api.py` (6), `tests/integration/test_api_health.py`.
- **Frontend** (`frontend/`): Vite 8 + React 19 + TypeScript 5.9, Tailwind 4, shadcn/ui (button, card, badge), React Router, TanStack Query, `pnpm gen:api` (generates `src/api/schema.d.ts` from the running API). Health page at `/health`, refreshing every 10 s; verified in a browser against the live API (database, Redis, storage all ok).
- **Findings along the way:** (1) `localhost` on this Windows machine tries IPv6 first, adding about 2 s per connection to Redis and S3; defaults, `.env.example` and the local `.env` now use `127.0.0.1` (health went from about 2000 ms to 10 to 20 ms per service). (2) `fastapi dev` needs `fastapi[standard]`, which we do not install; use uvicorn. (3) Port 8000 on this machine is used by an unrelated program, so the API dev port is 8010 (same as the compose host port). (4) `openapi-typescript` needs the TypeScript 5 API, so the frontend is pinned to TypeScript 5.9 instead of the template's 7. (5) corepack failed on a signature-key error, so pnpm 12 was installed with `npm install -g pnpm`.
- Verified: 99 unit tests, 42 integration tests (3 skipped: paid LLM tests and the real-model test), ruff, mypy, `alembic check`, `eval`, `pnpm build`, `pnpm lint` (two harmless fast-refresh warnings in generated shadcn files). Servers I started were stopped afterwards. No paid calls.
- Next: you review, commit and merge `phase/0-setup`; then Phase 1 on `phase/1-ingest-chat`, starting with the open decision on CPU embedding speed (measure options before building ingestion).

### 2026-12-24: Dev corpus (P0.9 closed)
- Added `scripts/fetch_dev_corpus.py`, `scripts/make_synthetic_corpus.py`, a ruff per-file ignore for `scripts/` in `pyproject.toml`, D-033. Corpus (gitignored, `data/corpus/`): 20 CUAD PDFs with `SOURCES.tsv` and licence note; 5 synthetic contracts with `.truth.json` planted facts, `nda_scanned.pdf` and `lease_scanned.pdf` (image only), `rent_hindi.pdf`, `vendor.docx`.
- Verified in the worker container: digital PDFs have a text layer (794 to 925 characters); scans have none; Tesseract `eng` reads the scanned NDA correctly (found "perpetuity"); Tesseract `hin` reads the Hindi page (it dropped the digit "1" in one date). **Finding:** pdfplumber extracts the Hindi PDF's text layer as `(cid:N)` junk.
- Verified: 93 unit tests pass, ruff and mypy clean. No paid calls; one free 106 MB download.
- Next: P0.10 (cost model), then P0.11 (API and frontend shells), then the Phase 0 gate.
### 2026-12-24: P0.7 and P0.8 closed; Hindi font added
- **Live Groq smoke test (approved).** Four calls to `openai/gpt-oss-20b` on a made-up clause, about $0.00027 in total (free plan, so $0 billed). JSON mode: 316 tokens in, 43 out, 1163 ms. Schema mode: 262 in, 54 out, 527 ms. Both returned `notice_days = 30` and a verbatim quote. `supports_json_schema` is now true for `bulk` (n = 1 per mode; every answer is still validated and repaired). The first run made two calls whose logging failed because of a bug in my test fixture (the test firm was not committed); the second run's only failure was the precision issue below.
- **Bug found by the live test:** `llm_calls.cost_usd` was `Numeric(12,6)`, which rounded a $0.00006398 call to $0.000064. Migration `0002_llm_cost_precision.py` widens it to 8 decimals; applied to `ldip`; `alembic check` clean; new test `test_call_costs_are_stored_without_rounding` needs no paid call.
- **Real models (worker container, CPU).** BGE-M3: Hindi sentence vs its English paraphrase cosine 0.907, vs an unrelated sentence 0.454. Speed: 8 clauses of about 200 words in 18.7 s (2.3 s per clause). Reranker: first run showed scores of `[0.5, 0.714, 0.5]`, because the library already applies a sigmoid and my code applied a second one; fixed by requesting the activation explicitly. Now `[0.0, 0.917, 0.0]`, and the test asserts the scale. First-time model loading took about 7 to 10 minutes (downloads); later loads about 40 s.
- Worker image: added `fonts-noto-core` (Noto Sans and Serif Devanagari), appended last so cached layers are reused. Verified with `fc-list :lang=hi`; Tesseract still lists `eng`, `hin`.
- Verified: 93 unit tests, 41 integration tests (3 skipped: paid LLM tests without the switch, and the real-model test on a machine without torch), ruff, mypy.
- Next: the dev corpus (P0.9 second half).

### 2026-12-24: Eval harness (P0.9, first half)
- Added `eval/metrics.py`, `eval/dataset.py`, `eval/runner.py`, the `eval` command in `cli.py`, the toy suite in `tests/fixtures/eval/toy/` (10 questions, 8 labels, recorded stub answers with deliberate mistakes), `tests/unit/test_eval.py`; `core/text.py` gained `normalize_for_match` and `quote_in_text` (strict pass, then a loose pass that ignores spaces and hyphens; the future citation verifier reuses them); ruff setting for typer options.
- Verified: toy scores match hand calculations (citation exactness 6/7, calibration error 0.266, high-severity recall 0.5); 94 unit tests pass; ruff and mypy clean. Missing system answers are an error, not a silent pass.
- Not done: the dev corpus. Needs a decision on how to make Hindi PDFs (a Devanagari font in the worker image).

### 2026-12-24: Embedder and reranker (P0.8), real-model check pending
- Added `enrich/embedder.py` (`Embedder`, `BgeM3Embedder`, `FakeEmbedder`, `cosine`), `retrieval/reranker.py` (`Reranker`, `BgeReranker`, `FakeReranker`, overflow-safe `sigmoid`), `core/text.py` (`simple_tokens`), `tests/unit/test_embedding.py`, `tests/integration/test_embedding_models.py`; `max_seq_length` in `config/models.yaml`. Real models load only on first use, so the API stays light. Reranker scores are mapped to 0 to 1 so a score floor means the same thing on every question.
- Bug found by a test: `sigmoid` overflowed on very negative scores; fixed.
- Verified: 71 unit tests (at the time) pass; ruff and mypy clean.
- Pending: the real-model run in the worker container (about 4.5 GB of free downloads into the `ldip_hfcache` volume). The first attempt failed because the container had stale source; fixed by mounting `src`. Results, including CPU speed, go in here when it finishes.

### 2026-12-24: Gemini explored as a candidate provider (D-030)
- Added provider `google` and tier `gemini_lite` to `config/models.yaml` (no task uses it), `GOOGLE_API_KEY` setting and `.env.example` entry, a price placeholder.
- Free calls made: Google's model list (key works). Findings: free-tier content is used to improve Google's products (synthetic or public text only); `gemini-2.5-flash-lite` is listed at about $0.10 / $0.40 per 1M tokens (unverified); several Gemini 3.x Flash prices double on 2027-01-01. Nothing was called that generates text.

### 2026-12-24: LLM adapter (P0.7), code complete, live test pending
- Added `llm/base.py`, `llm/client.py`, `llm/fake.py`, `llm/prompts.py`, `llm/prompts/smoke_extract.txt`, `llm/recorder.py`, `llm/schemas.py`, `tests/unit/test_llm.py`, `tests/integration/test_llm_smoke.py`; `config/models.yaml` now has `tasks:` (13 jobs) and `limits:`; new setting `ALLOW_PAID_LLM_CALLS` (default false); CLAUDE.md §3a (cost safety).
- Verified: 62 unit tests, 40 integration tests (2 paid smoke tests skipped), ruff and mypy pass. **No paid calls made.** The only external call was Groq's free model-list request: `openai/gpt-oss-20b`, `openai/gpt-oss-120b` and `qwen/qwen3.8-27b` are active with the context sizes expected.
- From Groq's docs: `gpt-oss-20b/120b` support JSON-schema output (best-effort and strict) and `reasoning_effort` low/medium/high. Not found in the docs: whether reasoning tokens are billed as output (assumed yes, and capped by `max_output_tokens`), and the free-plan rate limits (see `console.groq.com/settings/limits`).
- Waiting on: approval for the two live smoke calls (about $0.0004 in total).

### 2026-12-24: Object storage (P0.6)
- Added `storage/base.py`, `storage/keys.py`, `storage/memory.py`, `storage/s3.py`, `tests/storage_contract.py`, `tests/unit/test_storage.py`, `tests/integration/test_storage_s3.py`; new optional setting `S3_PUBLIC_ENDPOINT_URL`; pytest `pythonpath = ["tests"]`; mypy ignore for `boto3`/`botocore`.
- Verified: 41 unit tests and 40 integration tests pass; ruff and mypy clean; no test buckets or databases left behind. Presigned links download without credentials; the same URL without its signature is refused.
- Next: P0.7 (LLM adapter). It needs a Groq API key for the smoke test, which is free to create. Unit tests need no key.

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
