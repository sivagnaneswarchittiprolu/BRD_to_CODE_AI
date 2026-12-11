# "Done when" — acceptance checks per step

Each step has a visible bar. Don't polish; hit the bar and move on. Hints nudge,
they don't solve.

## Step 0 — Tracing & eval set
**Done when:** one run appears as a trace in Langfuse, and `eval/eval_set.jsonl`
has ~10 rows.
*Hint:* add `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY` to `.env`; the handler is
already wired in `config.get_callbacks()`. No keys? You can run without tracing.

## Step 1 — GLM connection
**Done when:** a one-off `get_llm().invoke("ping")` returns text.
*Hint:* The pipeline uses Gemini through Google's API; configure a Gemini API key.

## Step 2 — A1 BRD Reader
**Done when:** `run.py` prints the *real* requirements from `data/sample_brd.md`
(you should see ~6), each typed and validated.
*Hint:* `with_structured_output(list[Requirement])` beats parsing text by hand.

## Step 3 — A2 Classifier
**Done when:** every row in `eval/eval_set.jsonl` is routed to the right layer
(score it — aim high), with a confidence on each.
*Hint:* start few-shot; a scikit-learn model over embeddings is the stretch.

## Step 4 — A3 Retriever
**Done when:** for "paginated ticket list", the top results include the Pagination
and paginate functions, filtered to the right layer, with their `path` as citation.
*Hint:* run `kb/seed_kb.py` first. Vector search alone, then add BM25, then rerank.

## Step 5 — A4 Generator
**Done when:** the generated file for a requirement runs (python) or renders (react)
with no hand-editing, and visibly reuses a retrieved function.
*Hint:* put the retrieved snippets in the prompt; enforce the CodeArtifact contract.

## Step 6 — A5 Judge
**Done when:** deliberately break the generator (e.g. emit a syntax error) and the
judge catches it and triggers a regenerate; good code passes. Loop stays bounded.
*Hint:* cheap deterministic checks first (ruff, a timed subprocess), LLM-judge second.

## Step 7 — A6 + memory
**Done when:** a full run writes organised files; running the SAME BRD again changes
nothing (idempotent); the agent recalls something from a prior run (mem0).
*Hint:* hash content for idempotency; scope mem0 memory per project/thread.

## Step 8 — Harden
**Done when:** `pytest` runs the eval set as a gate and fails on a regression; a
prompt-injection string in the BRD is caught; it runs as a local CLI.
*Hint:* guardrails on the *input* (BRD is untrusted) and the *output* (the code).
