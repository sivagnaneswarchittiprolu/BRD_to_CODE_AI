"""Offline tests for A6 (delivery + memory) — tmp dirs, no network."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from agents import a6_delivery
from agents.a6_delivery import (deliver_directory, deliver_email,
                                render_report, run)
from agents.memory import MemoryStore
from config import settings
from schemas import CodeArtifact

PY_ARTIFACT = CodeArtifact(requirement_id="REQ-1", language="python",
                           filename="customer_sign_in.py",
                           body="def main():\n    print('signed in')\n\n"
                                "if __name__ == '__main__':\n    main()\n",
                           notes="")
REACT_ARTIFACT = CodeArtifact(requirement_id="REQ-2", language="react",
                              filename="ticket_form.jsx",
                              body="export default function TicketForm() {\n"
                                   "  return <form/>;\n}\n",
                              notes="")


@pytest.fixture
def tmp_settings(tmp_path, monkeypatch):
    s = settings()
    monkeypatch.setattr(s, "output_dir", str(tmp_path / "out"))
    monkeypatch.setattr(s, "smtp_host", "")
    monkeypatch.setattr(s, "smtp_to", "")
    return tmp_path


def test_directory_delivery_organises_by_layer(tmp_settings):
    result = deliver_directory([PY_ARTIFACT, REACT_ARTIFACT])
    assert result.errors == []
    assert result.written == ["backend/customer_sign_in.py",
                              "frontend/ticket_form.jsx"]
    assert (tmp_settings / "out" / "backend" / "customer_sign_in.py").is_file()
    assert (tmp_settings / "out" / "frontend" / "ticket_form.jsx").is_file()
    assert (tmp_settings / "out" / "manifest.json").is_file()


def test_idempotent_second_call_is_a_noop(tmp_settings):
    deliver_directory([PY_ARTIFACT, REACT_ARTIFACT])
    py_file = tmp_settings / "out" / "backend" / "customer_sign_in.py"
    before = py_file.read_text(encoding="utf-8")

    result = deliver_directory([PY_ARTIFACT, REACT_ARTIFACT])

    assert result.written == []
    assert len(result.skipped) == 2
    assert result.errors == []
    assert py_file.read_text(encoding="utf-8") == before   # never rewritten


def test_changed_content_is_rewritten_others_skipped(tmp_settings):
    deliver_directory([PY_ARTIFACT, REACT_ARTIFACT])
    changed = PY_ARTIFACT.model_copy(update={"body": "print('v2')\n"})
    result = deliver_directory([changed, REACT_ARTIFACT])
    assert result.written == ["backend/customer_sign_in.py"]
    assert result.skipped == ["frontend/ticket_form.jsx"]


def test_email_skipped_cleanly_when_not_configured(tmp_settings):
    result = deliver_email("report", "subject")
    assert result.channel == "email"
    assert result.errors == []
    assert result.skipped == ["not configured"]


def test_email_fails_safely_on_unreachable_host(tmp_settings, monkeypatch):
    s = settings()
    monkeypatch.setattr(s, "smtp_host", "smtp.invalid-test-host.invalid")
    monkeypatch.setattr(s, "smtp_port", 25)
    monkeypatch.setattr(s, "smtp_to", "ops@example.com")
    result = deliver_email("report", "subject")     # must not raise
    assert result.channel == "email"
    assert len(result.errors) == 1


def test_report_renders_requirements_and_channels(tmp_settings):
    summary = {"brd": "sample_brd.md",
               "requirements": [{"id": "REQ-1", "layer": "backend",
                                 "attempts": 1, "status": "pass",
                                 "file": "customer_sign_in.py"}],
               "delivered": 1}
    dir_result = deliver_directory([PY_ARTIFACT])
    report = render_report([PY_ARTIFACT], summary, [dir_result])
    assert "sample_brd.md" in report
    assert "| REQ-1 | backend | 1 | pass | customer_sign_in.py |" in report
    assert "skipped (identical)" not in report       # first run: written, not skipped


def test_memory_add_then_recall(tmp_settings):
    store = MemoryStore(str(tmp_settings / "memory"))
    store.add("sample_brd.md", "REQ-1 delivered customer_sign_in.py",
              {"req_id": "REQ-1"})
    store.add("sample_brd.md", "REQ-2 delivered ticket_form.jsx", {})
    other = MemoryStore(str(tmp_settings / "memory"))
    got = other.recall("sample_brd.md")
    assert len(got) == 2
    assert got[0]["text"].startswith("REQ-1")
    assert got[0]["metadata"]["req_id"] == "REQ-1"
    assert other.recall("other_brd.md") == []        # scoped per project


def test_corrupt_memory_file_is_treated_as_empty(tmp_settings):
    store = MemoryStore(str(tmp_settings / "memory"))
    store.add("brd.md", "first")
    store.file.write_text("not json{", encoding="utf-8")
    assert MemoryStore(str(tmp_settings / "memory")).recall("brd.md") == []


def test_run_end_to_end_with_report_and_memory(tmp_settings):
    summary = {"brd": "b.md",
               "requirements": [{"id": "REQ-1", "layer": "backend",
                                 "attempts": 1, "status": "pass",
                                 "file": "customer_sign_in.py"}],
               "delivered": 1}
    result = run([PY_ARTIFACT], summary)
    assert result["directory"]["written"] == ["backend/customer_sign_in.py"]
    assert result["email"]["skipped"] == ["not configured"]
    assert (tmp_settings / "out" / "report.md").is_file()
    # second identical run → everything skipped, report untouched
    second = run([PY_ARTIFACT], summary)
    assert second["directory"]["written"] == []
    assert second["directory"]["skipped"] == ["backend/customer_sign_in.py"]
