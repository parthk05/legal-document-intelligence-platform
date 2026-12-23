# PLAN.md: Legal Document Intelligence Platform

> Source: the Claude Doc "Legal document intelligence platform: technical plan" (2026-12-15), https://claude.ai/artifact/GCBiJ6hkamf9p2xdM2RWg4.
> This file adapts that plan to the stack decided on 2026-12-20 (see `DECISIONS.md`). Where they differ, this file and `DECISIONS.md` win.

## 1. Goal and scope

Turn a law firm's document archive into a **searchable, citable knowledge base** and a **first-pass risk reviewer**, with a human lawyer deciding every case the system is unsure about.

**The system:**
1. Ingests digital and scanned documents (PDF, DOCX, images), extracts text with page and position, and indexes it per tenant and matter.
2. Answers chat questions with citations (document, page, quoted text) without reading whole files.
3. Extracts clauses and key facts (parties, dates, amounts, obligations) into structured records.
4. Checks each document against a playbook of compliance rules and hidden-risk patterns, and raises findings with severity, evidence and confidence.
5. Sends low-confidence or high-severity findings to review agents, and then to a human whose verdict is final and becomes training and evaluation data.

**Pilot target:** a few thousand documents (mostly English commercial contracts and correspondence, some Hindi and regional-language scans), a measured cost per document, and a sale to small Indian firms first.

### Pilot success criteria

| Measure | Target |
|---|---|
| Quoted evidence matches source text exactly | ≥ 99% of citations |
| Recall on high-severity clause types (lawyer-labelled set) | ≥ 90% |
| Findings resolved without a human | 60–75% |
| Chat answer latency, p95 | < 10 s |
| Cost per document | within the recomputed open-model cost model (done in Phase 0: Base about INR 113 for 30 pages, mostly human review) |

## 2. Key changes from the source plan

| Source plan said | We decided | Why (details in DECISIONS.md) |
|---|---|---|
| One cloud provider (Textract/Azure DI, S3, KMS) | **Local-first** in Docker Compose; pick a cloud before Phase 4 | Lowest cost while learning; all services behind interfaces (D-001) |
| Claude Haiku / Sonnet tiers | **Open models (gpt-oss, Qwen etc.) via Groq**, OpenRouter/DeepInfra fallback, Ollama local | Lowest possible model cost (D-002) |
| PyMuPDF | **pdfplumber + pypdfium2** | PyMuPDF is AGPL; a commercial SaaS needs permissive licences (D-006) |
| Managed OCR | **Tesseract** behind an `OcrEngine` interface | Local-first, CPU-only dev machine, Hindi support (D-007) |
| Embedding model unspecified | **BGE-M3 + bge-reranker-v2-m3** | Multilingual, open, CPU-runnable (D-005) |
| SSO from the start | **Built-in JWT auth now, OIDC in Phase 4** | Less to run locally; behind an interface (D-008) |
| Frontend unspecified | **React + Vite + TS SPA** | (D-004) |
| Cost model priced on Claude and Textract | **Recompute with open-model prices** | The section 7 numbers no longer apply (D-020) |

## 3. Architecture

Six pipeline stages all write to one Postgres database. Chat and the risk engine read from it. Every stage stores outputs with **page number and bounding box**, so any answer can point back to the exact place on the page.

```
 Upload (web/API)
      │
      ▼
┌───────────┐  ┌──────────────┐  ┌────────────┐  ┌────────────┐
│1 Intake   │→ │2 Extraction  │→ │3 Structure │→ │4 Enrichment│
│hash/dedup │  │text layer or │  │clauses,    │  │metadata,   │
│classify   │  │Tesseract OCR │  │definitions,│  │clause type,│
│pages      │  │+ word boxes  │  │xrefs,tables│  │summaries,  │
└───────────┘  └──────────────┘  └────────────┘  │embeddings  │
                                                  └─────┬──────┘
                       ┌────────────────────────────────┘
                       ▼
            ┌──────────────────────────────┐
            │5 Storage: Postgres + pgvector│◄────── findings, reviews,
            │  + FTS; S3 for files         │        audit log, llm_calls
            └──────┬───────────────┬───────┘
                   ▼               ▼
        ┌────────────────┐  ┌─────────────────┐   ┌──────────────────┐
        │6 Retrieval +   │  │Risk engine      │ → │Review agents →   │
        │  chat (cited,  │  │(playbooks,rules)│   │human reviewer UI │
        │  verified)     │  └─────────────────┘   └──────────────────┘
        └────────────────┘
```

### Stage choices

