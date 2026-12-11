"""Offline tests for A5 — deterministic checks and rubric review with mocks."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.a5_judge import (RubricReview, _py_compile_check, _ruff_autofix,
                             deterministic_checks, run)
from schemas import CodeArtifact, Requirement

GOOD_PY = ("def main():\n"
           "    tickets = list(range(45))\n"
           "    page = tickets[0:20]\n"
           "    print(f'{len(page)} tickets on page 1')\n\n"
           "if __name__ == '__main__':\n"
           "    main()\n")

BROKEN_PY = "def main(:\n    return 1\n"


class _StructuredOutputStub:
    def __init__(self, fn):
        self._fn = fn

    def invoke(self, messages):
        return self._fn(messages)


class _StubLLM:
    """Fixed rubric result; records the last prompt for assertions."""

    def __init__(self, review):
        self._review = review
        self.last_prompt = None

    def with_structured_output(self, schema):
        def fn(messages):
            self.last_prompt = str(messages)
            return self._review
        return _StructuredOutputStub(fn)


def _artifact(body, language="python", filename="ticket_pagination.py"):
    return CodeArtifact(requirement_id="REQ-3", language=language,
                        filename=filename, body=body, notes="")


def test_compile_check_catches_syntax_error():
    err = _py_compile_check(BROKEN_PY)
    assert err is not None
    assert "SyntaxError" in err


def test_compile_check_accepts_valid_python():
    assert _py_compile_check(GOOD_PY) is None


def test_deterministic_gate_fails_on_syntax_error():
    issues = deterministic_checks(_artifact(BROKEN_PY))
    assert issues
    assert any("SyntaxError" in i for i in issues)


def test_deterministic_gate_passes_good_python():
    issues = deterministic_checks(_artifact(GOOD_PY))
    # ruff may or may not flag style details; the hard requirements are
    # compile + sandbox. Accept no issues, or only informational lint ones.
    hard = [i for i in issues if "SyntaxError" in i or "sandbox" in i]
    assert hard == [], f"hard failures present: {hard}"


def test_deterministic_gate_rejects_crashing_code():
    bad = "raise RuntimeError('boom')\n"
    issues = deterministic_checks(_artifact(bad))
    assert any("sandbox" in i for i in issues), issues


def test_react_artifact_requires_default_export():
    issues = deterministic_checks(_artifact("const x = 1\n", language="react"))
    assert any("default export" in i for i in issues)


def test_react_artifact_rejects_invalid_jsx():
    body = "export default function Panel() { return <div>broken }\n"
    issues = deterministic_checks(_artifact(body, language="react"))
    assert any("JSX syntax check failed" in issue for issue in issues), issues


def test_react_artifact_accepts_valid_jsx():
    body = "export default function Panel() { return <div>ok</div>; }\n"
    assert deterministic_checks(_artifact(body, language="react")) == []


def test_run_fails_fast_on_syntax_error_without_llm():
    """LLM must not be called when the deterministic gate already fails."""
    llm = _StubLLM(RubricReview(meets_requirement=True, satisfies_criteria=True,
                                safe_and_idiomatic=True, feedback="fine"))
    req = Requirement(id="REQ-3", title="Ticket list", description="D",
                      acceptance_criteria=["shows 20 per page"], layer="frontend")
    state = {"requirement": req, "artifact": _artifact(BROKEN_PY)}
    out = run(state, llm=llm)
    assert out["verdict"].passed is False
    assert llm.last_prompt is None          # LLM never invoked
    assert "deterministic" in out["verdict"].scores


def test_run_passes_good_code_with_mock_rubric():
    llm = _StubLLM(RubricReview(meets_requirement=True, satisfies_criteria=True,
                                safe_and_idiomatic=True, feedback="solid"))
    req = Requirement(id="REQ-3", title="Ticket list", description="D",
                      acceptance_criteria=["shows 20 per page"], layer="frontend")
    state = {"requirement": req, "artifact": _artifact(GOOD_PY)}
    out = run(state, llm=llm)
    assert out["verdict"].passed is True
    assert out["verdict"].scores["meets_requirement"] == 1.0
    assert out["verdict"].feedback == "all checks passed"


def test_run_fails_when_rubric_rejects():
    llm = _StubLLM(RubricReview(meets_requirement=True, satisfies_criteria=False,
                                safe_and_idiomatic=True,
                                feedback="missing the empty state"))
    req = Requirement(id="REQ-3", title="Ticket list", description="D",
                      acceptance_criteria=["empty state shown"], layer="frontend")
    state = {"requirement": req, "artifact": _artifact(GOOD_PY)}
    out = run(state, llm=llm)
    assert out["verdict"].passed is False
    assert "empty state" in out["verdict"].feedback


def test_prompt_carries_criteria_for_rubric():
    llm = _StubLLM(RubricReview(meets_requirement=True, satisfies_criteria=True,
                                safe_and_idiomatic=True, feedback="ok"))
    req = Requirement(id="REQ-3", title="T", description="D",
                      acceptance_criteria=["20 per page"], layer="frontend")
    run({"requirement": req, "artifact": _artifact(GOOD_PY)}, llm=llm)
    assert "20 per page" in llm.last_prompt
    assert "CODE:" in llm.last_prompt

def test_autofix_removes_unused_import():
    body = "import time\nfrom typing import List\n\n\ndef main() -> int:\n    return 1\n"
    fixed = _ruff_autofix(body)
    assert "import time" not in fixed
    assert "def main() -> int:" in fixed          # logic untouched
    assert fixed != body


def test_autofix_clean_body_is_unchanged():
    body = "def main() -> int:\n    return 1\n"
    assert _ruff_autofix(body) == body


def test_unused_import_no_longer_burns_retry():
    """The REQ-1 (BRD2) failure mode: only defect is an unused import.
    Must now pass the gate without any LLM retry."""
    body = ("import time\n"
            "\n"
            "def main() -> None:\n"
            "    print('flagged')\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    main()\n")
    artifact = CodeArtifact(requirement_id="REQ-1", language="python",
                            filename="nightly_stock_check.py", body=body,
                            notes="")
    llm = _StubLLM(RubricReview(meets_requirement=True, satisfies_criteria=True,
                                safe_and_idiomatic=True, feedback="fine"))
    req = Requirement(id="REQ-1", title="Nightly stock check",
                      description="Flag items below threshold.",
                      acceptance_criteria=["below threshold flagged"],
                      layer="backend")
    out = run({"requirement": req, "artifact": artifact}, llm=llm)
    assert out["verdict"].passed is True
    assert out["artifact"].body == body.replace("import time\n", "", 1)


def test_react_artifact_not_autofixed():
    jsx = "export default function A() {\n  return <div>x</div>;\n}\n"
    artifact = CodeArtifact(requirement_id="R", language="react",
                            filename="a.jsx", body=jsx, notes="")
    fixed = _ruff_autofix(artifact.body)      # ruff is python-only: no-op
    assert fixed == jsx
