"""Smoke tests for the graph wiring — fully offline via mocked agents.

These tests verify control flow: node routing, verdict passing, and judge-loop
boundedness. They use mock model responses (no API cost, no network) so they
are fast and never flaky. Real-LLM behaviour is covered by the per-agent eval
scripts (eval/score_classifier.py) and the per-agent unit tests.

RUN_LLM_TESTS=1 python -m pytest tests/test_pipeline.py re-enables the live
gateway integration check when you explicitly want it.
"""
import os

import pytest
from schemas import CodeArtifact, Requirement, Verdict
import graph
from graph import build_graph
from run import confirm_delivery


# ---------- deterministic agent mocks (offline) ----------

def _mock_classifier(state):
    req = state["requirement"]
    req.layer = "backend"
    req.confidence = 0.95
    return {"requirement": req}


def _mock_generator(state):
    req = state["requirement"]
    attempts = state.get("attempts", 0) + 1
    artifact = CodeArtifact(
        requirement_id=req.id, language="python", filename="t.py",
        body="print('ok')\n", notes="mock")
    return {"artifact": artifact, "attempts": attempts}


def _mock_judge_pass(state):
    return {"verdict": Verdict(passed=True, scores={"deterministic": 1.0},
                               feedback="all checks passed")}


def _mock_judge_fail(state):
    return {"verdict": Verdict(passed=False, scores={"deterministic": 0.0},
                               feedback="forced failure")}


def _patch_agents(monkeypatch, judge):
    # patch BEFORE build_graph(): nodes bind agent .run at compile time
    monkeypatch.setattr(graph.a2_classifier, "run", _mock_classifier)
    monkeypatch.setattr(graph.a4_generator, "run", _mock_generator)
    monkeypatch.setattr(graph.a5_judge, "run", judge)


def test_pipeline_runs_end_to_end(monkeypatch):
    _patch_agents(monkeypatch, _mock_judge_pass)
    app = build_graph()
    req = Requirement(id="T1", title="t", description="d")
    out = app.invoke({"requirement": req, "attempts": 0})
    assert out["verdict"] is not None
    assert out["verdict"].passed is True
    assert out["artifact"] is not None
    assert out["artifact"].requirement_id == "T1"


def test_judge_loop_is_bounded(monkeypatch):
    # even if the judge always failed, attempts must stop at the cap
    _patch_agents(monkeypatch, _mock_judge_fail)
    app = build_graph()
    req = Requirement(id="T2", title="t", description="d")
    out = app.invoke({"requirement": req, "attempts": 0})
    assert out["attempts"] <= 3
    assert out["verdict"] is not None
    assert out["verdict"].passed is False      # we still get a verdict when giving up
    assert out["artifact"] is not None         # last attempt is still delivered


def test_graph_persists_checkpoint_state(monkeypatch, tmp_path):
    from langgraph.checkpoint.sqlite import SqliteSaver

    _patch_agents(monkeypatch, _mock_judge_pass)
    config = {"configurable": {"thread_id": "test-brd:REQ-1"}}
    with SqliteSaver.from_conn_string(str(tmp_path / "checkpoints.sqlite")) as saver:
        app = build_graph(checkpointer=saver)
        req = Requirement(id="REQ-1", title="t", description="d")
        out = app.invoke({"requirement": req, "attempts": 0}, config=config)
        assert out["verdict"].passed

        restored_app = build_graph(checkpointer=saver)
        snapshot = restored_app.get_state(config)
        assert snapshot.values["requirement"].id == "REQ-1"
        assert snapshot.values["verdict"].passed
        assert snapshot.values["artifact"].filename == "t.py"


def test_delivery_requires_explicit_approval():
    assert confirm_delivery(1, approve=False, input_fn=lambda _: "no") is False
    assert confirm_delivery(1, approve=False, input_fn=lambda _: "yes") is True
    assert confirm_delivery(1, approve=True) is True
    assert confirm_delivery(0, approve=False) is True


def test_delivery_is_cancelled_when_input_is_unavailable():
    def no_input(_prompt):
        raise EOFError

    assert confirm_delivery(1, approve=False, input_fn=no_input) is False


@pytest.mark.skipif(os.getenv("RUN_LLM_TESTS") != "1",
                    reason="live gateway test — opt in with RUN_LLM_TESTS=1")
def test_pipeline_runs_end_to_end_live_llm():
    """Explicit opt-in: the full graph with the real GLM gateway."""
    app = build_graph()
    req = Requirement(id="T3", title="Sign-in endpoint",
                      description="Email+password sign-in with hashed passwords "
                                  "and a 30-minute session.")
    out = app.invoke({"requirement": req, "attempts": 0})
    assert out["verdict"] is not None
    assert out["artifact"] is not None
