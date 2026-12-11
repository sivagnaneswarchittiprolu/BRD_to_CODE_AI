# Code Factory — Full Architecture, Behavior & Storage Guide

Code Factory is a multi-agent **BRD-to-Code** system built on Python, LangGraph, ChromaDB, PostgreSQL (with local JSON fallback), and an `aiohttp` Web UI. It converts Business Requirements Documents (`.md`, `.txt`, `.pdf`, `.docx`) into reviewed, runnable Python and React files using a six-agent pipeline (`A1`–`A6`).

---

## 1. End-to-End Execution Flow

```text
Browser (web/index.html + web/app.js)
  │  1. Signup / Login (POST /api/auth/signup | /api/auth/login) -> HS256 JWT saved in localStorage
  │  2. Start Run (POST /api/runs + Authorization: Bearer <JWT>)
  ▼
Web UI Server (web_ui.py, port 8080)
  │  • Extracts verified user email from JWT
  │  • Saves uploaded/pasted BRD under .ui_uploads/
  │  • Starts background thread via PipelineManager (ui_runner.py)
  ▼
PipelineManager._execute_run (ui_runner.py)
  ├─► Memory Recall: MemoryStore.recall(brd_name) reads ./.memory/memory.json
  ├─► A1 BRD Reader (agents/a1_brd_reader.py):
  │     Load text -> Input Guardrail scan -> Chunk (<= 14,000 tokens) -> Extract TS/TC -> Join into Requirement[]
  ├─► For each Requirement (sequential loop in _run_requirements_loop):
  │     • If idx > 0 (REQ-2+): reset A2–A6 to "pending" (A1 stays "passed")
  │     • LangGraph (graph.py) per-requirement thread_id = "<brd_hash>:<req_id>":
  │         A2 Classifier -> A3 Knowledge Retriever -> A4 Code Generator -> A5 Judge
  │                                  ▲                                      │
  │                                  └──── retry with feedback (<= max_retries)
  ├─► Completion Email Notification (_send_completion_notification):
  │     Dispatches summary to registered JWT email (SMTP if configured + local outbox JSON)
  └─► A6 Delivery (agents/a6_delivery.py):
        • If auto_approve=False and passing > 0 -> pauses at "awaiting_approval"
        • On approval (or auto_approve=True) -> writes out/{backend,frontend}/, manifest.json, report.md, memory.json
```

Both entrypoints share the same core agents:
- **Web Dashboard**: `python web_ui.py` (uses `ui_runner.PipelineManager` + SSE `/api/runs/{run_id}/events`)
- **CLI**: `python run.py data/sample_brd.md [--approve]`
- **Docker Container**: `python entrypoint.py` seeds Chroma KB if missing, then launches `web_ui.py`.

---

## 2. Module & Agent Behavior (`A1`–`A6`)

### `config.py` — LLM Providers & Settings
- Reads `.env` once at startup via `load_dotenv()`, cached in `@lru_cache def settings()`.
- Supports four `LLM_PROVIDER` modes: `groq`, `ollama`, `openai` (any OpenAI-compatible `base_url`), and `gemini`.
- For Groq (`_GroqChatOpenAI`), `with_structured_output()` tries `method="function_calling"` first and falls back to `method="json_schema"`.
- Core defaults:
  - `OUTPUT_DIR=./out`
  - `KB_DIR=./kb/functions`
  - `CHROMA_DIR=./.chroma`
  - `CHECKPOINT_DB=./.checkpoints/code_factory.sqlite`
  - `MEMORY_DIR=./.memory`
  - `MAX_JUDGE_RETRIES=2`

### `schemas.py` & `state.py` — Typed Contracts
- `Requirement`: `id`, `title`, `description`, `acceptance_criteria`, `source`, `layer` (`"frontend" | "backend" | "shared"`), `confidence`.
- `RetrievedFunction`: `name`, `layer`, `path`, `signature`, `description`, `score`.
- `CodeArtifact`: `requirement_id`, `language` (`"python" | "react"`), `filename`, `body`, `notes`.
- `Verdict`: `passed`, `scores`, `feedback`.
- `GraphState` (`TypedDict`): `requirement`, `retrieved`, `artifact`, `verdict`, `attempts`.

### `agents/guardrails.py` — Trust-Boundary Scans
- **Input guard (`assert_no_injection`)**: Runs in `A1` before any LLM call. Rejects prompt-injection patterns (`ignore previous instructions`, `disregard ...`, `you are now ...`, `reveal system prompt`, `jailbreak`, destructive shell commands `rm -rf`, and network exfiltration `curl/wget ... http://`), raising `InjectionDetected`.
- **Output guard (`scan_output`)**: Runs in `A5` on generated code to flag `os.system`, `os.popen`, `subprocess.*`, `eval(`, `exec(`, `__import__(`, `shutil.rmtree`, and `socket.socket`.

