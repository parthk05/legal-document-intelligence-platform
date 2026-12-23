# IMPLEMENTATION.md: Step-by-step build guide

How to build the platform described in `PLAN.md` with the stack in `DECISIONS.md`. Steps have IDs (`P<phase>.<step>`) that `PROGRESS.md` ticks off. Each step lists **what to build**, **where**, and **done when** (acceptance checks). Work top to bottom inside a phase. Each phase runs on its own branch (CLAUDE.md §2).

Package root below = `src/legal_document_intelligence_platform/` (written `pkg/`).

---

## Phase 0: Setup (`phase/0-setup`)

Goal: a running skeleton with infra, schema, LLM adapter, config and eval harness, so Phase 1 is pure feature work.

### P0.1 Project docs
- CLAUDE.md, PLAN.md, IMPLEMENTATION.md, DECISIONS.md, PROGRESS.md, LEARNING.md, README.md (short: what it is, how to run, links to the docs).
- **Done when:** all docs exist and agree with each other.

### P0.2 Python tooling and dependencies
- Update `pyproject.toml`: description; dependency groups.
  - runtime: `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `sqlalchemy>=2`, `psycopg[binary]`, `alembic`, `pgvector`, `celery[redis]`, `redis`, `boto3`, `openai`, `httpx`, `pyyaml`, `structlog`, `argon2-cffi`, `pyjwt`, `python-multipart`, `typer`.
  - extraction group (installed in the worker image): `pdfplumber`, `pypdfium2`, `pytesseract`, `pillow`.
  - ml group: `sentence-transformers` (pulls torch; use the CPU wheel index).
  - dev: `ruff`, `mypy`, `pytest`, `pytest-asyncio`, `pytest-cov`, `pre-commit`, `types-PyYAML`.
- `ruff` config (line length 100, rules `E,F,I,UP,B,SIM,S` for basic security), `mypy` strict for `src/`, pytest markers `integration`, `eval`.
- `.pre-commit-config.yaml` (ruff, ruff-format, mypy), `.gitignore` (`.venv`, `.env`, `data/`, `__pycache__`, `node_modules`, `.mypy_cache`), `.env.example`.
- Check that torch and sentence-transformers have Python 3.14 wheels (D-018); fall back to 3.13 if not.
- **Done when:** `uv sync` succeeds; `uv run ruff check .`, `uv run mypy src` and `uv run pytest` all pass on the empty skeleton.

### P0.3 Package skeleton and config
- Create the folders from CLAUDE.md "Repository layout", each with `__init__.py`.
- `pkg/core/config.py`: `Settings(BaseSettings)`, covering DB URL, Redis URL, S3 endpoint and keys, JWT secret, provider API keys (`GROQ_API_KEY`, `OPENROUTER_API_KEY`), `OLLAMA_BASE_URL`, paths to `config/` and `playbooks/`.
- `pkg/core/logging.py`: structlog JSON logs with `request_id`, `tenant_id`, `document_id` bound in context.
- `config/models.yaml`: providers (base_url, api-key env var, region, supports_batch), tiers (each with `supports_json_schema`), embedding, reranker and prices (D-023). Sketch (the real file is the source of truth):
  ```yaml
  providers:
    groq:       {base_url: https://api.groq.com/openai/v1, api_key_env: GROQ_API_KEY, region: us}
    openrouter: {base_url: https://openrouter.ai/api/v1,   api_key_env: OPENROUTER_API_KEY}
    ollama:     {base_url: http://localhost:11434/v1,      api_key_env: null, region: local}
  tiers:   # VERIFY model ids against each provider's current catalogue
    bulk:  {provider: groq,   model: openai/gpt-oss-20b, temperature: 0}
    hard:  {provider: groq,   model: openai/gpt-oss-120b, temperature: 0}
    local: {provider: ollama, model: qwen3:4b}
    fallback: {provider: openrouter, model: <same family as bulk>}
  prices:  # USD per 1M tokens, date-stamped, from pricing pages
  ```
- `config/thresholds.yaml`: the PLAN §5 routing table.
- `pkg/__init__.py` `main()` → Typer CLI in `pkg/cli.py`: `config-check` now; `ingest`, `eval`, `seed` later.
- **Done when:** `Settings()` loads from `.env`; YAML configs load into Pydantic models with validation; unit test covers config loading.

### P0.4 Docker Compose infrastructure
- `docker-compose.yml` services: `postgres` (`pgvector/pgvector:pg17`, volume, healthcheck), `redis:7`, `s3` (`rustfs/rustfs`, D-024), `api` (profile `app`), `worker` (profile `app`), `ollama` (profile `local-llm`). Host ports are off the defaults (5433, 9100/9101, 8010) and bound to 127.0.0.1. `docker/postgres/init.sh` enables pgvector and creates the non-owner `ldip_app` role. The bucket is created by the S3 store code (P0.6), not by a compose job.
- `docker/worker.Dockerfile`: `python:3.14-slim` + `tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin libreoffice-writer-nogui` (or `libreoffice-core`) + `uv sync --group extraction --group ml` (torch CPU index).
- `docker/api.Dockerfile`: slim, no ML dependencies.
- **Done when:** `docker compose up -d postgres redis s3` turns healthy; `docker compose --profile app build` succeeds and the worker image shows Tesseract with `hin`, LibreOffice and torch (CPU). Starting api and worker as services needs code that arrives later (api in P0.11, Celery app in P1.2), so that check moves there. The api service was verified in P0.11; the worker check remains with P1.2.

### P0.5 Database schema, migrations and RLS
- `pkg/db/base.py` (DeclarativeBase, UUIDv7 PK mixin using Python 3.14's `uuid.uuid7`, `tenant_id` mixin, timestamps, constraint naming convention), `pkg/db/session.py` (engine as the app role; `tenant_session(engine, tenant_id)` runs `set_config('app.tenant_id', ..., true)`, the parameterised `SET LOCAL`), `pkg/db/models.py`.
- Core tables (first migration):
  - `tenants`, `users` (email, password_hash, role, tenant_id), `matters`, `matter_access` (ethical walls: deny list).
  - `documents` (matter_id, filename, mime, sha256, status, storage keys, page_count, doc_type), `document_stages` (document_id, stage, status, attempts, error, updated_at).
  - `pages` (document_id, page_no, is_scanned, width, height, text, words JSONB `[ {t, x0,y0,x1,y1, conf} ]`, min_ocr_conf, image_key).
  - `chunks` (document_id, clause_path, heading, header_text, text, page_start, page_end, bboxes JSONB, `tsv_en tsvector`, `tsv_simple tsvector`, `embedding vector(1024)`, embed_model).
  - `definitions` (document_id, term, definition_text, chunk_id), `cross_refs` (from_chunk_id, to_chunk_id, ref_text).
  - `llm_calls`, `audit_log` (append-only: insert-only grant, no update or delete).
  - Later phases add: `clauses`, `extractions`, `findings`, `finding_evidence`, `agent_runs`, `reviews`, `conversations`, `messages`.
- Built as specified, with these additions (D-026, D-027): `tsv_en` and `tsv_simple` are Postgres-computed (generated) columns, so enrichment only writes `embedding`; children of `documents` also carry `matter_id` so retrieval filters on it without a join; foreign keys include `tenant_id` (and `matter_id`) so a row can never point into another firm or matter; `chunks` has a `position`; `llm_calls` and `audit_log` store `matter_id`/`user_id` without foreign keys so the records outlive deletions.
- Indexes: HNSW on `chunks.embedding` (`vector_cosine_ops`), GIN on both tsvectors, `(tenant_id, matter_id)` B-trees, unique `(tenant_id, sha256)` on documents.
- RLS: `ENABLE` and `FORCE ROW LEVEL SECURITY` plus a `tenant_isolation` policy on every table, using the SQL function `app_tenant_id()` (unset means NULL means no rows). `tenants` is filtered by `id`. The app connects as `ldip_app` (no superuser, no BYPASSRLS, created by `docker/postgres/init.sh`); migrations run as `ldip_owner` via `MIGRATION_DATABASE_URL`. `ldip_app` gets SELECT only on `tenants` and INSERT/SELECT only on `audit_log` and `llm_calls`.
- **Done when:** `alembic upgrade head` on a fresh DB works; integration test proves that tenant A's session cannot read tenant B's rows (`SELECT` returns 0) and that `audit_log` rejects `UPDATE`. (Done, plus: writes into another firm are refused, no tenant means no rows, the setting does not leak through the connection pool, cross-firm foreign keys are refused, matter deletion cascades, and the migration reverses and reapplies. The tests build a throwaway database, so dev data is untouched.)
- **Open for P1.1:** logging in must find a user before a tenant is known, which row-level security blocks. Plan: a small `SECURITY DEFINER` function, or login by firm slug.

### P0.6 Object storage
- `pkg/storage/base.py` `ObjectStore` Protocol (`put`, `get`, `presigned_url`, `delete_prefix`) with `ObjectNotFoundError` and key validation; `s3.py` (boto3 → RustFS locally; `ensure_bucket()`; `S3_PUBLIC_ENDPOINT_URL` for browser links); `memory.py` fake for tests; `keys.py` (`{tenant}/{matter}/{document}/original.ext`, `pages/{n}.png`, `pages/{n}.preview.png`, built from ids only; D-028).
- `put` takes bytes. If P1.2 finds large uploads too heavy for memory, add a streaming variant then.
- **Done when:** integration test round-trips a file through the local S3 store; unit tests use the in-memory store. (Done: one shared contract test class runs against both stores; S3-only tests cover presigned downloads, unsigned requests being refused, and deleting more objects than one batch.)

### P0.7 LLM adapter
- `pkg/llm/client.py`: `LLMClient.complete(task, messages, output_model: type[BaseModel] | None, context: CallContext | None) -> LLMResult` (D-029).
  - Resolves task → tier → provider and model from `models.yaml`; builds an `openai.OpenAI(base_url=..., api_key=...)` per provider (cached).
  - Cost guards before every hosted call: `ALLOW_PAID_LLM_CALLS` switch, daily budget, per-call worst-case limit, per-task output cap.
  - Structured output per D-014: JSON-schema mode if supported, otherwise JSON mode plus a schema in the prompt; Pydantic validation; one repair retry.
  - Retries with backoff on 429/5xx; on repeated failure, falls over to the `fallback` tier.
  - Reasoning control per tier (provider parameter, e.g. Groq `reasoning_effort` for gpt-oss, or a `/no_think` prompt suffix for Qwen3 on Ollama). Verify against current provider docs.
  - Logs every call to `llm_calls` (with cost from `prices`).
- `pkg/llm/fake.py`: `FakeLLM` returning scripted responses keyed by prompt template, for deterministic tests.
- `pkg/llm/prompts/`: prompt templates as files with a version header; `render(name, **vars)`. Untrusted document text always goes inside clear delimiters (`<document>...</document>`) with an instruction that text inside is data.
- **Done when:** unit tests (FakeLLM and a fake SDK client) cover validation, the repair retry, truncation, fallback and the cost guards (done, 22 tests); `ALLOW_PAID_LLM_CALLS=true uv run pytest -m integration -k groq_smoke` makes one real call per test to the bulk tier and gets a validated Pydantic object, logged to `llm_calls` (run with approval on 2026-12-24 and passing); an Ollama smoke test runs when `--profile local-llm` is up (Ollama is not installed; optional).

### P0.8 Embedder and reranker interfaces
- `pkg/enrich/embedder.py`: `Embedder` Protocol; `BgeM3Embedder` (sentence-transformers, `normalize_embeddings=True`, batch size from config, CPU); `FakeEmbedder` (deterministic hash vectors).
- `pkg/retrieval/reranker.py`: `Reranker` Protocol; `BgeReranker` (CrossEncoder `BAAI/bge-reranker-v2-m3`); `FakeReranker`.
- Model weights are cached in a Docker volume (`HF_HOME`).
- **Done when:** integration test embeds 3 sentences (English + Hindi) and the Hindi/English paraphrase pair scores higher cosine similarity than an unrelated pair; time per batch is recorded in LEARNING.md. (Done in the worker container: 0.907 vs 0.454; 2.3 s per clause. The test runs only where `sentence-transformers` is installed; see PROGRESS.md for the command. Reranker scores are checked to lie on a 0 to 1 scale.)
- **Before Phase 1 ingestion:** choose how to speed up CPU embedding (smaller multilingual model, quantised BGE-M3, or a hosted embedding service), by measuring options against the same Hindi/English check.

### P0.9 Dev corpus and eval harness skeleton
- `data/` (gitignored): download a small public set (e.g. 20 CUAD contracts) plus 5 synthetic Indian contracts (lease, NDA, vendor agreement, employment, loan); include 2 scanned (print → scan or image-rendered) and 1 Hindi page.
- `scripts/fetch_dev_corpus.py` documents the source and licence of each file.
- `pkg/eval/`: dataset format (`questions.jsonl`: question, expected answer, doc, page; `labels.jsonl`: doc, playbook item, present, value, severity); metric functions (recall, precision, F1, top-k hit rate, citation exactness, ECE); runner `uv run legal-document-intelligence-platform eval --suite toy` that prints a table and writes `eval_runs/<timestamp>.json`.
- Built as specified, with these additions (D-033): CUAD sample chosen with a fixed seed; synthetic contracts generated by script (not hand-written) with planted facts in `.truth.json`; the generator runs in the worker image. Only `--suite toy` exists so far; the dev corpus is not yet a suite (labels come in Phase 1/2).
- **Done when:** the harness runs on a hand-made toy set of 10 questions with stubbed answers and prints metrics.

### P0.10 Cost model
- `scripts/cost_model.py`: inputs = prices from `models.yaml`, measured tokens per page (from P0.7 smoke runs), pages per doc, findings per doc, human share, reviewer hourly rate; outputs Lean/Base/Premium per document and the sensitivity table, in USD and INR.
- Built as specified: scenarios Lean/Base/Premium differ in findings per document, share sent to the challenger agent, share read by a human, chat questions and which tasks use the `hard` tier. Result and assumptions are in PROGRESS.md (2026-12-24). Re-run after Phase 1 and 2 replace each assumption with a measurement.
- **Done when:** the script runs and its output is pasted into PROGRESS.md with the date and price sources.

### P0.11 Minimal API and frontend shells
- `pkg/api/main.py`: FastAPI app, `/health` (checks DB, Redis, S3), CORS for the Vite dev server, request-id middleware, error handler.
- `frontend/`: `pnpm create vite` (react-ts), Tailwind + shadcn/ui init, React Router, TanStack Query, a health page calling `/health`; `pnpm gen:api` script using `openapi-typescript`.
- Built as specified, with these additions (D-034): the API port is 8010 and uses uvicorn (not `fastapi dev`); `/health` returns 503 with the full report when degraded; the app creates the bucket at startup; the frontend is pinned to TypeScript 5.9; API address is `http://127.0.0.1:8010` (override with `VITE_API_URL`). shadcn/ui is initialised with button, card and badge only; add components as needed.
- **Done when:** `/health` returns green; the frontend shows it.

**Phase 0 gate:** compose up works; migrations apply; RLS test passes; FakeLLM and Groq smoke tests pass; eval harness runs on the toy set; cost model produced; Phase 1+ re-estimated in PLAN.md.

---

## Phase 1: Ingest and chat (`phase/1-ingest-chat`)

### P1.1 Auth and tenancy
- `pkg/core/security.py`: argon2 hash and verify, JWT encode and decode (access 15 min, refresh 7 d), `Principal(user_id, tenant_id, role)`.
- `pkg/api/deps.py`: `get_principal`, `get_tenant_session` (DB session with RLS context), `require_role(...)`.
- Routers: `POST /auth/login`, `POST /auth/refresh`, `GET /me`; admin seed CLI `seed --tenant --admin-email`.
- Matter access check includes ethical walls.
- **Done when:** tests cover login, expired token, role denial, and a user blocked from a walled matter.

### P1.0 Decide embedding speed (before ingestion)
- Measure on the dev corpus: BGE-M3 with batching and thread tuning, an int8-quantised BGE-M3, a smaller multilingual model, and a hosted embedding service (privacy trade-off, D-021). Pick one with recall numbers from the eval harness; record it as a decision. Also make the page classifier treat unreadable text layers (`(cid:N)`, garbage ratio) as "needs OCR" (D-033).
- **Done when:** a decision is logged with measured speed and quality.

### P1.2 Intake
- `POST /matters/{id}/documents` (multipart, many files): stream to S3 storage, compute SHA-256, dedup per tenant (return the existing doc), create `documents` row, write audit log, enqueue `pipeline.start(document_id)`.
- Allowed MIME types: PDF, DOCX, PNG/JPEG/TIFF; size limit from config. (Virus scan: ClamAV container is a Phase 4 item; leave a hook.)
- `pkg/workers/celery_app.py`: queues, routing, `acks_late=True`, `task_reject_on_worker_lost=True`, retry policy.
- `pkg/workers/pipeline.py`: chain `normalize → extract → parse → enrich → index`, each a task that calls the idempotent stage function and updates `document_stages`.
- **Done when:** uploading the same file twice yields one document; killing a worker mid-stage and restarting completes the document without duplicate rows.

### P1.3 Normalisation (format → PDF + page images)
- DOCX → PDF via `soffice --headless --convert-to pdf` (subprocess with timeout); images → single-page PDF (Pillow).
- Render every page to PNG at 300 DPI with pypdfium2 → S3 storage (`pages/{n}.png`); also a 1200 px preview for the UI.
- **Done when:** a DOCX, a JPEG and a PDF each produce correct page counts and images.

### P1.4 Text extraction and page classification
- For each page: pdfplumber `extract_words(keep_blank_chars=False, use_text_flow=True)` → words with boxes. Classify as **scanned** if text-layer characters < threshold (e.g. 50) or the text is garbage (ratio of valid dictionary-ish tokens).
- Scanned pages: Tesseract `image_to_data(lang=config, config='--psm 3')` → words, boxes (scaled to PDF points), confidence; drop conf `-1` rows; `min_ocr_conf` = 5th percentile of word confidences (more robust than the absolute minimum).
- Store `pages.text` (words joined in reading order, with line breaks) and `pages.words`.
- `OcrEngine` Protocol so RapidOCR or Docling can be compared later.
- **Done when:** on the dev corpus, born-digital pages skip OCR, scanned pages get OCR with confidences, and the Hindi page yields Devanagari text. Measure CER on 5 hand-transcribed pages and record it.

### P1.5 Structure parsing
- `pkg/parse/structure.py`: detect headings and numbered clauses with regexes over lines (`^\d+(\.\d+)*`, `^\([a-z]\)`, `^(Article|Clause|Section|Schedule|Annexure)\b`) plus layout cues (font size and bold from pdfplumber `chars`, indentation, x0).
- Build a clause tree → each node has `clause_path` ("14.2"), heading, text, page span and word boxes.
- LLM assist (bulk tier) only for ambiguous regions: given the lines, return the boundaries as JSON.
- `pkg/parse/definitions.py`: patterns like `"X" means`, `"X" shall mean`, `(the "X")` → definitions table.
- `pkg/parse/xrefs.py`: `(Clause|Section|Schedule) \d+(\.\d+)*` → resolve to chunk IDs.
- Tables: pdfplumber `extract_tables` on born-digital pages, stored as markdown in chunk text.
- **Done when:** on 10 labelled dev contracts, clause boundary F1 is measured (target ≥ 0.90 by end of phase); definitions and xrefs resolved on the synthetic contracts.

### P1.6 Chunking and enrichment
- One chunk per leaf clause (merge tiny siblings, split huge clauses at paragraph boundaries, max ~800 tokens). `header_text` = `"{doc title} | {parties} | Clause {path}, {heading} | pp. {a}-{b}"`.
- Document metadata extraction (bulk tier → Pydantic `DocMeta`: title, doc_type, parties, effective date, governing law) from the first pages plus the signature block.
- Embeddings: `BgeM3Embedder` on `header_text + "\n" + text`, in batches; fill `tsv_en` and `tsv_simple` with `to_tsvector`.
- Summaries (clause → section → document) are generated lazily in Phase 1, eagerly in Phase 2.
- **Done when:** every dev document has chunks with embeddings and tsvectors; re-running enrich is a no-op (idempotent).

### P1.7 Hybrid retrieval and rerank
- `pkg/retrieval/search.py`: given `(tenant, matter, query)`, run in **one SQL statement with the tenant and matter filter inside**: (a) dense top-50 by cosine, (b) FTS top-50 by `ts_rank` over `tsv_en` and `tsv_simple` (`websearch_to_tsquery`); fuse by RRF `score = Σ 1/(60 + rank)`.
- Rerank the top 30 with `BgeReranker` → keep the top 8 (config).
- Context expansion: attach definitions for defined terms appearing in the kept chunks; follow xrefs one hop; always include the chunk's header.
- **Done when:** eval "gold clause in top 10" is reported on the dev question set (target ≥ 95%); a test proves another matter's chunks never appear.

### P1.8 Question router
- `pkg/retrieval/router.py`: bulk-tier classification → `lookup|aggregate|summary|risk|compare` with a confidence; low confidence → `lookup`. In Phase 1 only `lookup` and `summary` are implemented; the others return "coming in Phase 2/3".

### P1.9 Cited answer generation and verifier
- `pkg/chat/answer.py`: prompt (hard tier) with the numbered context chunks; required output `Answer{ sentences: [ {text, citations: [ {chunk_id, page, quote} ]} ], not_found: bool }`.
- `pkg/chat/verify.py`: normalise (Unicode NFKC, collapse whitespace, de-hyphenate line breaks, unify quotes) and check each `quote` is a substring of the cited page's text; map the quote to word boxes for highlighting. If any check fails → one regeneration with the failing quotes named → else drop the unsupported sentences and mark the answer "partially verified".
- If no chunk passes a reranker-score floor → `not_found` answer without calling the LLM.
- Store `conversations`/`messages` scoped to a matter; log the retrieved chunk IDs in `llm_calls`.
- `POST /matters/{id}/chat` (Server-Sent Events streaming of the final verified answer).
- **Done when:** citation exactness ≥ 99% and "not found" rate on unanswerable questions measured on the dev set; p95 latency measured.

### P1.10 Frontend: upload, documents, chat
- Login, matter list, upload with per-document stage progress (poll `/documents/{id}`), document viewer (react-pdf + highlight overlay from word boxes), chat panel where clicking a citation jumps to the page and highlights the quote.
- **Done when:** the end-to-end demo works on the dev corpus in the browser.

**Phase 1 gate:** citations ≥ 99% verbatim; gold clause in top 10 ≥ 95% on the dev set; results recorded in PROGRESS.md.

---

## Phase 2: Extraction and risk (`phase/2-extraction-risk`)

### P2.1 Playbook format and loader
- `playbooks/<doc_type>/v1.yaml`, for example:
  ```yaml
  id: commercial_contract
  version: 1
  items:
    - id: termination_notice
      question: "What notice period is required to terminate for convenience?"
      output: {type: duration_days}
      rule: "value < 30"
      severity: high
      absence_sweep: true
      area: exit_and_control
  ```
- `pkg/risk/playbook.py`: Pydantic schema, loader, tenant overrides, version pinning.
- `pkg/risk/rules.py`: a safe expression evaluator (a small AST whitelist: comparisons, and/or, numbers, field names; no `eval`).

### P2.2 Extraction runner
- Group playbook items into ~8 prompt groups by area; each group reads the relevant chunks (retrieved by item question plus clause-type filter) or the whole document if small.
- Output per item: `{present, quote, page, normalized_value, confidence}`; `present=true` requires a quote, verified like chat citations.
- Use Groq batch mode for bulk runs where available (cheaper, async; needs the paid Developer plan, see D-022).
- Store into `extractions` (with playbook version, model, llm_call_id).

### P2.3 Absence sweep
- For items extracted as `absent` with `absence_sweep: true`: a second pass with a different prompt over **all** chunks including schedules and annexures (map-reduce over chunk batches). Only a double-absent result becomes a "missing clause" finding.

### P2.4 Cross-checks
- Within a document: governing law vs seat vs jurisdiction; amounts in words vs figures; date consistency; defined-term usage vs definition.
- Across a matter: amendments and side letters override terms (link documents by parties and reference; the later date wins, flagged for review).

### P2.5 Findings and timeline
- `findings` (type, severity, area, explanation, suggested_action, confidence_raw, status, playbook_version) + `finding_evidence` (document, page, quote, boxes).
- Deadline extraction → `timeline_events` (notice windows, renewal dates, cure periods) and an API for the timeline view.
- Router paths `aggregate` (SQL over `extractions`) and `risk` (stored findings) now work in chat.

### P2.6 Frontend: findings and timeline
- Findings list per document and matter (filter by severity and area), finding detail with highlighted evidence, timeline view.

**Phase 2 gate:** recall ≥ 90% on high-severity clause types against the labelled set (dev labels until lawyer gold labels arrive).

---

## Phase 3: Review and confidence (`phase/3-review-confidence`)

### P3.1 Confidence features
- Per finding: `min_ocr_conf` of evidence pages, model self-confidence, agreement count across passes, verbatim check result, rule margin (normalised distance to the threshold). Stored as a feature vector.
- Initial score = conservative fixed weights (config); a failed verbatim check caps it at 0.3.

### P3.2 Review agents
- `pkg/review/agents/`: `verifier` (bulk: re-extract from cited pages with a different prompt), `challenger` (hard: search for overriding clauses, carve-outs, amendments; thinking on), `context` (bulk: gathers definitions, xrefs, related docs), `briefing` (hard: writes the reviewer card). Each is a plain function over an `AgentContext`, logged to `agent_runs`.
- No tools that touch the network or DB writes; agents get read-only, matter-scoped retrieval functions passed in explicitly.

### P3.3 Routing
- `pkg/review/routing.py`: apply `thresholds.yaml` by severity → `auto_published | agent_review | human_required`; critical → always human; audit sampling at the configured rates.

### P3.4 Human review UI and API
- Queue ordered by severity → deadline → age; card shows the page image with highlights, value, agent notes, suggested verdict; actions confirm / edit / reject (reason code) / escalate; optional two-reviewer rule for critical findings.
- `reviews` table (reviewer, verdict, edits, reason, time spent); the human verdict is final and overrides agents.

### P3.5 Calibration and learning loop
- `pkg/review/calibration.py`: fit isotonic regression (scikit-learn) of raw score → P(correct) on verdicts per severity; report ECE; scheduled monthly refit (Celery beat); falls back to fixed weights when there are fewer than N verdicts.
- Agreement tracking per clause type; relax sampling when agreement is > 98% over ≥ 200 findings.
- Weekly metrics: auto-resolution rate, override rate, false-accept rate, minutes per review, oldest queue item.

**Phase 3 gate:** ≤ 1% wrong high-severity findings auto-published; ≥ 60% resolved without a human.

---

## Phase 4: Harden and prove (`phase/4-harden-prove`)

- P4.1 Choose the cloud (open question 5); IaC (Terraform), managed Postgres with pgvector, object storage, secrets manager.
- P4.2 OIDC/SSO + MFA via the `AuthProvider` interface (Keycloak or the firm's identity provider).
- P4.3 Per-tenant encryption keys (KMS envelope encryption for stored files).
- P4.4 Audit log export, full matter deletion and legal hold, retention schedule.
- P4.5 ClamAV scanning on upload; network egress lock-down for workers.
- P4.6 Observability: OpenTelemetry traces, metrics dashboard (cost per document, latency, queue depth).
- P4.7 Security policy, DPA template, pen-test prep; DPDP Act review with counsel.
- P4.8 Design-partner pilots: time-saved study (30 manual vs 30 assisted), price tests.

**Phase 4 gate:** measured hours saved; three design partners willing to pay.
