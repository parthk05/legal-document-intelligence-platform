# DECISIONS.md: Decision log

Every significant technical decision, why it was made, and what we gave up. Newest entries go at the bottom. Never delete an entry: if a decision changes, add a new one and mark the old one `Superseded by D-xxx`.

**Template**

```
## D-xxx: Title
- Date: YYYY-MM-DD · Status: Accepted | Superseded by D-yyy | Proposed
- Decided by: user / Claude (recommended) / both
- Context: what problem forced a choice
- Decision: what we chose
- Alternatives considered: and why not
- Consequences: what this makes easy or hard; when to revisit
```

---

## D-001: Local-first development, choose a cloud later
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Context: The source plan assumed one cloud (AWS Textract or Azure DI, managed KMS). The user is building solo and wants minimal cost while learning.
- Decision: Run everything locally in Docker Compose (Postgres + pgvector, Redis, MinIO, workers, optional Ollama). Every external service sits behind an interface (`ObjectStore`, `OcrEngine`, `LLMClient`, `Embedder`) so the cloud swap is a config change plus an adapter.
- Alternatives: AWS Mumbai (recommended at the time for Textract, KMS and Bedrock), Azure Central India, GCP Mumbai.
- Consequences: Zero cloud bill during the build; no managed OCR, so OCR quality on poor scans depends on Tesseract. Cloud choice becomes open question 5 and must be settled before Phase 4 (per-tenant KMS, deployment).