### `A1` — BRD Reader (`agents/a1_brd_reader.py`)
1. Reads `.md`, `.txt`, `.pdf` (`pypdf`), or `.docx` (`python-docx`).
2. Scans raw text with `assert_no_injection`.
3. Splits documents exceeding `MAX_CHUNK_TOKENS = 14_000` (`cl100k_base`) on `## ` Markdown headings (falling back to line splits for oversized sections).
4. Uses structured LLM output (`ParsedBRD`) to extract `TSItem` (`TS1`, `TS2`, …) and `TestCaseItem` (`TC1`, `TC2`, …), then joins `TCn` → `TSn` deterministically in Python (`REQ-1`, `REQ-2`, …).

### `A2` — Classifier (`agents/a2_classifier.py`)
1. Loads few-shot routing examples from `eval/eval_set.jsonl` (`EVAL_SET`).
2. Calls the LLM for a structured `Classification` (`layer`, `confidence` `0.0–1.0`, `reason`).
3. **Confidence escalation**: If `confidence < 0.6` (`CONFIDENCE_THRESHOLD`), `layer` is automatically overridden to `"shared"` so ambiguous requirements can access both frontend and backend KB helpers.

### `A3` — Knowledge Retriever (`agents/a3_retriever.py`)
1. Loads the seeded corpus from ChromaDB collection `"functions"` (`kb/seed_kb.py` indexes 15 helpers: 8 backend `.py` + 7 frontend `.jsx`).
2. Runs **hybrid retrieval**:
   - **Vector search**: top `VECTOR_K = 8` via ChromaDB (`all-MiniLM-L6-v2` default embedder).
   - **Keyword search**: top `VECTOR_K = 8` via `BM25Okapi` over word tokens.
3. Merges both rankings using **Reciprocal Rank Fusion** (`RRF_K = 60`: `sum(1 / (60 + rank + 1))`).
4. Filters by layer (`frontend` sees `frontend` + `shared`; `backend` sees `backend` + `shared`; `shared` sees all) and returns the top `FINAL_K = 5` `RetrievedFunction` objects with real file citations (`kb/functions/...`).

### `A4` — Code Generator (`agents/a4_generator.py`)
1. **Language & filename are decided deterministically in code** (not by the LLM):
   - `frontend` → `language="react"`, `<slug>.jsx`
   - `backend` / `shared` → `language="python"`, `<slug>.py`
2. Reads the full source file for each `A3` citation from disk and packs snippets in relevance order within `SNIPPET_BUDGET_TOKENS = 6_000`.
3. On retries (`attempts > 0`), injects the previous `A5` `Verdict.feedback` into the prompt so `A4` fixes the specific errors.
4. Increments `attempts` by 1.

### `A5` — Judge (`agents/a5_judge.py`)
Two-stage validation gate:
1. **Deterministic checks** (free, offline, run first):
   - **Python**: `ast.parse` syntax check → isolated subprocess execution (`python -I -X utf8`, `SANDBOX_TIMEOUT_SECONDS = 10`, minimal `PATH` env) → `ruff` autofix (`F401,I001`) → `ruff check --isolated --select E9,F821,F401` → `scan_output` security scan.
   - **React**: `node -e ... esbuild.transformSync(..., {loader: 'jsx', format: 'esm'})` (15s timeout) → contract checks (component definition/export) → `scan_output` scan.
   - If deterministic checks fail, `A5` immediately returns `passed=False` without spending an LLM Judge call.
2. **LLM rubric review** (runs only if deterministic checks pass):
   - Scores `meets_requirement`, `satisfies_criteria`, and `safe_and_idiomatic` (`1.0` pass / `0.0` fail).
3. **Bounded retry routing (`graph.py`)**:
   - `_route_after_judge` loops back to `generate` (`"revise"`) if `not verdict.passed` and `attempts < MAX_JUDGE_RETRIES` (default `2`). Once `attempts >= max_retries`, it exits (`"ok"`), and failed artifacts are excluded from `A6` delivery.

### `A6` — Delivery & Memory (`agents/a6_delivery.py` & `agents/memory.py`)
1. **Human-in-the-loop gate**:
   - Unless `auto_approve=True` (`--approve` in CLI or checkbox in Web UI), runs with `> 0` passing artifacts pause in `"awaiting_approval"` until `POST /api/runs/{run_id}/approve` (or `/reject`).
