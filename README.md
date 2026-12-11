# Code Factory

A multi-agent pipeline that turns a Business Requirements Document (BRD) into
reviewed, tested Python/React code — automatically. Six specialised agents
hand work to each other, recover from bad output, ground every line in cited
reusable code, and deliver only what passes the quality gate.

> **New here?** Read [`ARCHITECTURE.md`](ARCHITECTURE.md) for the full code flow, agent behavior, auth/email lifecycle, storage map, and AWS architecture, or [`docs/HOW_IT_WAS_BUILT.md`](docs/HOW_IT_WAS_BUILT.md) for the design rationale.
>
> **Just want to run it?** Every command (setup, pipeline, tests, debugging,
> cleanup) is in one place: [`docs/COMMANDS.md`](docs/COMMANDS.md).

```
BRD file ──▶ A1 BRD Reader ──▶ A2 Classifier ──▶ A3 Retriever ──▶ A4 Generator ──▶ A5 Judge ──▶ A6 Delivery
             typed reqs        frontend/backend   hybrid search      grounded code       gate+retry      files+email
                                     │                + citations          ▲                   │
                                     └────────────────────────────────────┴── fail → revise (capped)
```

## Setup (local, no Docker)

```bash
python -m venv .venv && .venv\Scripts\activate        # Windows; or source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                                # then paste your Gemini API key
```

`.env` keys (see `.env.example`): `LLM_PROVIDER` (`groq`, `ollama`, `gemini`, or `openai`), provider key (`GROQ_API_KEY` / `LLM_API_KEY`), `GROQ_MODEL` / `LLM_MODEL`, optional `DATABASE_URL` (PostgreSQL; defaults to local JSON fallback when unset), `AUTH_SECRET`, optional `LANGFUSE_*` for tracing, optional `SMTP_*` + `DELIVERY_EMAIL_TO`, and `MEMORY_DIR`.

## Run it

```bash
python kb/seed_kb.py                  # once — indexes kb/functions into local Chroma
python run.py data/sample_brd.md      # full pipeline, live LLM
```

What you'll see: A1 prints the extracted requirements, each one flows through
classify → retrieve → generate → judge, and A6 writes passing artifacts into
`out/backend/*.py` and `out/frontend/*.jsx` plus a `report.md`.

**Idempotent:** run the same BRD again — identical artifacts are skipped
(`written 0, skipped N`), memory recalls the prior run, nothing is duplicated.

**Debug one requirement:** `python debug_req.py data/sample_brd.md REQ-3`

## Web UI

```bash
python web_ui.py --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080` for the live dashboard:
- **JWT Signup & Login (`auth.py`)**: Register or sign in with email and password (`bcrypt` hashing stored in PostgreSQL when `DATABASE_URL` is configured, or `.auth/users.json` locally), HS256 JWT tokens, and browser `localStorage` session persistence.
- **Live Pipeline Dashboard**: BRD upload/paste/samples, `A1`–`A6` inspector views, real-time SSE logs, per-cycle `A2`–`A6` status resets (keeping `A1` `passed`), Judge retry history, completion email notification to your registered address (`.auth/outbox/` + SMTP when `SMTP_HOST` is set), approval gate, and ZIP artifact download.

## Docker (App + PostgreSQL)

The container image bundles Python runtime dependencies (including `bcrypt` and
`psycopg[binary]`), Node.js, the local `esbuild` JSX checker, `eval/eval_set.jsonl`
for `A2`, and `web/`. Runtime databases, `.env`, `.auth/`, and generated artifacts
are excluded from the build context.

Create a local environment file and add the appropriate provider key before
running pipeline operations (the file is excluded from Docker build context):

```bash
cp .env.example .env
# edit .env and set the API key for your selected LLM provider
docker compose up -d --build
```

`docker-compose.yml` starts two health-checked services:
- `postgres` (`postgres:16-alpine`, port `5432`) backed by `code_factory_pgdata`
- `code-factory` (port `8080`) wired to `DATABASE_URL=postgresql://codefactory:codefactory@postgres:5432/codefactory`

On Windows PowerShell, use `Copy-Item .env.example .env` for the first
command. The Compose service injects `.env` at runtime; it is never copied into
the image. The env file is optional for opening the UI, but an LLM provider key
is needed to run the generation pipeline.

Open `http://127.0.0.1:8080`. Delivered files persist in `./out`; PostgreSQL data,
auth secrets/outbox, Chroma, checkpoints, memory, uploaded BRDs, and Chroma's
runtime model cache use named Docker volumes. Chroma downloads its default embedding
model on first startup; allow some time for the initial KB seed and model download.
To remove those databases/uploads/cache, remove the corresponding volumes with
`docker compose down --volumes` (this does not delete `./out`).

