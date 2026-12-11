"""Offline tests for A1 with a mock LLM — no API cost, deterministic."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.a1_brd_reader import (ParsedBRD, _join, run, split_text,
                                  TestCaseItem, TSItem)


class _StructuredOutput:
    """Wraps a callable so the agent can call `.invoke(messages)` on it."""

    def __init__(self, fn):
        self._fn = fn

    def invoke(self, messages):
        return self._fn(messages)


class MockLLM:
    """Returns a fixed ParsedBRD — validates the schema + join logic offline."""

    def with_structured_output(self, schema):
        def fake_extract(_messages):
            return ParsedBRD(
                technical_solution_items=[
                    TSItem(ts_id="TS1", title="Sign-in",
                           description="Email+password sign in, hashed passwords, 30 min session."),
                    TSItem(ts_id="TS2", title="Ticket form",
                           description="Subject + description form, disabled until filled, toast on save."),
                ],
                test_cases=[
                    TestCaseItem(tc_id="TC1", text="Invalid creds rejected; session expires after 30 min."),
                    TestCaseItem(tc_id="TC2", text="Submit disabled until fields filled; toast appears."),
                ],
            )
        return _StructuredOutput(fake_extract)


def test_split_short_text_is_single_chunk():
    assert len(split_text("hello world")) == 1


def test_split_overflow_splits_on_sections():
    section = "## Section\n" + "word " * 400 + "\n"
    text = section * 10  # ~10 sections, each > 800 tokens... total ~ > 14000
    chunks = split_text(text, max_tokens=1000)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c) <= 1200 * 4  # rough char guard, real guard is token count


def test_join_maps_tc_to_ts():
    reqs = _join(
        "sample.md",
        [TSItem(ts_id="TS1", title="A", description="d1"),
         TSItem(ts_id="TS2", title="B", description="d2")],
        [TestCaseItem(tc_id="TC1", text="c1"), TestCaseItem(tc_id="TC2", text="c2"),
         TestCaseItem(tc_id="TC7", text="orphan")],
    )
    assert len(reqs) == 3
    assert reqs[0].id == "REQ-1"
    assert reqs[0].acceptance_criteria == ["c1"]
    assert reqs[1].acceptance_criteria == ["c2"]
    assert reqs[2].id.startswith("REQ-TC7")     # orphan TC preserved
    assert reqs[0].source == "sample.md — Technical Solution/TS1"


def test_run_with_mock_llm(tmp_path):
    brd = tmp_path / "brd.md"
    brd.write_text("# BRD\n## 2. Technical Solution\n- TS1 — A. Do it.\n- TS2 — B. Do that.\n")
    reqs = run(str(brd), llm=MockLLM())
    assert len(reqs) == 2
    assert reqs[0].layer is None                # layer only set later by A2
    assert reqs[0].id == "REQ-1"


def test_run_empty_file_raises(tmp_path):
    empty = tmp_path / "empty.md"
    empty.write_text("")
    try:
        run(str(empty), llm=MockLLM())
        assert False, "should have raised"
    except ValueError:
        pass
