"""Offline tests for A4 with a mock LLM — no API cost, deterministic."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.a4_generator import (GeneratedCode, assemble_context,
                                 build_messages, filename_for, run)
from schemas import CodeArtifact, Requirement, RetrievedFunction, Verdict

PYTHON_BODY = ("def main():\n"
               "    return 'ok'\n\n"
               "if __name__ == '__main__':\n"
               "    main()\n")


class _StructuredOutputStub:
    """Wraps a callable so the agent can call `.invoke(messages)` on it."""

    def __init__(self, fn):
        self._fn = fn

    def invoke(self, messages):
        return self._fn(messages)


class _StubLLM:
    """Returns a fixed GeneratedCode — validates the contract offline."""

    def __init__(self, body, capture=None):
        self._body = body
        self._capture = capture

    def with_structured_output(self, schema):
        def fn(messages):
            if self._capture is not None:
                self._capture.append(messages)
            return GeneratedCode(body=self._body, notes="stub", used_snippets=[])
        return _StructuredOutputStub(fn)

SNIPPET = RetrievedFunction(
    name="paginate_query", layer="backend",
    path="kb/functions/backend/paginate.py",
    signature="# name: paginate_query",
    description="Apply limit/offset pagination to a list.",
    score=0.03,
)

REACT_SNIPPET = RetrievedFunction(
    name="Pagination", layer="frontend",
    path="kb/functions/frontend/Pagination.jsx",
    signature="// name: Pagination",
    description="Previous/next pagination controls.",
    score=0.03,
)


def test_run_produces_contract_for_backend():
    req = Requirement(id="REQ-1", title="Ticket pagination",
                      description="Paginate the ticket list.", layer="backend")
    out = run({"requirement": req, "retrieved": [SNIPPET], "attempts": 0},
              llm=_StubLLM(PYTHON_BODY))
    assert out["attempts"] == 1
    a = out["artifact"]
    assert isinstance(a, CodeArtifact)
    assert a.requirement_id == "REQ-1"
    assert a.language == "python"
    assert a.filename == "ticket_pagination.py"
    assert a.body == PYTHON_BODY


def test_frontend_maps_to_react_jsx():
    req = Requirement(id="REQ-2", title="Ticket table", description="Show tickets.",
                      layer="frontend")
    out = run({"requirement": req, "retrieved": [REACT_SNIPPET], "attempts": 0},
              llm=_StubLLM("<div>ok</div>"))
    a = out["artifact"]
    assert a.language == "react"
    assert a.filename == "ticket_table.jsx"


def test_prompt_contains_snippet_and_citation():
    captured = []
    llm = _StubLLM(PYTHON_BODY, capture=captured)
    req = Requirement(id="REQ-1", title="T", description="D", layer="backend")
    run({"requirement": req, "retrieved": [SNIPPET], "attempts": 0}, llm=llm)
    prompt = str(captured[0])
    assert "paginate_query" in prompt
    assert "kb/functions/backend/paginate.py" in prompt   # genuine citation


def test_retry_includes_prior_feedback():
    captured = []
    llm = _StubLLM(PYTHON_BODY, capture=captured)
    req = Requirement(id="REQ-1", title="T", description="D", layer="backend")
    verdict = Verdict(passed=False, scores={"syntax": 0.0},
                      feedback="SyntaxError: unexpected indent on line 3")
    run({"requirement": req, "retrieved": [SNIPPET], "attempts": 1,
         "verdict": verdict}, llm=llm)
    prompt = str(captured[0])
    assert "PRIOR ATTEMPT FEEDBACK" in prompt
    assert "unexpected indent" in prompt


def test_first_pass_has_no_feedback_block():
    captured = []
    llm = _StubLLM(PYTHON_BODY, capture=captured)
    req = Requirement(id="REQ-1", title="T", description="D", layer="backend")
    run({"requirement": req, "retrieved": [SNIPPET], "attempts": 0}, llm=llm)
    assert "PRIOR ATTEMPT FEEDBACK" not in str(captured[0])


def test_budget_drops_least_relevant_snippet():
    big = RetrievedFunction(name="Big", layer="backend",
                            path="kb/functions/backend/paginate.py",
                            signature="# name: Big", description="",
                            score=0.0)
    # ~5000 tokens of filler inside the snippet file is not possible (real file
    # is tiny), so instead shrink the budget directly.
    req = Requirement(id="REQ-1", title="T", description="D", layer="backend")
    msgs = build_messages(req, [SNIPPET, big], None)
    context_start = str(msgs).find("LIBRARY SNIPPETS")
    # with a 1-token budget only the most relevant snippet survives
    from agents.a4_generator import SNIPPET_BUDGET_TOKENS  # noqa: F401
    from agents.a4_generator import _snippet_block
    ctx = assemble_context([SNIPPET, big], budget_tokens=1)
    assert "paginate_query" in ctx       # most relevant kept even if over budget
    assert "[2] Big" not in ctx          # least relevant dropped


def test_empty_body_raises_immediately():
    req = Requirement(id="REQ-1", title="T", description="D", layer="backend")
    try:
        run({"requirement": req, "retrieved": [], "attempts": 0},
            llm=_StubLLM(""))
        assert False, "empty body should raise"
    except ValueError:
        pass


def test_filename_slug_is_deterministic():
    req = Requirement(id="REQ-1", title="Customer sign-in.", description="",
                      layer="backend")
    assert filename_for(req, "python") == "customer_sign_in.py"
    assert filename_for(req, "python") == filename_for(req, "python")


def test_strip_fences_handles_wrapping_fence():
    from agents.a4_generator import _strip_fences
    assert _strip_fences("```python\nprint(1)\n```") == "print(1)"


def test_strip_fences_cuts_trailing_markdown_prose():
    """The REQ-2 digest failure mode: code, then a stray fence and prose."""
    from agents.a4_generator import _strip_fences
    body = "def f():\n    return 1\n```\n\n**Acceptance criterion mapping**\n- ok"
    assert _strip_fences(body) == "def f():\n    return 1"


def test_strip_fences_clean_body_unchanged():
    from agents.a4_generator import _strip_fences
    body = "def f():\n    return 1\n"
    assert _strip_fences(body) == body
