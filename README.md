# Ready Plan Go Dev Challenge

## What I Built

I built a Python-first backend pipeline and a lightweight JavaScript UI for reviewing results.

Backend capabilities:

- Ingests all provided source types from `given_data/shoebox`:
  - Card statement PDF
  - Invoice spreadsheet
  - Free-form notes text
  - Receipt images (OCR)
- Produces stage artifacts in `artifacts/`:
  - `raw/` parsed source records
  - `normalized/` typed/normalized records + notes-derived signals
  - `reconciled/` matching and verification outputs
- Implements conservative reconciliation and review signaling:
  - Duplicate transaction flagging (preserve + flag, no aggressive dedupe)
  - Notes-driven verification for:
    - personal-card exceptions
    - invoice paid/outstanding assertions
    - refund assertions
- Exposes a FastAPI layer over artifacts for human review:
  - clean final summary endpoint
  - drilldown endpoint for review rows
  - endpoint to trigger full pipeline run

Frontend capabilities:

- Overview page with a human-readable summary table
- Clickable `review` statuses that drill into only contributing records (useful for debugging)
- Artifact explorer page for raw JSON inspection (useful for debugging)

Tests:

- Unit tests for key parser/pipeline/API behaviors
- E2E tests for pipeline and API flow

## Why I Built It This Way

I optimized for backend/data-quality signal first, then added a minimal UI for readability.

Design choices:

- Technology alignment:
  - chose Python for the pipeline/backend, vanilla JavaScript for the lightweight frontend, and a REST API boundary to align with the RPG stack direction referenced in the challenge brief while keeping implementation simple and inspectable within a 48-hour scope
  - used a minimal Python static server approach for frontend delivery (instead of introducing an npm etc. build/tooling stack) to reduce setup overhead, avoid non-essential dependency complexity, and keep focus on core backend/data-quality signal
  - intentionally prioritized backend pipeline/API test coverage over frontend JavaScript test scaffolding in this timebox, since the frontend is a thin presentation layer and the stronger evaluation signal is backend data correctness and reliability
- Persistence tradeoff:
  - intentionally deferred introducing a SQL database for this version to reduce migration/ops overhead during the 48-hour timebox and keep the pipeline transparent through file-based artifacts; this can evolve to a DB-backed architecture once scale, review workflow state, and historical analytics requirements increase
- Conservative data policy:
  - preserve potential duplicates and flag them
  - route ambiguity to `needs_review`
  - keep unresolved receipts (missing OCR/parsing financial fields) explicitly flagged for review
- Explainable classification:
  - source-based defaults (business by source context)
  - notes-based overrides for personal exceptions
- Auditability:
  - each stage writes explicit artifacts
  - review rows in summary link to exact contributing records
- Generalizability:
  - note entity resolution is data-driven from observed statement/invoice entities, not fixed merchant/client enumerations (had that originally but got rid of it)
- Notes scope:
  - non-financial/free-form note content (for example the `random:` section) is preserved in raw artifacts for traceability, but intentionally excluded from classification/reconciliation decisions unless it matches supported financial assertion patterns

## 48 Hour Scope

Given the 48-hour constraint, I treated this as a prioritization exercise and allocated time to maximize backend/data-quality signal.

Day 1 plan:

- ~75%: core backend pipeline work (ingestion, normalization, reconciliation, review flags, and artifacts)
- ~25%: backend API and lightweight frontend summary/explorer to make outputs human-readable

Day 2 plan:

- ~50%: documentation, test execution, and cross-checking key behaviors end-to-end (fixing little things)
- Remaining time:
  - unresolved problem-solving and hardening on items that did not converge on Day 1 (for example OCR edge cases, reconciliation edge handling, and review-path clarity), or
  - just call it a day

## How to Run

### 1. Backend setup

From `backend/`:

```bash
UV_CACHE_DIR=../.uv-cache uv sync
```

### 2. Run full pipeline (CLI)

From `backend/`:

```bash
UV_CACHE_DIR=../.uv-cache uv run rpg --project-root .. run-all
```

This generates/refreshes artifacts under `../artifacts`.

### Optional: Ollama setup for Qwen OCR fallback

If you want to enable the optional Qwen vision fallback for hard receipt OCR cases and/or text in notes:

Install Ollama (macOS):

```bash
brew install ollama
```

Start Ollama:

```bash
ollama serve
```

Pull the model for OCR:

```bash
ollama pull qwen2.5vl:3b
```

Pull the model for Text:

```bash
ollama pull qwen2.5:3b-instruct
```

Quick check that Ollama is running:

```bash
curl http://127.0.0.1:11434/api/tags
```

Then set these in `backend/.env`:

```env
OCR_FALLBACK_PROVIDER=qwen_vl
OCR_FALLBACK_THRESHOLD=2
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5vl:3b
OCR_FALLBACK_TIMEOUT_SEC=30
```

Optional notes LLM interpretation (disabled by default):

```env
NOTES_LLM_PROVIDER=ollama
NOTES_OLLAMA_MODEL=qwen2.5:3b-instruct
NOTES_LLM_MIN_CONFIDENCE=0.8
NOTES_LLM_TIMEOUT_SEC=30
NOTES_RULES_ENABLED=true
```

### 3. Run API

From `backend/`:

```bash
cp .env.example .env
UV_CACHE_DIR=../.uv-cache uv run rpg-api
```

Optional pipeline trigger via API (assumes backend api is running):

```bash
curl -X POST http://127.0.0.1:8000/api/run-all
```

Optional: set `RPG_PROJECT_ROOT` if starting from a non-standard working directory.