| Stage | Pilot choice (local-first) | At scale |
|---|---|---|
| 1. Intake | FastAPI upload → S3 storage (RustFS locally); SHA-256 dedup; per-page born-digital vs scanned classification; Celery + Redis queues | Event-driven per-tenant queues |
| 2. Text extraction | pdfplumber words with boxes for text layers; Tesseract (`image_to_data`, word confidence) on pypdfium2-rendered page images; DOCX → PDF via LibreOffice | Managed OCR (Textract/Azure DI) or GPU PaddleOCR |
| 3. Structure parsing | Rules over layout (numbering patterns, font size, indentation) + a small LLM pass for unclear clause boundaries; definitions list; cross-reference graph | Fine-tuned layout model |
| 4. Enrichment | Bulk-tier open model (currently gpt-oss-20b on Groq, D-022) for classification, extraction and summaries; hard-tier larger model for difficult cases; BGE-M3 embeddings | Distilled in-house classifiers |
| 5. Storage | Postgres 17 + pgvector (HNSW) + FTS; S3 storage (RustFS locally) | Dedicated vector store past ~10M chunks |
| 6. Retrieval + chat | Router → hybrid (dense + FTS, RRF fusion) → bge-reranker → answer with citations → verifier | Per-client tuned rerankers |

### Models by task

`config/models.yaml` is the source of truth; this is the plan. Prices are Groq's, per million input/output tokens (2026-12-21). "Effort" is the model's reasoning setting: more effort means more (billed) output tokens.

| Job | Tier / model | Effort | Why |
|---|---|---|---|
| Question routing, structure assist, document metadata, clause classification, summaries, reviewer context | bulk: `openai/gpt-oss-20b` ($0.17 / $0.36) | low | Short, well-defined, high volume |
| Playbook extraction, absence sweep, reviewer verifier | bulk: `gpt-oss-20b` | medium | The risk engine's recall depends on these; the eval may promote them to `hard` |
| Chat answers, reviewer briefing | hard: `openai/gpt-oss-120b` ($0.33 / $0.71) | medium | Written answers a lawyer reads |
| Reviewer challenger | hard: `gpt-oss-120b` | high | Tries to disprove a finding; the one place extra thinking pays |
| Embeddings, reranking | `bge-m3`, `bge-reranker-v2-m3` on this machine | n/a | Free |
| OCR, page rendering, DOCX conversion | Tesseract, pypdfium2, LibreOffice on this machine | n/a | Free |
| Unit tests | `FakeLLM` | n/a | Free |
| Local development (optional) | `ollama` `qwen3:4b` | n/a | Free, not installed |

