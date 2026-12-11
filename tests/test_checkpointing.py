"""Checkpointing tests: LangGraph state persists to SQLite and a FRESH app
instance on the same DB can read it back — i.e. runs are resumable across
processes. Uses mock agents so it is fully offline."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from schemas import CodeArtifact, Requirement, Verdict
import graph
from graph import build_graph, thread_id_for


def _mock_classifier(state):
    req = state["requirement"]
    req.layer = "backend"
    req.confidence = 0.95
    return {"requirement": req}


def _mock_generator(state):
    req = state["requirement"]
    attempts = state.get("attempts", 0) + 1
    artifact = CodeArtifact(requirement_id=req.id, language="python",
                            filename="t.py", body="print('ok')\n", notes="mock")
    return {"artifact": artifact, "attempts": attempts}


def _mock_judge_pass(state):
    return {"verdict": Verdict(passed=True, scores={"deterministic": 1.0},
                               feedback="all checks passed")}


def _patch(monkeypatch, judge):
    monkeypatch.setattr(graph.a2_classifier, "run", _mock_classifier)
    monkeypatch.setattr(graph.a4_generator, "run", _mock_generator)
    monkeypatch.setattr(graph.a5_judge, "run", judge)


def _saver(db_path):
    from langgraph.checkpoint.sqlite import SqliteSaver
    return SqliteSaver(sqlite3.connect(str(db_path), check_same_thread=False))


def test_state_persists_across_app_instances(tmp_path, monkeypatch):
    _patch(monkeypatch, _mock_judge_pass)
    db = tmp_path / "cp.sqlite"

    app1 = build_graph(checkpointer=_saver(db))
    req = Requirement(id="T1", title="t", description="d")
    tid = thread_id_for("brd.md", "T1")
    cfg = {"configurable": {"thread_id": tid}}
    out = app1.invoke({"requirement": req, "attempts": 0}, config=cfg)
    assert out["verdict"].passed is True

    # a NEW app instance over the SAME db file must see the persisted state
    app2 = build_graph(checkpointer=_saver(db))
    snap = app2.get_state(cfg)
    assert snap.values["artifact"].requirement_id == "T1"
    assert snap.values["verdict"].passed is True
    assert snap.values["attempts"] == 1


def test_thread_ids_are_stable_and_scoped():
    assert thread_id_for("a.md", "REQ-1") == thread_id_for("a.md", "REQ-1")
    assert thread_id_for("a.md", "REQ-1") != thread_id_for("a.md", "REQ-2")
    assert thread_id_for("a.md", "REQ-1") != thread_id_for("b.md", "REQ-1")


def test_checkpoint_db_file_is_created(tmp_path, monkeypatch):
    _patch(monkeypatch, _mock_judge_pass)
    db = tmp_path / "cp.sqlite"
    app = build_graph(checkpointer=_saver(db))
    app.invoke({"requirement": Requirement(id="T2", title="t", description="d"),
                "attempts": 0},
               config={"configurable": {"thread_id": thread_id_for("b.md", "T2")}})
    assert db.exists() and db.stat().st_size > 0