## AWS Deployment (`ap-south-2`)

The containerized stack is structured for **Amazon ECR + ECS Fargate + ALB + Amazon RDS for PostgreSQL**:
- **Registry**: Push the `linux/amd64` Docker image to Amazon ECR (`code-factory`).
- **Database**: Amazon RDS PostgreSQL (`code-factory-db`, private subnet, port `5432` open only from the ECS task security group), connected via `DATABASE_URL=postgresql://<user>:<pass>@<rds-endpoint>:5432/codefactory?sslmode=require`.
- **Secrets**: Store `GROQ_API_KEY`, `AUTH_SECRET`, and `DATABASE_URL` in AWS SSM Parameter Store (`SecureString`) injected into the ECS task definition (`code-factory-task`).
- **Compute & Load Balancer**: ECS Fargate (`desiredCount=1`, `1 vCPU`, `2 GB RAM`, logs to `/ecs/code-factory`) behind an Application Load Balancer with `300s` idle timeout for SSE (`/api/runs/{run_id}/events`) and health check `/api/status` on port `8080`.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the full storage table, agent flow, and AWS network/security layout.

On Linux, ensure the bind-mounted `out` directory is writable by container UID
10001 (for example, pre-create it and grant that UID ownership).

If Docker Desktop reports `invalid file request` for a project file while
building from a OneDrive Files On-Demand folder, make the source files
available offline or build from a local, non-synced copy of the project.

Run the CLI inside the container:

```bash
docker compose run --rm code-factory python run.py data/sample_brd.md --approve
```

The production image does not include `pytest` or the test suite. Run tests
locally with the setup above, or build a separate development image if you
need containerized tests.

## The six agents

| Agent | File | Responsibility |
|---|---|---|
| A1 BRD Reader | `agents/a1_brd_reader.py` | BRD (md/pdf/docx) → typed `Requirement` list; TC↔TS join done in code; **input guardrail** refuses injected documents |
| A2 Classifier | `agents/a2_classifier.py` | few-shot LLM routing to frontend/backend/shared + confidence; low confidence escalates to `shared` |
| A3 Retriever | `agents/a3_retriever.py` | hybrid retrieval (Chroma vectors + BM25, fused by RRF), layer filter, real `path` citations |
| A4 Generator | `agents/a4_generator.py` | grounded generation — reads the actual snippet sources, relevance-first within a token budget, deterministic language/filename, retry-with-feedback |
| A5 Judge | `agents/a5_judge.py` | deterministic gate (ast compile → timed sandbox subprocess → ruff `--isolated` → **output guardrail**) then LLM rubric review; actionable feedback for the retry |
| A6 Delivery | `agents/a6_delivery.py` | layer-organised files + deterministic report, sha256-manifest idempotency, email channel, per-BRD memory (`agents/memory.py`) |

Orchestration lives in `graph.py` (LangGraph `StateGraph`): classify → retrieve
→ generate → judge, with `fail → generate` retries capped by `MAX_JUDGE_RETRIES`.
Shared state is `state.py`; the typed contracts between agents are `schemas.py`.

## Tests

```bash
.venv\Scripts\python.exe -m pytest tests -q          # 88 passed, 2 skipped, offline
set RUN_LLM_TESTS=1 && pytest tests -q               # + live-gateway eval gate & pipeline
```

- **Offline by default:** every agent is tested with mock LLM responses — no
  API cost, no flakiness.
- **Eval-gated:** `tests/test_eval_gate.py` (opt-in) fails the run if the
  classifier drops below 90% on `eval/eval_set.jsonl` — the CI regression gate.
- **Guardrail tests:** `tests/test_guardrails.py` — injected BRDs are refused,
  dangerous generated code (`os.system`, `eval`, raw sockets, …) is blocked at
  the judge gate.
- **Live verification:** the two sample BRDs pass end to end on the real
  gateway; re-runs are idempotent.

## Ground rules honoured

Open-source only · runs locally or in a container (no gateway beyond the LLM
endpoint) · every loop bounded · no secrets in the repo (`.env` is gitignored)
· only judge-passing code is ever delivered · BRD input is treated as
untrusted and guarded · generated code runs only in a restricted subprocess
with a hard timeout.

## Known limitations

- React artifacts get structural checks (esbuild JSX parse, default export,
  component presence) but no browser render test — no headless browser in scope.
- Ruff gate is `--isolated --select E9,F821,F401` (real defects only); broader
  style enforcement is intentionally left out of the LLM loop.
- Guardrails are heuristic regex scans, not a security firewall — the LLM
  rubric review is the semantic second layer.
- Memory is a local JSON store with a mem0-shaped interface; swapping in mem0
  means replacing `agents/memory.py` only.