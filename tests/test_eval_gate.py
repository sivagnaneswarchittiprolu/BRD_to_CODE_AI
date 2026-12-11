"""Step 8: eval-gated CI — the classifier must score >= 90% on the labelled
eval set or the run fails. Live LLM, so opt in with RUN_LLM_TESTS=1."""
import json
import os
from pathlib import Path

import pytest

sys_path = str(Path(__file__).resolve().parents[1])
if sys_path not in __import__("sys").path:
    __import__("sys").path.insert(0, sys_path)

from agents.a2_classifier import Classifier, apply_threshold

GATE_THRESHOLD = 0.9


def _eval_rows():
    p = Path(__file__).resolve().parents[1] / "eval" / "eval_set.jsonl"
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()
            if line.strip()]


@pytest.mark.skipif(os.getenv("RUN_LLM_TESTS") != "1",
                    reason="live-gateway eval gate — opt in with RUN_LLM_TESTS=1")
def test_classifier_eval_gate():
    rows = _eval_rows()
    clf = Classifier()
    correct = 0
    misses = []
    for row in rows:
        got = apply_threshold(clf.classify(row["text"])).layer
        if got == row["layer"]:
            correct += 1
        else:
            misses.append(f"{row['id']}: expect={row['layer']} got={got}")
    accuracy = correct / len(rows)
    assert accuracy >= GATE_THRESHOLD, (
        f"classifier regression: {accuracy:.0%} < {GATE_THRESHOLD:.0%} "
        f"— misses: {misses}")