2. **Idempotent directory delivery (`deliver_directory`)**:
   - Writes passing files into `out/backend/<file>.py` and `out/frontend/<file>.jsx`.
   - Computes SHA-256 of each artifact and compares against `out/manifest.json`. Identical files are **skipped** (never rewritten).
3. **Report & memory**:
   - Writes `out/report.md` only if changed.
   - Records delivered files in `MemoryStore` (`./.memory/memory.json`, scoped by BRD filename).
4. **Email notification (`deliver_email` + `_send_completion_notification`)**:
   - Immediately after `_run_requirements_loop` finishes generating code for all requirements, if the run has a registered `recipient_email` (from the caller's Bearer JWT), `ui_runner.py` formats a summary message and calls `a6_delivery.deliver_email(..., to_addr=recipient_email)`.
   - If `SMTP_HOST` is configured, it sends via `smtplib.SMTP` + `STARTTLS`. Whether SMTP is configured or not, it also saves the dispatched message record under `.auth/outbox/<run_id>.json` and attaches `email_notification` to the run snapshot for the UI banner & `A6` inspector.

---

## 3. Authentication & Web UI Behavior (`auth.py`, `web_ui.py`, `web/*`)

- **Signup (`POST /api/auth/signup`)**:
  - Validates email syntax and password length (`>= 6`).
  - Hashes passwords with `bcrypt` (`hash_password`, or `pbkdf2_sha256` fallback) and inserts into PostgreSQL `users` table (or `.auth/users.json` when `DATABASE_URL` is unset). Duplicate emails return `409`.
  - Issues an **HS256 JWT** (`sub`, `email`, `iat`, `exp`, 24-hour TTL) signed with `AUTH_SECRET` (or auto-generated `.auth/jwt_secret`).
- **Login (`POST /api/auth/login`)**:
  - Verifies password against stored hash (`401` on mismatch) and issues a fresh HS256 JWT.
- **Session check (`GET /api/auth/me`)**:
  - Verifies `Authorization: Bearer <token>` signature, expiration, and user existence.
- **Frontend (`web/app.js`)**:
  - Stores `cf_jwt_token`, `cf_auth_user`, and client-side salted SHA-256 account metadata (`cf_hashed_accounts`, never plaintext passwords) in browser **`localStorage`**.
  - On load, validates the saved JWT with `/api/auth/me`; if missing or expired, displays `#authView`.
  - Sends `Authorization: Bearer <token>` on `POST /api/runs` and listens to `EventSource("/api/runs/{run_id}/events")` for live `state` and `log` SSE events.
  - Between multi-requirement cycles (`REQ-2`, `REQ-3`, …), `A1` remains `passed` while `A2`–`A6` reset to `pending` so stale statuses from earlier requirements are cleared.

---

## 4. Storage Architecture (Where Everything Lives)

| Data Type | Storage Mechanism | Local Path / Table / Key | Docker Volume / Persistence | Notes |
|---|---|---|---|---|
| **User Accounts (Email & Password Hash)** | PostgreSQL (`psycopg`) when `DATABASE_URL` is set; JSON fallback otherwise | Table `users (email TEXT PRIMARY KEY, password_hash TEXT, created_at BIGINT)` or `.auth/users.json` | `code_factory_pgdata:/var/lib/postgresql/data` (and `code_factory_auth:/app/.auth`) | Point `DATABASE_URL` to **Amazon RDS** (`?sslmode=require`) in AWS. |
| **JWT Signing Secret** | Env var or local file | `AUTH_SECRET` env var, or `.auth/jwt_secret` | `code_factory_auth:/app/.auth` | Set a fixed `AUTH_SECRET` in AWS Secrets Manager so tokens survive restarts. |
| **Client Session & Local Auth Cache** | Browser `localStorage` | `cf_jwt_token`, `cf_auth_user`, `cf_hashed_accounts` | Browser storage | Stores JWT, active email, and salted SHA-256 client hash (never plaintext password). |
| **Completion Email Outbox** | Local JSON file + optional SMTP | `.auth/outbox/<run_id>.json` | `code_factory_auth:/app/.auth` | Recorded even if `SMTP_HOST` is blank; real inbox delivery uses `SMTP_*`. |
| **Active Pipeline Runs & Requirements** | Process RAM (`PipelineManager._runs`) | Python `RunRecord` objects | **In-memory only** (lost on server restart) | Single-container only; no external message queue (`SQS`/`Redis`) is used. |
| **Live SSE Log/State Buffers** | Process RAM (`asyncio.Queue`) | `PipelineManager._subscribers` (`maxsize=200`) | **In-memory only** | Used solely to push real-time SSE frames to connected browsers. |
| **LangGraph Per-Req Checkpoints** | SQLite (`SqliteSaver`) | `./.checkpoints/code_factory.sqlite` (`CHECKPOINT_DB`) | `code_factory_checkpoints:/app/.checkpoints` | Keyed by `thread_id = "<brd_sha256[:24]>:<req_id>"`. |
| **Knowledge Base Embeddings & Docs** | ChromaDB + local files | `./.chroma/chroma.sqlite3` + `./kb/functions/` | `code_factory_chroma:/app/.chroma` | Seeded automatically on container startup by `entrypoint.py` (`kb/seed_kb.py`). |
| **Cross-Run Project Memory** | Local JSON file | `./.memory/memory.json` (`MEMORY_DIR`) | `code_factory_memory:/app/.memory` | Append-only events scoped by BRD filename (`MemoryStore`). |
| **Uploaded / Pasted BRDs** | Local disk | `./.ui_uploads/<8hex>/<filename>` | `code_factory_uploads:/app/.ui_uploads` | Created per Web UI upload or pasted Markdown run. |
| **Generated Code, Manifest & Report** | Local disk (`A6`) | `./out/{backend,frontend}/`, `./out/manifest.json`, `./out/report.md` | `./out:/app/out` (bind-mounted to host `./out`) | SHA-256 manifest enforces idempotent writes. |

---

## 5. Docker & Runtime Commands

- **Docker Compose Services (`docker-compose.yml`)**:
  - `postgres` (`postgres:16-alpine`): port `5432`, database/user `codefactory`, healthchecked via `pg_isready`.
  - `code-factory` (`Dockerfile`, Python `3.13-slim-bookworm` + Node `22` / `esbuild` + `ruff` + non-root `USER 10001`): port `8080`, `depends_on: postgres (healthy)`, healthchecked at `http://127.0.0.1:8080/api/status`.
- **Common Commands**:
  - Start Docker stack: `docker compose up -d --build`
  - Inspect containers: `docker compose ps`
  - Run locally without Docker (JSON auth fallback unless `DATABASE_URL` is set): `python web_ui.py --host 127.0.0.1 --port 8080`
  - Run CLI directly: `python run.py data/sample_brd.md --approve`
  - Run offline tests: `pytest tests -q`

---

## 6. AWS Production Architecture (`ap-south-2`)

```text
Internet
  │  HTTP :80 (HTTPS via ACM recommended for production)
  ▼
Application Load Balancer (code-factory-alb, idle_timeout=300s for SSE)
  │  Target Group (code-factory-tg, HTTP :8080, health check: GET /api/status)
  ▼
ECS Fargate Service (code-factory-cluster / code-factory-service, desiredCount=1)
  │  Task: code-factory-task (1 vCPU, 2 GB RAM, ECR image code-factory:latest)
  │  Injected SSM SecureStrings: GROQ_API_KEY, AUTH_SECRET, DATABASE_URL
  │  Logs: CloudWatch /ecs/code-factory (14-day retention)
  │
  ├──► Outbound HTTPS: Groq / LLM API
  └──► Private TCP :5432 (?sslmode=require)
         ▼
Amazon RDS for PostgreSQL (code-factory-db, db.t4g.micro, PostgreSQL 16.12, PubliclyAccessible=false)
```

### Security Groups & Access Isolation
- **`code-factory-alb-sg`**: Inbound `0.0.0.0/0` on TCP `80`.
- **`code-factory-ecs-sg`**: Inbound TCP `8080` allowed **only** from `code-factory-alb-sg`.
- **`code-factory-rds-sg`**: Inbound TCP `5432` allowed **only** from `code-factory-ecs-sg` (RDS is not publicly accessible).
- **IAM Role (`code-factory-ecs-exec-role`)**: Grants ECS pull access to ECR, CloudWatch logging, and `ssm:GetParameters` / `kms:Decrypt` scoped to `/code-factory/*`.

### Single-Task Note & Scaling Path
- User accounts reside durably in **Amazon RDS PostgreSQL**.
- Active `RunRecord` progress, SSE `asyncio.Queue` streams, `.checkpoints/`, `.memory/`, `.auth/outbox/`, and `./out/` remain local to the running Fargate task (`desiredCount=1`).
- Scaling beyond 1 task requires externalizing run state/dispatch (e.g., Amazon SQS + Postgres checkpoints) and moving generated artifacts to Amazon S3 or EFS.