Candidate, not used yet: `gemini_lite` (`gemini-2.5-flash-lite` through Google's OpenAI-compatible endpoint, listed at about $0.10 / $0.40; unverified, see D-030). No task points at it until the eval harness compares it with `gpt-oss-20b` on the same questions.

Not used by default: `qwen/qwen3.8-27b` (preview, $0.80 / $4.00, about 11 times the output price of gpt-oss-20b; only for an eval comparison) and the Llama prompt-guard classifiers (possible later as an injection screen).

### Chunking and context
- **Chunks are clauses**, not fixed token windows. Each carries a header: document title, parties, clause path (e.g. "Clause 14.2, Termination"), page range.
- **Defined terms resolved at query time**: definitions of terms used in retrieved clauses are attached to the prompt.
- **Cross-references followed one hop**; schedules and annexures always indexed.

### Question routing

| Type | Example | Path |
|---|---|---|
| Lookup | Notice period in the Acme lease? | Hybrid retrieval → rerank → cited answer |
| Aggregate | Which vendor contracts auto-renew? | SQL over structured clause table → cite each row |
| Summary | Summarise this agreement | Pre-built hierarchical summaries |
| Risk | What could hurt us here? | Stored findings → explain |
| Compare | Diff vs our standard NDA | Clause-by-clause diff against stored template |

### Answer rules
- Every claim cites document, page and quote; the verifier checks each quote verbatim (after normalising whitespace, hyphenation and quote marks) and rejects the answer otherwise.
- If retrieval finds nothing relevant, say "not found" rather than guess.
- Conversation memory is scoped to one matter; access control lives inside the retrieval SQL.

## 4. Compliance and hidden-condition engine

Playbook-driven pipeline over structured extractions, separate from chat.

**Risk areas in the first playbooks:** commercial traps (auto-renewal, lock-in, penalties), liability (uncapped indemnity, one-sided caps), exit and control (non-mutual termination, change of control), restrictions (exclusivity, non-compete), disputes (governing law, seat, mismatches), missing clauses, internal conflicts (words vs figures, impossible dates), statutory rules (lawyer-written rule pack), deadlines (notice windows → timeline).

**Flow per document:**
1. Classify document type → pick playbook version for type and tenant.
2. For each playbook item the model returns `present|absent`, exact quote, page, normalised value, self-confidence (a quote is mandatory for `present`).
3. Plain Python rules evaluate normalised values (e.g. `notice_days < 30`).
4. Cross-checks within the document and across the matter (amendments, side letters).
5. **Absence claims get a second whole-document sweep** with a different prompt before being reported.
6. Output: finding = type, severity (critical/high/medium/low), evidence list, explanation, suggested action, confidence, playbook version → review flow.

**Safety rules:** the model finds and normalises text; it never decides law from memory. Playbooks are YAML config per document type and tenant. Findings are never deleted.

## 5. Review agents and human-in-the-loop

**Confidence score inputs:** lowest OCR word confidence on the evidence pages, model self-confidence (weak until calibrated), agreement across independent passes, verbatim evidence check (a failure caps the score), rule margin (29 vs 30 days is borderline). Calibrated with **isotonic regression** on lawyer verdicts; conservative fixed weights until enough verdicts exist.

**Starting thresholds** (in `config/thresholds.yaml`):

| Severity | Auto-publish ≥ | Agents between | Human below | Audit sample |
|---|---|---|---|---|
| Critical | never (pilot) | 0.80–1.00 | 0.80 | human confirms all |
| High | 0.95 | 0.70–0.95 | 0.70 | 10% |
| Medium | 0.90 | 0.60–0.90 | 0.60 | 5% |
| Low | 0.85 | 0.50–0.85 | 0.50 | 2% |

**Agents:** Verifier (re-extract, bulk tier), Challenger (try to disprove, hard tier), Context agent (definitions, xrefs, related docs, bulk tier), Briefing agent (reviewer card, hard tier). If verifier and challenger agree and the score clears the threshold, publish; otherwise route to a human.

**Human review UI:** page image with highlighted evidence, extracted value, agent notes, suggested verdict; actions confirm / edit / reject-with-reason / escalate. Queue ordered by severity → deadline → age. Every verdict feeds the eval set, calibration and few-shot examples.

## 6. Security, privacy and audit

- Tenant + matter IDs on every row, Postgres RLS, filters inside retrieval SQL.
- TLS in transit; encryption at rest; per-tenant keys when we move to a cloud KMS (Phase 4).
- Roles: partner, associate, reviewer, admin; ethical walls hiding matters from named users.
- Append-only audit log (upload, view, question, answer, finding, verdict), exportable.
- Full matter deletion (files, chunks, vectors, findings) with a legal-hold option.
- **Model providers:** verify each provider's data-retention and no-training terms and processing region; record provider and region per call in `llm_calls`. Real client documents go to a hosted provider only with written client consent; otherwise use local models.
- Documents are untrusted: extraction calls have no tools, schema-checked output only, and workers that read documents have no outbound network access beyond the LLM endpoint.

**Deployment path:** local Docker (build) → shared cloud platform with RLS and per-tenant keys (small firms) → dedicated DB per firm (mid-sized) → single-tenant or on-prem with self-hosted open models (large firms). Open models make that last step easier.

## 7. Evaluation

- Gold set: 150–200 stratified documents labelled by lawyers (clause presence, normalised values, severity) plus 300–500 Q&A pairs with source pages; 20% double-labelled to measure lawyer agreement.
- Metrics: OCR CER ≤ 2%; clause boundary F1 ≥ 0.90; gold clause in top 10 ≥ 95%; answers correct ≥ 90%; citations verbatim ≥ 99%; "not found" on unanswerable ≥ 95%; high-severity recall ≥ 90%; dismissed-as-useless ≤ 25%; ECE ≤ 0.05; wrong high-severity auto-published ≤ 1%; p95 chat < 10 s.
- **Regression gate:** the gold set runs on every prompt, model, parser or playbook change; a recall drop > 2 points blocks the release.
- Experiments: Tesseract vs RapidOCR/PaddleOCR/Docling; bulk-tier model choices on Groq (cost vs recall); clause vs fixed-window chunking; time saved (30 manual vs 30 assisted contracts).
- Until lawyer labels exist, develop against public contracts (e.g. the CUAD dataset) and synthetic Indian contracts.

## 8. Phases, branches and gates

Built by one developer (the user) with Claude. The source plan assumed 26 weeks with 3–4 engineers; expect longer solo. Re-estimated at the end of Phase 0 (below).

| Phase | Branch | Scope | Gate to pass |
|---|---|---|---|
| 0. Setup | `phase/0-setup` | Docs, repo skeleton, tooling, Docker Compose infra, DB schema + RLS, LLM adapter, config, eval harness skeleton, dev corpus, recomputed cost model | `docker compose up` works; migrations apply; FakeLLM and Groq smoke tests pass; eval harness runs on a toy set |
| 1. Ingest and chat | `phase/1-ingest-chat` | Intake, extraction + OCR, structure parsing, embeddings, hybrid retrieval, rerank, cited chat + verifier, minimal React UI, auth | Citations 99% verbatim; gold clause in top 10 ≥ 95% (dev set) |
| 2. Extraction and risk | `phase/2-extraction-risk` | Clause and field extraction, playbooks (YAML), rule engine, missing-clause sweep, cross-checks, findings, deadline timeline | Recall ≥ 90% on high-severity clause types |
| 3. Review and confidence | `phase/3-review-confidence` | Confidence scoring, review agents, routing, reviewer UI with highlights, verdict capture, calibration | ≤ 1% wrong high-severity auto-published; ≥ 60% resolved without a human |
| 4. Harden and prove | `phase/4-harden-prove` | Cloud choice + deploy, OIDC/SSO, per-tenant keys, audit export, deletion, pen-test prep, design-partner pilots, time-saved study | Measured hours saved; 3 design partners willing to pay |

Each phase branch is reviewed, committed, pushed and merged to `main` **by the user** (see CLAUDE.md §2).

**Re-estimate after Phase 0 (2026-12-24, solo with Claude; a guess, not a measurement).**

| Phase | Weeks | Biggest uncertainty |
|---|---|---|
| 1. Ingest and chat | 7 to 9 | CPU embedding speed (2.3 s per clause) forces a decision first (P1.0 in IMPLEMENTATION.md: measure a smaller or quantised model, or hosted embeddings); Hindi and scanned-page quality; page classification must detect unreadable text layers (`(cid:N)` in Hindi PDFs) |
| 2. Extraction and risk | 6 to 7 | Writing playbooks and gold labels for Indian contract types; needs lawyer time |
| 3. Review and confidence | 5 to 6 | Calibration needs enough labelled verdicts |
| 4. Harden and prove | 6 to 8 | Cloud choice, SSO, pilots depend on outside parties |
| **Total** | **24 to 30** | |

Cost model (PROGRESS.md, 2026-12-24): about INR 113 per 30-page document in the Base scenario, of which model calls are about INR 6 and the human reviewer about INR 107. Model prices are not the risk (4x prices add under INR 20); reviewer time is, so Phase 3 routing quality sets the margin. The model's assumptions (thinking tokens, findings per document, minutes per finding) must be replaced with measurements in Phases 1 and 2.

## 9. Risks

| Risk | Response |
|---|---|
| Poor scans or regional text give wrong values | OCR confidence feeds the score; second OCR engine on weak pages; low-quality pages go to a human |
| Hidden condition missed | Recall-first thresholds, whole-document absence sweep, humans on every critical finding, regression suite |
| Overconfident scores | Isotonic calibration, sampled audits, conservative starting thresholds |
| Open models weaker than frontier models on legal nuance | Tiered models, challenger agent, eval-driven model choice per task; the adapter lets us swap in any model |
| Provider catalogue or price changes (Groq models rotate) | Model IDs in config, fallback provider, pinned versions, regression suite, weekly cost tracking |
| Confidentiality incident / data leaving India | Synthetic data in dev, client consent before hosted inference, local-model option, RLS, audit log |
| Solo build takes too long | Strict phase gates, thin vertical slices, cut scope before cutting evaluation |
| CPU-only machine makes embeddings and rerank slow (measured: BGE-M3 about 2.3 s per 200-word clause, so about 4 minutes for a 100-clause contract) | Measure faster options before Phase 1 (smaller multilingual model, quantised BGE-M3, hosted embeddings), batch in workers, smaller rerank depth via config |

## 10. Open questions

1. Real pilot document mix: types, languages, pages, scan share?
2. Who reviews during the pilot: advisers or partner-firm lawyers?
3. Will pilot clients accept hosted open-model inference (Groq processes outside India)? Which region must processing stay in?
4. Which practice areas come first (playbooks are per area)?
5. Which cloud for Phase 4 (AWS Mumbai / Azure Central India / GCP Mumbai)?
6. Budget for hosted inference during development?
