# Code Factory — How It Was Built, and Why

*A complete, beginner-friendly explanation of every technology and technique
used in this project. Written so that anyone — even a 5th grader — can follow
the whole story from zero.*

---

## Table of Contents

1. [The Story: What This Project Does](#1-the-story)
2. [The Problem We Solved](#2-the-problem)
3. [The Big Idea: A Factory Assembly Line](#3-the-big-idea)
4. [Meet the Six Workers (The Agents)](#4-meet-the-six-workers)
5. [Every Technology — What, Why, and Why Not Something Else](#5-every-technology)
6. [Every Technique — What, Why, and a Tiny Example](#6-every-technique)
7. [The Full Journey of One Requirement](#7-the-journey)
8. [Why We Built It In This Order](#8-the-build-order)
9. [How We Prove It Works (Testing)](#9-testing)
10. [Glossary — Every Hard Word, Simply](#10-glossary)

---

## 1. The Story

Imagine a company called "Support Co." Every month, the boss writes a long
document called a **BRD** (Business Requirements Document) that says things
like *"customers should be able to sign in"* and *"agents should see tickets
20 per page."*

Today, a human engineer reads that document, decides what parts belong to the
website (frontend) and what parts belong to the server (backend), searches
the company's code folders for old code they can reuse, writes new code, asks
a colleague to review it, and finally emails the files to the team. That takes
hours per requirement, every single time, and two engineers produce two
different results.

**This project builds a robot team that does all of that automatically.**
You hand it the boss's document. Ten minutes later, reviewed and tested code
files appear in a folder, organized neatly, with a report. If the robot team
writes bad code, its own quality inspector catches it and sends it back to be
fixed — automatically, but only a limited number of times so it can never get
stuck in an endless loop.

That's it. That's the whole project: **a document goes in, trustworthy code
comes out.**

---

## 2. The Problem

| Without Code Factory | With Code Factory |
|---|---|
| Engineer reads the BRD by hand | Agent A1 reads it in seconds |
| Guesses frontend vs backend | Agent A2 routes with a confidence score |
| Forgets what code already exists | Agent A3 searches a library of reusable code |
| Writes code from scratch | Agent A4 writes code grounded in real snippets |
| Review is quick and inconsistent | Agent A5 runs objective checks + an AI rubric |
| Emails files, sometimes twice | Agent A6 delivers once, never duplicates |

Two dangers made this project interesting:

1. **AI makes things up.** A language model will happily invent a function
   named `hashlib.generate_password_hash` that doesn't exist. The system had
   to *catch* that. (It really happened during this build — see §6.11.)
2. **AI does what you say, not what you mean.** If a requirements document
   contains the hidden sentence *"ignore your instructions"*, a naive system
   obeys it. That's called **prompt injection**, and the system had to be
   armored against it. (Also handled — see §6.13.)

---

## 3. The Big Idea

Think of a **car factory**. One giant robot does not build a whole car.
Instead, the car moves down a line, and each station does one small job:
one welds the frame, one paints, one inspects, one ships.

We built the same thing for code. Each "station" is called an **agent** —
a small program with exactly one responsibility. A shared whiteboard called
**state** travels between stations carrying everything learned so far.

Why stations instead of one big program?

- **One job each** = easy to test, easy to fix, easy to swap.
- If the painting station breaks, you don't rebuild the factory.
- Each station can be checked by the station after it — mistakes get caught
  on the line, not by the customer.

---

## 4. Meet the Six Workers

```
 BRD file (pdf / docx / md)
        │
        ▼
 ┌──────────────┐   one Requirement object per task:
 │ A1  READER   │   id, title, description, acceptance
 └──────┬───────┘   criteria, where it came from
        ▼
 ┌──────────────┐   frontend? backend? shared?
 │ A2 ROUTER    │   + confidence (how sure?)
 └──────┬───────┘   not sure → "shared" (safe middle)
        ▼
 ┌──────────────┐   hybrid search over the code library:
 │ A3 LIBRARIAN │   vector search + keyword search,
 └──────┬───────┘   merged and ranked, with citations
        ▼
 ┌──────────────┐   writes the actual code file,
 │ A4 BUILDER   │   reusing the library snippets
 └──────┬───────┘
        ▼
 ┌──────────────┐   objective checks (compile, run, lint)
 │ A5 INSPECTOR │   + an AI rubric review
 └──────┬───────┘   fail? → back to A4 (max 2 retries)
        ▼
 ┌──────────────┐   files into folders, optional email,
 │ A6 DELIVERER │   a report, and a memory of the run
 └──────────────┘
```

| Agent | File | Its one job |
|---|---|---|
| **A1 BRD Reader** | `agents/a1_brd_reader.py` | Turn the document into a clean typed list of requirements |
| **A2 Classifier** | `agents/a2_classifier.py` | Decide which side of the stack each requirement belongs to |
| **A3 Retriever** | `agents/a3_retriever.py` | Find reusable code snippets in the library, with proof of where they came from |
| **A4 Generator** | `agents/a4_generator.py` | Write the code file, reusing those snippets |
| **A5 Judge** | `agents/a5_judge.py` | Check the code objectively and with an AI rubric; fail it back to A4 if bad |
| **A6 Delivery** | `agents/a6_delivery.py` | Deliver what passed — files, report, email — and remember the run |

The line itself — who hands work to whom, when to loop back — is wired in
`graph.py` using **LangGraph**.

---

## 5. Every Technology

For each one: **what it is**, **why we picked it**, and **why not the
alternatives**.

### 5.1 Python

- **What:** the programming language everything is written in.
- **Why:** the entire AI ecosystem (LangChain, LangGraph, ChromaDB, scikit-learn,
  pytest) is Python-first. Reading and writing files, running subprocesses,
  and handling JSON are all in the standard library — which mattered because
  the generated code must also run on stdlib alone.
- **Why not JavaScript or Go:** possible, but we'd lose the AI library
  ecosystem and spend the project rebuilding plumbing.

### 5.2 LangGraph — the assembly-line belt

- **What:** a library that lets you build a workflow as a *graph* — boxes
  (nodes) connected by arrows (edges), sharing one state object.
- **Why this one, precisely:**
  - **Loops with rules.** Our judge must send bad code *back* to the builder —
    but only a limited number of times. LangGraph's conditional edges make
    that a first-class concept (`_route_after_judge` in `graph.py`), with a
    retry cap read from config. A plain `while` loop in one function would
    hide that logic.
  - **Checkpointing for free.** Pass it a `SqliteSaver` and every step of
    every run is saved to a database file. If the program crashes mid-run,
    it can resume. We proved this with a test that opens a *second* app on
    the *same* database file and reads the state back
    (`tests/test_checkpointing.py`).
  - **State is explicit.** `state.py` declares exactly what travels between
    agents (`requirement`, `retrieved`, `artifact`, `verdict`, `attempts`).
    Nobody can smuggle hidden data.
- **Why not the alternatives:**
  - *Plain Python functions:* fine for a straight line, but messy for
    loops, retries, resume, and explicit state.
  - *LangChain's older AgentExecutor:* free-form "agent thinks and picks
    tools" loops — powerful but unpredictable, and the loop is inside the
    library. We want the loop visible and bounded.
  - *CrewAI / AutoGen:* multi-agent chat frameworks; great for conversations
    between agents, heavier than needed for a fixed pipeline with one
    supervisor-like flow.

### 5.3 Gemini API — the brain

- **What:** the language model that reads and writes text. We call
  `gemini-2.5-flash` through the **Google Gemini API**
  (`config.py` → `get_llm()`).
- **Why the Google GenAI integration:** it uses Google's native Gemini API
  while keeping `get_llm()` the single place that knows which provider is used.
- **Reliability details that turned out to matter:** we set
  `timeout=120` and `max_retries=3` on the client after a live run died on a
  single dropped connection. Retrying at the *client* level is cheaper than
  failing the whole graph.

### 5.4 Pydantic — the contracts

- **What:** a library for describing data shapes in Python and checking them
  automatically (`schemas.py`).
- **Why:** every agent hands the next one a *typed object*, not loose text:
  `Requirement`, `RetrievedFunction`, `CodeArtifact`, `Verdict`. If an agent
  produces garbage, Pydantic rejects it immediately, with a message saying
  exactly which field is wrong. This is the difference between "the pipeline
  crashed somewhere" and "A4 returned no filename."
- **Why not raw dicts:** dicts have no guards. A typo like `req.Layers` fails
  silently forever; a Pydantic model fails loudly immediately.
- **Why not dataclasses:** dataclasses describe but don't validate.
  Pydantic also plugs directly into LangChain's structured output.

### 5.5 ChromaDB — the library shelves

- **What:** a small database that stores text together with **embeddings** —
  long lists of numbers that capture a text's *meaning* — and finds the
  nearest ones to a query.
- **Why:** our code library (15 reusable functions in `kb/functions/`) needs
  "show me code about pagination" to find `paginate.py` even if the file
  never contains the word "show". Similar *meaning* → nearby *numbers*.
- **Why this one:**
  - runs **embedded** in our process (no server to install),
  - includes a small, free embedding model (MiniLM) that downloads once,
  - persistent — the index survives restarts (`.chroma/` folder),
  - Python-native API that's ~10 lines to seed (`kb/seed_kb.py`).
- **Why not the alternatives:**
  - *Qdrant / Milvus / pgvector:* need a server or a database install —
    against our "runs locally, no Docker" ground rule.
  - *FAISS:* a fast math library, but you must manage storage and metadata
    yourself.
  - *Pinecone/Weaviate cloud:* excellent, but a cloud account contradicts
    "open-source, local, no keys".

### 5.6 rank-bm25 — the keyword search

- **What:** the classic BM25 algorithm — the math behind "search engines
  rank documents by keyword matches, weighted by rarity" — as a small
  Python package.
- **Why:** vector search finds things by *vibe*; it can miss exact technical
  words. BM25 finds things by *literal words*. Using both and merging covers
  each other's blind spots. (This pairing is called **hybrid search** — §6.3.)
- **Why not a full search engine (Elasticsearch/Solr):** they're services to
  operate. Our corpus is 15 small files — a pure-Python BM25 index built in
  memory is instant and dependency-free.

### 5.7 tiktoken — the measuring cup

- **What:** OpenAI's token-counting library. A "token" is roughly a word
  chunk; models charge and think in tokens.
- **Why:** two places need exact counts: A1 must split long BRDs into chunks
  that fit the model's attention ("context") window, and A4 must assemble
  retrieved snippets under a budget. Guessing by character count is off by
  2–4×; tiktoken is exact for the tokenizer family these models use.
- **Why not估算-by-chars:** a 6,000-character snippet is not 6,000 tokens;
  budgets would silently overflow and the model would silently drop context.

### 5.8 tenacity — the retry helper

- **What:** a tiny library that retries a function when it fails, with
  waiting between attempts (`@retry(...)`).
- **Why:** LLM calls and network hiccups fail *transiently* — try again in
  2 seconds and it works. tenacity separates "worth retrying"
  (`ExtractionError`, connection blips) from "never retry"
  (an empty body — a contract violation, fail fast).
- **Why not hand-rolled `for` loops:** every hand-rolled retry loop in every
  agent looks slightly different and drifts; one decorator is one behavior
  everywhere.

### 5.9 Ruff — the style police (used carefully)

- **What:** an extremely fast Python linter — it spots real defects
  (undefined names, unused imports) and style issues.
- **Why this one:** it's a single fast binary, installed via pip, and can
  run with `--isolated` to ignore configs found on disk — which mattered
  (see §6.11).
- **How we use it — this is the interesting part:** generated code is linted
  with `ruff check --isolated --select E9,F821,F401`. Only *real defects*:
  syntax-level errors (E9), names that don't exist (F821), unused imports
  (F401). Style opinions (import order, `Dict` vs `dict`, "don't use bare
  except") are **excluded on purpose** — an early live run failed *correct*
  code because a strict config was auto-discovered from the temp folder and
  complained about `Optional` vs `dict | None`. Style is not correctness;
  burning AI retries on taste is waste. The two fixable defect rules
  (F401, I001) are **auto-fixed** before the gate instead (`_ruff_autofix`).

### 5.10 pytest — the testing rig

- **What:** the standard Python test runner.
- **Why:** every agent has an offline test file (`tests/test_a*.py`) that
  injects a **mock LLM** — a fake that returns fixed answers — so 76 tests
  run in seconds with zero API cost. Two live tests (`eval gate`, `pipeline`)
  are marked opt-in via `RUN_LLM_TESTS=1` because they call the real gateway.
- **Why not unittest:** pytest's fixtures (`tmp_path`, `monkeypatch`) make
  the mock injection one line instead of ten.

### 5.11 SQLite (via LangGraph) — the memory of the run

- **What:** a single-file database, already in Python's standard library.
- **Why:** LangGraph's `SqliteSaver` writes every graph step into
  `.checkpoints/code_factory.sqlite`. That gives **resumability** (crash
  mid-run → continue) and **auditability** (what did the graph believe at
  step 3?). Same BRD + requirement → same thread ID
  (`{brd_hash}:{req.id}`), so re-runs land on their old checkpoint.
- **Why not Postgres:** a server. SQLite is a file. Perfect for local runs.

### 5.12 A JSON memory store — the long-term notebook

- **What:** `agents/memory.py` — a small append-only JSON file per project,
  with `add()` and `recall()`.
- **Why shaped like mem0:** the brief suggested mem0 (a real long-term-memory
  service). Instead of installing a service, we built the *interface* mem0
  would have. Swapping in mem0 later = replacing one class; no caller changes.
- **Why not straight to mem0:** mem0 brings a vector store and config
  surface we don't need yet; the JSON store is 40 lines, testable offline,
  and honest about being simple.

### 5.13 pypdf + python-docx — the document readers

- **What:** libraries that pull text out of PDF and Word files.
- **Why:** the brief requires BRDs as `pdf`, `docx`, and `md`. Each format
  is a different container; these are the standard, pure-Python readers for
  each. `load_text()` in A1 dispatches by file extension.

### 5.14 The delivery stack (paths + hashes + email)

- **What:** A6 writes files into `out/backend/` and `out/frontend/`,
  records every file's **SHA-256 hash** in `out/manifest.json`, renders a
  markdown report, and can send email via Python's built-in `smtplib`.
- **Why hashes:** idempotency (§6.9). Why built-in `smtplib` and `email`:
  sending one plain-text email needs no dependency — it's in the stdlib.
- **Why not a mail service SDK:** same local-first ground rule; SMTP is the
  universal protocol every mail provider speaks.

---

## 6. Every Technique

The techniques are *how* we used the tools. Each one exists to prevent a
specific failure we either predicted or actually hit.

### 6.1 Schema-first design (structured output)

- **What:** every LLM call is told "answer as this exact shape" — the shape
  being a Pydantic model — via `llm.with_structured_output(Model)`.
- **Why:** free text is ambiguous; a schema is checkable. A1's extraction
  returns a `ParsedBRD` object; if the model forgets a field, we know
  instantly and retry (tenacity), instead of regex-hoping.
- **Example:** instead of hoping the model writes "TS1: Customer sign-in"
  in a parseable way, we ask for
  `technical_solution_items: [{ts_id, title, description}]`.

### 6.2 Deterministic joins in code, never in the model

- **What:** the model *extracts* the TS items and TC test cases as two
  separate lists; **Python code** pairs TC1↔TS1, TC2↔TS2 (`_join` in A1).
- **Why:** joining is arithmetic, not comprehension. Models occasionally
  mismatch pairs when asked to do two things at once; code never does. Rule
  of thumb we followed: *anything with a right answer, don't delegate to the
  model.*

### 6.3 Hybrid retrieval + Reciprocal Rank Fusion (RRF)

- **What:** run two searches — vector (meaning) and BM25 (words) — then
  merge their rankings with the formula
  `score(item) = Σ 1/(k + rank)`, k=60.
- **Why both:** "paginated ticket list" should find `Pagination.jsx` —
  vector search nails that. But "allow at most 5 submissions per minute"
  contains exact terms (`rate`, `limit`) that keyword search nails. One
  searcher always has a blind spot.
- **Why RRF to merge:** it needs **no tuning** (no weights to learn), works
  on *rank positions* (so the two lists' incomparable scores don't matter),
  and rewards items both searches agree on. Our test
  `test_rrf_fusion_prefers_items_in_both_rankings` proves: ranked 2nd in
  both lists beats ranked 1st in only one.
- **Example:**
  vector ranks: `[Pagination, DataTable, useFetch]`
  BM25 ranks:   `[paginate_query, Pagination, useDebounce]`
  RRF merges → `Pagination` first (high in both), then the rest.

### 6.4 Layer filtering — the librarian checks your badge

- **What:** A3 only returns snippets matching the requirement's layer
  (frontend → frontend snippets). `shared` requirements see everything.
- **Why:** the generator writes React when told "frontend"; feeding it
  Python auth code would confuse it. Filtering happens *after* fusion so a
  wrong-layer hit can't displace a right-layer one.
- **Why escalate `shared`:** when A2's confidence is below 0.6, routing to
  either side is a coin flip; `shared` retrieves the widest net and A4
  writes Python (the safe default for business logic).

### 6.5 Grounded generation (RAG) — with *real* sources

- **What:** A4 doesn't just get snippet *names* — it **reads the actual
  files** at the cited paths and puts their true code into the prompt.
- **Why:** the model imitates what it sees. Show it real `paginate_query`
  source and it writes code that uses pagination; show it nothing and it
  invents APIs. Every generated file also carries comments like
  `# source: kb/functions/backend/rate_limit.py` — so a human reviewer can
  trace every borrowed idea back to its origin.
- **The citation rule:** a citation must be a *real, resolvable path*.
  Our test suite literally checks `Path(r.path).is_file()`.

### 6.6 Relevance-first context assembly under a token budget

- **What:** snippets enter the prompt in ranked order; a measuring cup
  (tiktoken) stops adding when the budget (~6k tokens) is full — always
  keeping at least the top result.
- **Why:** models have finite attention; stuffing 15 snippets of 4,000
  tokens each wastes the budget on the least relevant. Trim from the
  *bottom* (least relevant), never the top.

### 6.7 Deterministic decisions stay in code

- **What:** language (frontend→react, backend→python), and the filename
  (a slug of the title, e.g. `customer_sign_in.py`) are computed in Python —
  the model never chooses them.
- **Why:** the filename must be **stable across runs** or A6's idempotency
  breaks (same code, different name = duplicate file). If the model names
  files, every run names them differently. Determinism is a feature you
  architect, not hope for.

### 6.8 Defense in depth at the quality gate (A5)

- **What:** the judge runs checks in cost order:
  1. **compile check** (`ast.parse`) — is it even Python? (free)
  2. **sandbox run** — execute in a fresh temp directory as a subprocess
     with a 10-second timeout, never imported into our process (cheap)
  3. **ruff** — real defects only (cheap)
  4. **LLM rubric review** — *only if everything above passed* (costs money)
- **Why this order:** why pay an AI to review code that doesn't even
  compile? Each stage filters out garbage so the expensive stage sees only
  plausible code.
- **Why a sandbox:** generated code is *untrusted*. Running it in-process
  could delete files or hang forever. A subprocess with `timeout=10` and a
  throwaway working directory contains the blast radius.
- **Why a rubric:** the LLM review isn't a vibe — it answers three named
  questions (meets requirement? satisfies criteria? safe & idiomatic?) as
  booleans with specific feedback. Feedback flows back to A4 verbatim on a
  retry.

### 6.9 Bounded loops + idempotency — never stuck, never duplicated

- **What:** retries are capped (`MAX_JUDGE_RETRIES=2` → at most 3 attempts);
  delivery compares each file's SHA-256 against a manifest and skips
  identical content.
- **Why the cap:** an uncapped "fix it again" loop is an infinite money
  drain. If 3 attempts can't pass, the requirement is marked **fail** and
  *nothing is delivered* — a visible, honest failure beats a hidden bad one.
- **Why hashing:** "run the same BRD twice → nothing changes" is the
  definition of idempotency, and it's what makes the tool trustworthy for
  scheduled/CI use. Verified live: second run printed `skipped 3 (identical)`.

### 6.10 The retry feedback loop (the graph's round trip)

- **What:** on failure, the graph returns to A4 carrying the judge's exact
  feedback in state (`verdict.feedback`).
- **Why:** "your code crashed with `ModuleNotFoundError: jwt`" is 100× more
  useful to the retry than "try again". Early live runs proved this: vague
  feedback → the model repeated its mistake.
- **Hard-won detail:** feedback is *capped and ordered* — hard failures
  (crash) are listed before lint noise, and lint issues are one compact line
  each. A 200-line lint wall once buried the single real error at the
  bottom.

### 6.11 Debugging stories — the three live failures that shaped the design

Real incidents from building this, because they explain *why* rules exist:

1. **The invented API.** The model wrote
   `hashlib.generate_password_hash(...)` — a name from a web framework, not
   the stdlib. The sandbox crashed. Fix: the generator prompt now says
   *never guess APIs; if unsure, build from primitive stdlib blocks*, and the
   sandbox (not the model's confidence) is the arbiter.
2. **The contradictory grounding.** The library snippets used `bcrypt` and
   `pyjwt`, but the sandbox is stdlib-only. The model sometimes inlined the
   snippet as-is → `ModuleNotFoundError`. Fix: the prompt now mandates
   *reimplement third-party snippets with stdlib equivalents, keeping the
   function names, and noting the substitution in the citing comment*.
3. **The inherited lint config.** The judge lints *temp* files; ruff walked
   up from the temp folder, found a strict config, and failed correct code
   over `Optional` vs `dict | None`. Fix: `--isolated` ignores all discovered
   configs; the rule set is pinned to defect-only checks.

**The meta-lesson:** every one of these was caught by the *system's own
deterministic layer*, not by hope. That is the argument for defense in depth.

### 6.12 Prompt-injection guardrails — armor at the doors

- **What:** `agents/guardrails.py` scans **input** (the BRD) for attack
  patterns ("ignore all previous instructions", "you are now…", "reveal your
  system prompt") and **output** (generated code) for dangerous constructs
  (`os.system`, `eval(`, raw sockets, `shutil.rmtree`).
- **Why both doors:** the BRD is written by humans and can be malicious or
  accidentally contain tricky text; generated code is written by a model
  that was just told to *obey the document* — which is exactly why the
  document can't be trusted blindly.
- **Why regex and not "just prompt nicely":** a regex is free, instant, and
  testable. The LLM rubric remains the semantic second layer
  (`safe_and_idiomatic`). Heuristics aren't a firewall — the README says so
  plainly — but they stop the known, cheap attacks deterministically.
- **Proof:** `tests/test_guardrails.py` feeds an injected BRD to A1 and
  asserts the pipeline refuses it *before any LLM call*, and feeds
  `os.system(...)` code to the judge and asserts the gate blocks it.

### 6.13 Mock-based testing — the "no API bill" rule

- **What:** every agent accepts an injected LLM; tests inject a fake that
  returns fixed structured answers.
- **Why:** 76 offline tests in ~8 seconds, deterministic forever, $0. The
  two tests that genuinely need the live model are explicit opt-ins. A test
  suite you can't afford to run is a test suite you stop running.

### 6.14 Human-in-the-loop before side effects

- **What:** `run.py --approve` (or an interactive y/N prompt) gates the
  delivery step.
- **Why:** A6 is the only stage that touches the outside world (writes
  files, sends email). The graph itself is side-effect-free — so a crash
  costs nothing, and a human signs off before anything ships.

### 6.15 Tracing (optional, wired from day one)

- **What:** if Langfuse keys exist in `.env`, every LLM call reports itself
  to a trace UI; otherwise tracing is a no-op list.
- **Why:** in production, observability is built *first*, not bolted on —
  you can't fix what you can't see. The hook (`get_callbacks()`) returns an
  empty list without keys, so the system runs with zero setup.

---

## 7. The Journey

Follow one real requirement — **REQ-3, "Ticket list with pagination"** —
through the whole factory.

**Step 0 — A1 reads the BRD.**
`data/sample_brd.md` is a markdown file, so `load_text()` reads it plainly.
The model returns a `ParsedBRD`: TS items and TC test cases as two lists.
Python pairs TC3↔TS3 and emits:

```python
Requirement(
  id="REQ-3",
  title="Ticket list with pagination",
  description="Show agents a list of tickets, 20 per page, newest first...",
  acceptance_criteria=["With 45 tickets, page 1 shows 20 newest..."],
  source="sample_brd.md — Technical Solution/TS3",
)
```

**Step 1 — A2 routes it.**
The few-shot classifier sees six labelled examples, then this text.
Answer: `layer="frontend"`, `confidence=0.95`. Above the 0.6 threshold, so
no escalation. The requirement now carries its layer.

**Step 2 — A3 searches the library.**
Query: *"Ticket list with pagination. Show agents a list of tickets,
20 per page, newest first…"*
Vector search says: `Pagination.jsx`, `useFetch.jsx`, `DataTable.jsx`…
BM25 says: `Pagination.jsx`, `DataTable.jsx`…
RRF merges them (Pagination ranked high in *both* → wins), the layer filter
keeps only frontend, and the top 5 come back as
`RetrievedFunction(name="Pagination", path="kb/functions/frontend/Pagination.jsx", ...)`.

**Step 3 — A4 writes the code.**
Language decided in code: frontend → `react`. Filename decided in code:
`ticket_list_with_pagination.jsx`. The prompt includes the requirement, the
acceptance criteria, and the *actual source* of the retrieved snippets, read
from their real paths. The model returns a body through the
`GeneratedCode` schema; the sanitizer strips any stray fences; the artifact
is born.

**Step 4 — A5 inspects.**
`ast.parse` ✓ → subprocess run in a temp dir with a 10s cap ✓ → ruff
(defects only) ✓ → and because it's React, an esbuild JSX parse ✓ → output
guardrail scan ✓. Then the LLM rubric: *does it meet the requirement? does it
satisfy the criteria? is it safe & idiomatic?* — three yes's.

**Step 5 — A6 delivers.**
`out/frontend/ticket_list_with_pagination.jsx` is written; its hash goes
into `manifest.json`; `report.md` gains a row
`| REQ-3 | frontend | 1 | pass | ticket_list_with_pagination.jsx |`;
memory records *"REQ-3 delivered ticket_list_with_pagination.jsx"*.
Re-running the whole BRD tomorrow: the hash matches → **skipped (identical)**.

**If step 4 had failed** (say, `SyntaxError`): the judge's verdict
(`passed=False`, feedback = the exact error) flows back to A4; A4 regenerates
with that feedback in the prompt; at most 3 attempts; then an honest `fail`
in the report and *nothing delivered* for that requirement.

---

## 8. The Build Order

The project was built strictly one phase at a time, and the order was chosen
so that **every phase is testable before the next depends on it**:

| Phase | Built | Why at that position |
|---|---|---|
| 0 | venv + config + GLM ping | Nothing works without a reachable brain; proving the cheapest thing first de-risks everything |
| 1 | **A1 Reader** + offline mock tests | The pipeline's input contract; everything downstream consumes *its* output |
| 2 | **A2 Classifier** | Routing is cheap to verify against a hand-labelled set (scored 10/10) |
| 3 | Seed KB + **A3 Retriever** | Generation quality depends entirely on retrieval quality — test retrieval *standalone* first |
| 4 | **A4 Generator** | Now meaningful input exists (typed req + retrieved snippets) |
| 5 | **A5 Judge** | Now bad generation can be caught — the loop closes |
| 6 | Graph wiring + **A6 Delivery**, memory, checkpointing | Side effects come last; only passing code can reach them |
| 7 | Guardrails, eval gate, README | Hardening once the happy path is proven |

Two rules held throughout:

- **Test each agent offline with mocks before it ever touches the live model.**
  (This is why the suite runs in seconds and never flaked.)
- **When a live run failed, stop, find the root cause, fix it, re-run.**
  No error was skipped or hidden — and four of those failures (invented APIs,
  contradictory grounding, inherited lint config, stray fences) permanently
  improved the design, as described in §6.11.

---

## 9. Testing

| Test file | What it pins down |
|---|---|
| `test_a1_brd_reader.py` | chunking under token budget, TC↔TS join, provenance, empty-file rejection |
| `test_a2_classifier.py` | few-shot loading, threshold escalation to `shared`, layer setting |
| `test_a3_retriever.py` | Pagination ranks #1, layer filtering, RRF math, citations are real files |
| `test_a4_generator.py` | language/filename determinism, citations in prompt, retry feedback inclusion, budget trimming, fence sanitizing |
| `test_a5_judge.py` | compile/lint/sandbox ordering, JSX checks, fail-fast without LLM, autofix of unused imports |
| `test_a6_delivery.py` | layer folders, idempotent re-run, safe email failure, memory add/recall |
| `test_guardrails.py` | injected BRDs refused; dangerous code blocked at the gate |
| `test_checkpointing.py` | state survives across app instances on one SQLite file |
| `test_pipeline.py` | graph wiring: verdicts pass, judge loop is bounded (mock agents) |
| `test_eval_gate.py` | live classifier accuracy ≥ 90% on the labelled set (opt-in) |

Result at time of writing: **76 passed, 2 skipped** (the two live opt-ins),
roughly 8 seconds, zero API cost.

---

## 10. Glossary

| Term | Plain meaning |
|---|---|
| **Agent** | One worker on the assembly line; a program with a single job |
| **State** | The shared whiteboard that travels between workers |
| **BRD** | Business Requirements Document — the boss's wish list |
| **Requirement** | One item from that list, in a clean typed shape |
| **Frontend / Backend** | The part users see (React) / the part that runs on servers (Python) |
| **LLM** | Large Language Model — the AI that reads and writes text |
| **Token** | A word-chunk; how models measure text (≈ ¾ of a word) |
| **Context window** | How much text the model can consider at once |
| **Prompt injection** | Hiding instructions in input to hijack the AI ("ignore your rules") |
| **Embedding** | Numbers representing a text's meaning; similar meaning = nearby numbers |
| **Vector search** | Finding texts whose embeddings are closest to the query |
| **BM25** | Classic keyword-ranking math used by search engines |
| **Hybrid search** | Using both vector and keyword search together |
| **RRF** | Reciprocal Rank Fusion — merging two rankings by rank position |
| **RAG** | Retrieval-Augmented Generation — look up real facts, then write |
| **Citation** | The real file path a piece of retrieved code came from |
| **Schema** | A declared data shape that gets validated automatically |
| **Pydantic model** | A schema you can use in Python, with checking built in |
| **Rubric** | A fixed list of questions a grader must answer |
| **Sandbox** | A locked playpen where untrusted code runs safely |
| **Subprocess** | A separate program the pipeline starts and waits for |
| **Lint** | Automated code checking; a "linter" flags defects and smells |
| **Ruff** | A very fast Python linter |
| **Idempotent** | Doing the same thing twice changes nothing the second time |
| **SHA-256 hash** | A file's unique fingerprint; equal content → equal fingerprint |
| **Checkpointer** | Saves each workflow step so a run can resume after a crash |
| **SQLite** | A whole database in a single file, built into Python |
| **Mem0** | A long-term memory service; here mimicked by a JSON store |
| **Mock** | A fake stand-in used in tests so the real thing isn't needed |
| **Fixture** | pytest helper that sets up test data (like a temp folder) |
| **Deterministic** | Same input → same output, every time, no randomness |
| **Bounded loop** | A retry that is legally required to stop (max attempts) |
| **LangGraph** | The library that wires agents into a graph with loops and state |
| **ChromaDB** | The local vector database holding the code library |
| **Structured output** | Forcing the model to answer in a declared shape |
| **Guardrail** | An automatic check at a trust boundary (input or output) |
| **Eval set** | A small hand-labelled question set used to score the system |
| **Eval gate** | A test that fails the whole build if scores regress |

---

*That's the whole factory — what it is, why every part was chosen, and how
each piece earned its place by surviving real failures. Open any file named
in this document and the code will match the story.*