## D-002: Open-source models via our own OpenAI-compatible adapter
- Date: 2026-12-20 · Status: Accepted · Decided by: user (provider strategy), Claude (adapter design)
- Context: The source plan priced Claude Haiku/Sonnet. The user wants the lowest possible model cost using open models such as Qwen from Groq or similar providers.
- Decision: A thin `LLMClient` over the official `openai` Python SDK with a per-provider `base_url`. Providers: **Groq** (primary: fast, cheap, batch API), **OpenRouter or DeepInfra** (fallback, wider catalogue), **Ollama** (local dev and offline tests; small Qwen models on CPU). Tasks map to tiers in `config/models.yaml` (`bulk`, `hard`, `local`, `embed`), never to model IDs in code. Every call is logged to `llm_calls`.
- Alternatives: LiteLLM (more abstraction, hides provider-specific features like batch and reasoning settings); OpenRouter only (a middleman sees the data and adds a markup); Claude API (higher cost, the user's preference is open models).
- Consequences: Cheap and swappable, and self-hosting for large clients becomes possible later. But: open models can be weaker on subtle legal reasoning, so the eval harness must drive model choice per task; Groq's catalogue rotates, so model IDs must be verified against the provider's current list in Phase 0 and re-checked; structured-output support varies by model (see D-014). Qwen3 models have a "thinking" mode that must be set explicitly per task (off for bulk extraction, optionally on for the challenger agent).

## D-003: Celery + Redis for the pipeline; workers run in Docker
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Context: Need a job queue for the six-stage ingestion pipeline and the risk and review jobs.
- Decision: Celery 5 with a Redis broker and result backend. Separate queues: `ingest`, `ocr`, `enrich`, `risk`, `review`, so OCR backlogs don't starve chat-adjacent work. Stage state lives in Postgres (`document_stages` table); tasks are idempotent and retry-safe.
- Alternatives: Temporal (durable workflows, better for long human waits, much more infrastructure); Dramatiq/arq (lighter, smaller ecosystem).
- Consequences: Celery does not officially support Windows (the user's OS), so workers always run in a Linux container; the API can run natively or in Docker. Long human-review waits are modelled as DB states, not as waiting tasks. Revisit Temporal if agent workflows get long and branchy.

## D-004: React + Vite + TypeScript SPA for the frontend
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Decision: React + Vite + TS, TanStack Query (server state), React Router, Tailwind + shadcn/ui, react-pdf (PDF.js) for page rendering and evidence highlight overlays, `openapi-typescript` to generate API types from FastAPI's OpenAPI schema, pnpm.
- Alternatives: Next.js (SSR not needed for a logged-in B2B tool); Streamlit (would be rewritten for the reviewer UI).
- Consequences: Two languages in the repo. FastAPI serves the API only; the SPA is served by Vite in dev and as static files later.

## D-005: BGE-M3 embeddings + bge-reranker-v2-m3, CPU by default
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Context: Pilot has Hindi and regional-language scans; the dev machine is CPU-only.
- Decision: `BAAI/bge-m3` (1024-dim dense vectors, multilingual, 8k-token input) via `sentence-transformers`; `BAAI/bge-reranker-v2-m3` cross-encoder for reranking. Behind an `Embedder` / `Reranker` interface. Embedding runs in batched Celery tasks.
- Alternatives: Qwen3-Embedding/Reranker (same family as the LLM, strong benchmarks); hosted embedding APIs (no local compute, but data leaves the machine).
- Consequences: Slow on CPU, so (a) embed in background batches, (b) rerank depth is configurable (default top 30 → keep 8) to keep p95 chat under 10 s, (c) a hosted BGE-M3 endpoint can be switched on through config. Changing the embedding model later means re-embedding everything, so the model name and version are stored on each chunk.

## D-006: pdfplumber + pypdfium2 instead of PyMuPDF
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Context: The source plan named PyMuPDF, which is AGPL-3.0 (or a paid commercial licence). AGPL's network clause is a problem for a closed SaaS.
- Decision: `pdfplumber` (MIT) for text-layer words with bounding boxes; `pypdfium2` (Apache-2.0/BSD) for rendering page images (OCR input and the reviewer UI).
- Alternatives: PyMuPDF + Artifex licence; Docling (MIT, heavier on CPU; kept as a Phase 1 experiment for tables and layout).
- Consequences: Somewhat slower extraction, irrelevant at pilot scale. Licence check is now a standing rule in CLAUDE.md.

## D-007: Tesseract OCR behind an `OcrEngine` interface
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude (follows from D-001 and the CPU-only machine)
- Decision: Tesseract 5 (Apache-2.0) via `pytesseract.image_to_data` for word boxes and per-word confidence; language packs `eng+hin` first, regional packs (`mar`, `ben`, `tam`, ...) added as the pilot mix requires. Installed in the worker Docker image. Pages render at 300 DPI.
- Alternatives: RapidOCR/PaddleOCR (often more accurate, heavier); managed OCR (conflicts with local-first).
- Consequences: Word confidence feeds the confidence score directly. Weak-page fallback to a second engine is a Phase 1 experiment (see PLAN §7).

## D-008: Built-in JWT auth now, OIDC/SSO in Phase 4
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Decision: `users` table, argon2 password hashes (`argon2-cffi`), short-lived access JWT (15 min) plus a refresh token; claims carry `tenant_id`, `user_id` and `role`. An `AuthProvider` interface lets Keycloak or a firm's identity provider plug in later.
- Alternatives: Keycloak from day one (heavy on a CPU laptop).
- Consequences: SSO and MFA, which larger firms require, are deferred to Phase 4 and must not be forgotten.

## D-009: Keep the package name `legal_document_intelligence_platform`
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Consequences: Longer imports. Fine.

## D-010: One Postgres for everything, hybrid search with RRF
- Date: 2026-12-20 · Status: Accepted · Decided by: plan + Claude
- Decision: PostgreSQL 17 with `pgvector` (HNSW index, cosine) for dense vectors and built-in full-text search for keywords. Two `tsvector` columns: `english` config (stemming) and `simple` config (works on Hindi and other tokens without stemming). Results fused with **Reciprocal Rank Fusion** (k = 60), then reranked.
- Alternatives: a separate vector DB (Qdrant/Weaviate) or Elasticsearch/OpenSearch for BM25. One DB means one backup, one RLS model and joins between vectors and structured facts.
- Consequences: Revisit past ~10M chunks. Postgres `ts_rank` is not true BM25; acceptable for now, and the eval decides whether a BM25 extension (e.g. ParadeDB `pg_search`) is worth it.

## D-011: SQLAlchemy 2.0 + psycopg 3 + Alembic
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude (recommended)
- Decision: SQLAlchemy 2.0 typed ORM (sync sessions in workers, async in the API), psycopg 3 driver, Alembic migrations, `pgvector` SQLAlchemy type.
- Alternatives: SQLModel (thinner, less mature for complex models); raw SQL.
- Consequences: RLS is set per transaction with `SET LOCAL app.tenant_id = ...` in a session hook.

## D-012: S3 API for object storage (MinIO locally)
- Date: 2026-12-20 · Status: Accepted; the MinIO part is superseded by D-024 (the S3 API decision stands) · Decided by: Claude
- Decision: `ObjectStore` interface implemented with `boto3` against MinIO. Key layout: `{tenant_id}/{matter_id}/{document_id}/original.ext`, `/pages/{n}.png`, `/derived/...`.
- Consequences: Moving to S3, R2 or Azure Blob (through an S3 gateway) is a config change.

## D-013: Convert DOCX to PDF with LibreOffice for page citations
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude
- Context: DOCX files have no fixed pages, but citations need page numbers and page images.
- Decision: Convert DOCX → PDF with headless LibreOffice in the worker container, then process it as a born-digital PDF. Keep the original DOCX.
- Consequences: Page numbers follow LibreOffice's rendering and can differ slightly from Word's. Documented as a known limitation.

## D-014: Structured LLM output = Pydantic validation + one repair retry
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude
- Decision: Every extraction prompt declares a Pydantic output model. Request JSON-schema or JSON mode where the provider/model supports it; always validate with Pydantic; on failure, retry once with the validation error appended; then mark the item `extraction_failed` (which routes to a human, never silently dropped). Extraction calls get **no tools**.
- Alternatives: `instructor` library (good, but another abstraction while learning); free-text parsing.
- Consequences: Uniform, testable outputs. Needs a schema-support flag per model in `config/models.yaml`.

## D-015: Own `llm_calls` table instead of an LLM-observability product (for now)
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude
- Decision: Log provider, model, region, prompt template + version, prompt hash, full prompt (or a pointer to it), retrieved chunk IDs, output, tokens, latency and cost to Postgres. Meets the plan's reproducibility requirement.
- Alternatives: Langfuse self-hosted (nice UI, needs ClickHouse and more containers).
- Consequences: Revisit when we need dashboards (Phase 3).

## D-016: Python tooling: uv, ruff, mypy, pytest, pre-commit
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude
- Decision: `uv` (already in use) for env and deps; `ruff` for lint and format; `mypy --strict` on `src/`; `pytest` with markers `integration` and `eval`; `pre-commit` running ruff and mypy.

## D-017: Git workflow: branch per phase, the user commits, pushes and merges
- Date: 2026-12-20 · Status: Accepted · Decided by: user
- Decision: Branches `phase/0-setup` … `phase/4-harden-prove`. Claude creates and switches branches and edits files, but **never commits, pushes or opens or merges PRs**. The user reviews, commits, raises the PR and approves it into `main`.
- Consequences: Claude ends each session with a change summary and a suggested commit message.

## D-018: Stay on Python 3.14 (fallback 3.13)
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude
- Context: The project was initialised with 3.14. Some ML and native dependencies lag new Python releases.
- Decision: Keep 3.14. If a required dependency (torch, sentence-transformers, Celery, pytesseract) has no 3.14 wheels, drop to 3.13 and log it here.

## D-019: Playbooks and rule packs as versioned YAML in the repo
- Date: 2026-12-20 · Status: Accepted · Decided by: plan
- Decision: `playbooks/<doc_type>/<version>.yaml` with items (id, question, output schema, rule expression, severity, absence-sweep flag). Tenant overrides layer on top. Each finding stores the playbook ID and version. Rule expressions are evaluated by a small safe evaluator (no `eval`).

## D-020: Recompute the cost model for open models
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude
- Context: Section 7 of the source plan priced Claude Haiku/Sonnet and Textract; those figures no longer apply.
- Decision: Phase 0 task: build `docs/cost_model.py` (or a notebook) that takes current provider prices (from the providers' pricing pages, date-stamped), token counts measured on dev documents and the human-review share, and outputs Lean/Base/Premium cost per document. The finding from the source plan still holds: **human review dominates cost**, so calibration matters more than model price.

## D-021: Synthetic and public data only until client consent
- Date: 2026-12-20 · Status: Accepted · Decided by: Claude (follows from security principles)
- Context: Groq and most cheap hosts process outside India; law-firm documents are privileged.
- Decision: Development uses public contracts (e.g. CUAD) and synthetic Indian contracts. Real client documents go to a hosted provider only after written consent and a check of the provider's retention and training terms; otherwise they run on local or self-hosted models.
- Consequences: Feeds open question 3 in PLAN.md.

## D-022: Lowest-cost development, and gpt-oss for the Groq tiers
- Date: 2026-12-21 · Status: Accepted (updates the model choice in D-002) · Decided by: user (minimal cost), Claude (models)
- Context: The user wants cost as low as possible. Groq's deprecations page lists `qwen/qwen3-32b` as shut down on 2026-07-17, with `openai/gpt-oss-120b` as the replacement.
- Decision: `bulk` = `openai/gpt-oss-20b` ($0.17 in / $0.36 out per 1M tokens), `hard` = `openai/gpt-oss-120b` ($0.33 / $0.71). Prices from Groq's models page, 2026-12-21. Develop on Groq's free plan; unit tests use FakeLLM and never call a provider.
- Alternatives: `qwen/qwen3.8-27b` ($0.80 / $4.00, preview only); Ollama alone (free, but slow on a CPU laptop with 15 GB RAM).
- Consequences: The free plan is rate-limited and has no batch mode. Check the account's own limits page before planning bulk runs. D-021 (no real client documents) still applies.

## D-023: Two kinds of configuration, both validated strictly
- Date: 2026-12-21 · Status: Accepted · Decided by: Claude
- Context: Secrets must stay out of git, while model and threshold choices should be reviewed in git.
- Decision: Secrets and per-machine values come from environment variables or `.env` (`Settings`, secrets as `SecretStr`). Models, prices and thresholds come from `config/*.yaml`, loaded into Pydantic models that reject unknown keys, unknown providers, missing tiers or severities, and hosted models without a price. `supports_json_schema` is set per tier (model), not per provider, following D-014, and starts `false`.
- Alternatives: Plain dictionaries (typos fail late or silently); everything in environment variables (no history, awkward for nested tables).
- Consequences: A new config key needs a matching model field.

## D-024: RustFS instead of MinIO for local object storage
- Date: 2026-12-23 · Status: Accepted (replaces the MinIO choice in D-012) · Decided by: Claude (recommended)
- Context: MinIO's community edition is discontinued: Docker Hub no longer serves `minio/minio`, the quay.io image is stuck on a 2025 release, and the upstream repository is archived. It is also AGPL, which CLAUDE.md says to avoid in the shipped backend.
- Decision: `rustfs/rustfs` (Apache-2.0, S3-compatible, one container) in Docker Compose. Our code uses only the S3 API through boto3 behind `ObjectStore`, so nothing else depends on it. Production uses a cloud S3-compatible service (Phase 4).
- Alternatives: SeaweedFS (Apache-2.0, more mature, more moving parts to configure); Garage (AGPL); an unofficial MinIO rebuild (unmaintained AGPL code).
- Consequences: RustFS is young; if it misbehaves, switch the compose image (SeaweedFS is the fallback). Only basic operations are verified so far (put, get, presigned URL, delete). Revisit when `ObjectStore` is built in P0.6.

## D-025: Host ports and role setup for local infra
- Date: 2026-12-23 · Status: Accepted · Decided by: Claude
- Context: This machine already uses ports 5432, 8000, 9000 and 9001 for other projects.
- Decision: Compose publishes Postgres on 5433, S3 on 9100/9101 and the API on 8010 (Redis stays on 6379), always bound to 127.0.0.1 and overridable in `.env`. Postgres runs with an owner role (`ldip_owner`, used for migrations) and a separate `ldip_app` role without superuser or BYPASSRLS, created by `docker/postgres/init.sh`, so row-level security applies to the app. Compose supplies dev-only default passwords.
- Consequences: Init scripts run only when the data volume is first created, so changing a password later needs `docker compose down -v` (erases local data).

## D-026: Tenant isolation: forced RLS, a tenant function, and composite foreign keys
- Date: 2026-12-24 · Status: Accepted · Decided by: Claude (recommended)
- Context: Principle 6 requires isolation that survives a forgotten `WHERE tenant_id = ...`. Row-level security alone leaves two gaps: foreign-key checks ignore it, and an unset or stale tenant setting must not mean "all rows".
- Decision: (1) every table has `ENABLE` and `FORCE ROW LEVEL SECURITY` and one `tenant_isolation` policy; (2) the policy calls `app_tenant_id()`, which maps an unset or empty setting to NULL, so nothing matches; (3) the setting is applied per transaction with `set_config(..., true)` in `tenant_session`; (4) foreign keys between firm-owned tables include `tenant_id` (and `matter_id` for document children), so the database refuses a reference into another firm or matter; (5) the app connects as `ldip_app`, with INSERT and SELECT only on `audit_log` and `llm_calls`; (6) a unit test fails if a table with `tenant_id` is not in the migration's RLS list, and an integration test checks the policy state in Postgres.
- Alternatives: schema or database per tenant (heavy to migrate and to query across); filters in application code only (one missed filter leaks); one policy per command (more to get wrong).
- Consequences: Superusers always bypass RLS, so the app must never connect as one. Login must locate a user before the tenant is known, which needs a `SECURITY DEFINER` function or login by firm slug (decide in P1.1). `llm_calls` and `audit_log` carry `matter_id` and `user_id` without foreign keys so they outlive deletions; matter deletion (P4.4) must remove `llm_calls` rows by `matter_id`, because they contain prompts with document text.

## D-027: Postgres-generated search vectors; text-with-CHECK enums; UUIDv7 keys
- Date: 2026-12-24 · Status: Accepted · Decided by: Claude
- Decision: `chunks.tsv_en` and `tsv_simple` are `GENERATED ALWAYS ... STORED` from `header_text || ' ' || text`, so they cannot go stale and no code has to fill them (the header is searchable on purpose). Enumerations are text columns with CHECK constraints, since native Postgres enums are awkward to change. Primary keys are UUIDv7 from Python 3.14's `uuid.uuid7` (time-ordered, which suits B-tree indexes).
- Consequences: Changing the text-search configuration means a migration that rewrites the table. Embeddings are still written by the enrich stage.

## D-028: Storage keys built from ids only; strict prefix deletes; separate address for download links
- Date: 2026-12-24 · Status: Accepted · Decided by: Claude
- Decision: Keys are `{tenant_id}/{matter_id}/{document_id}/original{ext}` and `.../pages/{n}.png` (plus `.preview.png`), built only from ids and a validated short extension; the uploaded file name stays in the database. Keys with `..`, empty parts or a leading `/` are refused. `delete_prefix` accepts only a folder ending in `/` (so `a/b/` cannot delete `a/bc/`) and refuses an empty prefix (which would erase the bucket). The S3 store can sign download links against `S3_PUBLIC_ENDPOINT_URL`, because the address the server uses (`s3:9000` in Docker) differs from the one a browser can reach.
- Alternatives: keep the original file name in the key (user-controlled text in paths); a flat key space (no cheap per-firm or per-matter deletion or encryption).
- Consequences: Matter deletion (P4.4) is one prefix delete plus database deletes. Per-tenant keys (P4.3) can map to the first path segment. Presigned links are bearer links: anyone holding one can read the object until it expires, so keep expiry short (default 5 minutes) and never log them.

## D-029: Tasks map to tiers; cost guards in the client (refines D-002)
- Date: 2026-12-24 · Status: Accepted · Decided by: user (use-case-specific models, approval before spending), Claude (design)
- Context: The user wants each use case to run on the cheapest suitable model, and no spending without approval.
- Decision: Code calls `LLMClient.complete(task, ...)`. `config/models.yaml` maps each task to a tier (a model), a hard cap on answer length and a reasoning effort, so the model for one job changes in one line (PLAN.md lists the current mapping). The client refuses hosted calls unless `ALLOW_PAID_LLM_CALLS=true` (default false), refuses once a day's spend reaches `limits.daily_budget_usd` ($0.50), and refuses a call whose worst case (estimated prompt plus the full answer cap) exceeds `limits.max_cost_per_call_usd` ($0.02). A truncated answer is an error and is not retried; a malformed answer gets exactly one repair attempt. If the provider fails after the SDK's own retries, one attempt goes to the `fallback` tier when it uses a different provider. `supports_json_schema` starts false (JSON mode with the schema in the prompt) and is switched on per tier only after a live call proves it; the 2026-12-24 smoke test proved it for `bulk` (`gpt-oss-20b`), `hard` is still unproven. Every attempt, including failures, is written to `llm_calls` with its cost.
- Alternatives: model names in code (hard to change, easy to overspend); one global tier per size (cannot tune a single job); LiteLLM (D-002).
- Consequences: The daily budget is per firm, because it is read from `llm_calls` through row-level security. Cost estimates use 3 characters per token, which is pessimistic on purpose. Revisit task-to-tier choices with the eval harness (P0.9 onwards). The `fallback` model ID and price are unverified placeholders.

## D-030: Gemini as a candidate provider, behind the same adapter
- Date: 2026-12-24 · Status: Proposed (provider registered, no task uses it) · Decided by: user (explore Gemini for cheaper or better models), Claude (how)
- Context: Google offers a free tier and cheap Flash-Lite models, with an OpenAI-compatible endpoint, so our adapter can call it with a config change. The user supplied `GOOGLE_API_KEY`. Findings from Google's docs and the live model list (2026-12-24): the live list shows many models, including `gemini-2.5-flash-lite`, `gemini-3.1-flash-lite` and `gemini-3.5-flash-lite`; the pricing page lists `gemini-2.5-flash-lite` at about $0.10 input / $0.40 output per 1M tokens (from a summary, unverified), compared with $0.17 / $0.36 for `gpt-oss-20b`; thinking tokens are billed as output; several Gemini 3.x Flash prices double on 2027-01-01; **free-tier content "is used to improve our products", paid-tier content is not**; free-tier rate limits for text models could not be read from the docs (check AI Studio); Gemini 3 and 4 models cannot turn reasoning off.
- Decision: Register provider `google` and tier `gemini_lite` in `config/models.yaml` with a placeholder price, and map no task to it. Gemini is cheaper per input token but not clearly better; the eval harness (P0.9 onwards) decides, on the same questions, per task. Until a paid (billing-enabled) Google project is used, send it only synthetic or public text (extends D-021).
- Alternatives: switch the bulk tier now (no evidence it is better; a free tier trains on prompts); ignore Gemini (it may be the cheapest good option for high-volume jobs, and a 1M-token context could simplify the whole-document absence sweep).
- Consequences: Unverified before first use: `max_tokens` naming, JSON-schema mode and reasoning controls through the compatibility endpoint, and whether the key's project is on the free or the paid tier (which decides both the rate limits and whether prompts are used for training). A cost-guard price entry exists, so a future Gemini call is still checked against the budget.

## D-031: Quote matching: strict first, then a loose pass; reranker scores on 0 to 1
- Date: 2026-12-24 · Status: Accepted · Decided by: Claude
- Decision: `quote_in_text` first compares NFKC-normalised text with one kind of quote and dash, line-break hyphens removed and whitespace collapsed, keeping case. If that fails, it compares again with spaces and hyphens ignored, to absorb PDF and OCR habits. Both passes are substring tests of the document's own characters, so paraphrased or invented quotes fail. Reranker logits go through a sigmoid so scores are always between 0 and 1, which makes a "no answer below this score" floor (P1.9) meaningful.
- Alternatives: exact string equality (rejects true quotes broken by line wraps); fuzzy matching with an edit-distance tolerance (could accept a changed number such as 30 to 60).
- Consequences: The loose pass can accept a quote whose only difference is a space or hyphen, which does not change legal meaning. Revisit if OCR errors cause real misses (then add a stricter, scored fuzzy pass with human review).

## D-032: Costs stored to 8 decimals; reranker scores come from the library's sigmoid
- Date: 2026-12-24 · Status: Accepted · Decided by: Claude (both found by real runs)
- Decision: `llm_calls.cost_usd` is `Numeric(14,8)` (migration 0002). With prices quoted to two decimals per million tokens, every call cost has at most 8 decimals, so nothing is rounded and the daily budget guard sums exact values. The reranker asks `CrossEncoder.predict` for an explicit sigmoid activation and clips to 0 to 1; the code does not apply its own.
- Consequences: Always test against the real model or database at least once: both defects were invisible to the fakes and to the unit tests.

## D-033: Dev corpus: CUAD sample plus generated synthetic contracts
- Date: 2026-12-24 · Status: Accepted · Decided by: Claude
- Decision: `scripts/fetch_dev_corpus.py` downloads CUAD v1 (CC BY 4.0, public SEC filings; one free 106 MB download) and keeps 20 PDFs chosen with a fixed seed. `scripts/make_synthetic_corpus.py` writes 5 invented Indian contracts (lease, NDA, vendor, employment, loan) as HTML, converts them with LibreOffice (the same engine we will use for DOCX), then makes 2 image-only "scans" (skew, blur, noise, 200 dpi), 1 Hindi PDF and 1 DOCX. Each contract has planted risk items recorded in `<name>.truth.json`, which seed the gold labels. It runs in the worker image (needs soffice and the Devanagari font). Everything lands in gitignored `data/corpus/`.
- Consequences: Hindi text layer: pdfplumber returns `(cid:N)` junk for the LibreOffice-made Hindi PDF (see LEARNING.md), so page classification in P1.3 must treat unreadable text layers as "needs OCR". Each synthetic file is one page: multi-page behaviour comes from the CUAD files.

## D-034: API and frontend shell choices
- Date: 2026-12-24 · Status: Accepted · Decided by: Claude
- Decision: (1) The API runs under plain `uvicorn` on port 8010; `fastapi[standard]` is not added just for its dev command, and port 8000 is taken by another program on the dev machine. (2) Health checks are injected functions (`api/health.py`), so unit tests use fakes and an integration test uses the real services; the response never includes exception text. (3) Services are addressed as `127.0.0.1`, not `localhost`, in defaults and `.env.example`: on Windows `localhost` tries IPv6 first and cost about 2 s per Redis or S3 connection. (4) Frontend: pnpm; TypeScript pinned to 5.9 because `openapi-typescript` 7 needs the TypeScript 5 JS API and the template's TypeScript 7 lacks it; API types are generated from the live OpenAPI (`pnpm gen:api`), never written by hand. (5) CORS allows only the Vite dev origin; production serves the SPA from the same origin.
- Consequences: Revisit the TypeScript pin when `openapi-typescript` supports TypeScript 7. The `gen:api` script needs the API running.