```bash
RPG_PROJECT_ROOT=/absolute/path/to/ready-plan-go-dev-challenge UV_CACHE_DIR=../.uv-cache uv run rpg-api
```

### 4. Run frontend

From `frontend/`:

```bash
uv run python -m http.server 4173
```

If backend API host/port changes, update:

`frontend/config.js` (`window.APP_CONFIG.apiBaseUrl`)

Open:

- `http://127.0.0.1:4173/index.html` (final summary + review drilldowns)
- `http://127.0.0.1:4173/explorer.html` (artifact explorer)

### 5. Run tests

From `backend/`:

```bash
UV_CACHE_DIR=../.uv-cache uv run --with pytest pytest -q tests/unit
UV_CACHE_DIR=../.uv-cache uv run --with pytest pytest -q tests/e2e
UV_CACHE_DIR=../.uv-cache uv run --with pytest pytest -q tests/unit tests/e2e
```

## Explicit Policy Choices

- Unresolved receipts:
  - Receipts with missing extracted financial fields (for example missing amount/date due to OCR/parsing limitations) are surfaced as review items in the final summary with drilldown details.

## If I Had Another Month + Paid APIs

I would prioritize reliability and production readiness in this order:

1. OCR and document intelligence

- Replace baseline OCR with production OCR stack (receipts + scanned docs)
- Add layout-aware extraction for line items, totals, taxes, and currencies
- Add per-field confidence and auto-triage thresholds

2. Stronger entity resolution and reconciliation

- Add robust entity matching service (merchant/client canonicalization)
- Add probabilistic matching with calibrated confidence
- Add explicit “expected but missing” and “contradiction” workflows

3. Human-in-the-loop review tooling

- Build reviewer queue for `needs_review`
- Add approve/correct actions that feed back into rules
- Add immutable audit log of all transformations and overrides

4. LLM-assisted notes understanding (guard-railed)

- Use LLM to parse note intent into strict schemas
- Keep deterministic validator as source of truth
- Use LLM only where confidence is low or notes are ambiguous

5. Operational hardening

- Containerization, CI, and repeatable environments
- Data contracts and schema versioning (will prevent breaking downstream steps when formats evolve)
- Metrics/observability for parse quality, reconciliation coverage, and error rates

6. Product layer

- Expand dashboard from summary into workflow app (from read-only to an action-taking/resolution tool)
- Add filters, exports, and exception management for freelancers/accountants
- Replace the minimal Python static-server frontend delivery approach with a proper JavaScript build/tooling stack for production-grade frontend development and deployment

7. Testability and edge-case hardening

- Expand automated test coverage substantially:
  - add deeper unit, integration, and scenario/e2e coverage across parsing, normalization, reconciliation, and API layers
  - add frontend JavaScript testing (UI behavior, API integration, and key user flows)
  - add regression fixtures to lock behavior for known tricky inputs
- Harden for corner cases and failure modes:
  - malformed/partial documents, conflicting source evidence, duplicate/refund ambiguity, date-format outliers, and OCR degradation
  - explicitly test conservative fallback behavior (`needs_review`) under uncertainty
- Build a larger synthetic "shoebox" corpus to drive quality:
  - create controlled datasets with labeled expected outcomes for happy paths and edge cases
  - include multilingual receipts, noisy scans, rotated/low-contrast images, and adversarial transaction patterns

8. Database-backed architecture

- Introduce a SQL database as the system of record for parsed, normalized, reconciled, and review-state data.
- Key advantages:
  - stronger auditability with run history and record lineage over time
  - persistent human-review workflow state (`new`, `in_review`, `resolved`) and decision tracking
  - faster, indexed drilldown/summary queries at larger data volumes
  - improved analytics/reporting on trends, exception rates, and model quality

## Fielded Questions

Q1 - In your ideal output, do you care more about a clean final summary or an auditable trail showing exactly how each source record was transformed and classified?

A - Clean final summary.

Q2 - Should receipt totals paid in cash be treated as independent expenses even when no matching card transaction exists, or should unmatched cash receipts always be flagged?

A - Your call.

Q3 - How should we prioritize ambiguous transactions: classify as `unknown/needs_review` conservatively, or make best-effort business/personal calls with confidence scoring?

A - Conservative option.

Q4 - For duplicate-looking rows (same merchant/amount/date), should we prefer aggressive deduplication or preserve both and flag as potential duplicates?

A - Conservative option

Q5 - Do you expect date normalization to assume the statement period year (Q1 2025) when source rows omit year, or should those remain unresolved and flagged?

A - If you're referring to invoices.xlsx, I believe only unpaid invoices lack the date.

Q6 - In reconciliation, is it more useful to report “expected but missing” events (e.g., refunds mentioned in notes) even if they depend on heuristic matching?

A - Yes.

Q7 - Would you rather see classification rules tuned to this specific dataset, or a more generalizable ruleset with slightly lower precision on this sample?

A - That would be a tradeoff you should evaluate and make a design decision about.

Q8 - For OCR-derived records, do you prefer strict acceptance thresholds (more dropped records) or permissive extraction with explicit confidence and review flags?

A - Your call.

Q9 - Is the stronger signal for you a robust CLI/data pipeline architecture now, with optional UI later, or should candidate time be split into both pipeline and presentation?

A - Pipeline architecture > UI.

Q10 - In the Rules, it says "No Paid APIs". Are free trial APIs that require having a registered account allowed?

A - question made me realize the rule was really about encouraging open source, not just avoiding cost. So: free-tier APIs are allowed if OSS isn't practical for what you're building, but if you reach for one, a quick line in the README explaining why is appreciated.
