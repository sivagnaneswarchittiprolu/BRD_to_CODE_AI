# Command Reference — every way to run this project

All commands are run from the project root
(`C:\Users\SivaGnaneswarChittip\Downloads\code-factory`). Windows (PowerShell)
commands are shown first; macOS/Linux variants where they differ.

---

## 0. First run in 60 seconds

```powershell
# Windows PowerShell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # then open .env and paste your Gemini API key
python kb\seed_kb.py
python run.py data\sample_brd.md --approve
```

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then paste your Gemini API key into .env
python kb/seed_kb.py
python run.py data/sample_brd.md --approve
```

Result: reviewed code appears in `out\backend\*.py` and `out\frontend\*.jsx`,
plus `out\report.md`. Every command below assumes the venv is active.

---

## 1. Setup (once)

| Command | What it does |
|---|---|
| `python -m venv .venv` | Create an isolated Python environment (keeps this project's packages separate from your system) |
| `.venv\Scripts\activate` | Activate it (PowerShell). CMD: `.venv\Scripts\activate.bat`. Linux/macOS: `source .venv/bin/activate` |
| `pip install -r requirements.txt` | Install all dependencies (langgraph, chromadb, pydantic, pytest, ruff, …) |
| `copy .env.example .env` | Create your local config file — **never committed** (it's in `.gitignore`) |

Then edit `.env` and set:

```
LLM_API_KEY=your_real_key          # required — use a Google Gemini API key
LLM_MODEL=gemini-2.5-flash
```

Optional keys (leave blank to skip): `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY`
(tracing), `SMTP_*` + `DELIVERY_EMAIL_TO` (email delivery channel), `MEMORY_DIR`.

> **Windows console note:** PowerShell defaults to cp1252, which can't print
> arrows/em-dashes. `run.py` and `debug_req.py` force UTF-8 themselves. For any
> other script that prints Unicode, prefix with `-X utf8`:
> `python -X utf8 eval\score_classifier.py`

---

## 2. Seed the knowledge base (once, or after editing `kb/functions/`)

```powershell
python kb\seed_kb.py
```

Indexes the 15 reusable functions in `kb/functions/` into a local Chroma
database at `.chroma/`. First run downloads a ~79 MB embedding model (cached
afterwards). Expected output:

```
Indexed 15 functions into './.chroma' (collection 'functions').
```

---

## 3. Run the full pipeline

```powershell
python run.py data\sample_brd.md --approve          # support-portal BRD (6 requirements)
python run.py data\sample_brd_2.md --approve        # inventory-reorder BRD (5 requirements)
python run.py path\to\your_brd.md --approve         # any .md / .pdf / .docx BRD
```

- `--approve` skips the interactive delivery prompt (CI/non-interactive).
  Without it, A6 asks `Approve file and email delivery? [y/N]:` before writing.
- Expected output:

```
A1 → 6 requirement(s)
  REQ-1  [backend]   attempts=1  → pass
  REQ-2  [frontend]  attempts=1  → pass
  ...
A6 → written 4, skipped 0 (identical), errors 0 → ./out
```

- **Idempotency check** — run the same BRD again; identical artifacts are
  skipped and memory recalls the prior run:

```
memory: 4 record(s) from a prior run of this BRD
  last: REQ-5 delivered email_on_new_ticket.py
A6 → written 1, skipped 3 (identical), errors 0 → ./out
```

- A requirement that fails the judge after its retry cap prints `→ fail` and
  is **not** delivered — that is correct behaviour, visible in `out\report.md`.

**Where output lands:** `out\backend\*.py`, `out\frontend\*.jsx`,
`out\manifest.json` (content hashes — the idempotency ledger),
`out\report.md` (human-readable run report). Cross-run memory: `.memory\memory.json`.
Checkpoints: `.checkpoints\code_factory.sqlite`.

---

## 4. Debug a single requirement

```powershell
python debug_req.py data\sample_brd.md REQ-3
```

Runs just one requirement through the graph and prints the judge's scores,
feedback, and the first 40 lines of generated code. REQ ids are `REQ-1`,
`REQ-2`, … in document order (A1 prints them in step 3's output).

---

## 5. Run the tests

```powershell
python -m pytest tests -q                                    # full offline suite (~8s, $0)
python -m pytest tests\test_a5_judge.py -v                   # one file, verbose
python -m pytest tests\test_a3_retriever.py::test_layer_filtering_excludes_wrong_layer  # one test
```

Live-gateway tests (real LLM calls, ~10 min, opt-in):

```powershell
$env:RUN_LLM_TESTS = "1"; python -m pytest tests -q          # PowerShell
```
```bash
RUN_LLM_TESTS=1 python -m pytest tests -q                    # bash
```

Expected: `76 passed, 2 skipped` offline (the 2 skips are the live tests,
which pass when opted in).

What the suite covers: every agent with mock LLMs, guardrails (injected BRDs
refused, dangerous code blocked), checkpointing across app instances,
idempotent delivery, and the bounded judge loop.

---

## 6. Score the classifier against the labelled eval set

```powershell
python -X utf8 eval\score_classifier.py
```

Runs the few-shot classifier over all 10 rows of `eval\eval_set.jsonl` with
the live model and prints per-row OK/MISS plus accuracy. The eval gate
(`tests\test_eval_gate.py`, opt-in) fails the build below 90%.

---

## 7. Run a delivered artifact yourself

Generated Python files are self-testing executables:

```powershell
python out\backend\nightly_stock_check.py
```

Prints PASS/FAIL lines for its acceptance criteria and always exits 0
(expected domain errors are caught and reported, not crashed).
React files are components — inspect them, or drop them into any React app.

---

## 8. Lint the project itself (optional)

```powershell
python -m ruff check .
```

## 9. Reset / clean state (all safe to delete)

| Command | Removes | Effect on next run |
|---|---|---|
| `Remove-Item -Recurse -Force .chroma` | vector index | re-run `python kb\seed_kb.py` |
| `Remove-Item -Recurse -Force out` | delivered artifacts + manifest | fresh delivery, nothing skipped |
| `Remove-Item -Recurse -Force .memory` | cross-run memory | memory recall starts empty |
| `Remove-Item -Recurse -Force .checkpoints` | LangGraph checkpoints | runs start from scratch |
| `python -m pytest tests -q` afterwards | — | everything still passes |

---

## 10. Quick troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `RuntimeError: LLM_API_KEY is not set` | `.env` missing or key blank | copy `.env.example` → `.env`, paste key |
| `Chroma collection 'functions' not found` | KB not seeded | `python kb\seed_kb.py` |
| `UnicodeEncodeError: 'charmap' codec` | Windows console codepage | scripts self-fix; for others use `python -X utf8 …` |
| Gemini API connection errors / timeouts | temporary network/API issue | client already retries 3×; re-run |
| A requirement prints `→ fail` | judge rejected after retry cap | read its feedback: `python debug_req.py <brd> REQ-n` |
| Second run rewrites files | content actually changed | expected — LLM output varies slightly; identical content is always skipped |