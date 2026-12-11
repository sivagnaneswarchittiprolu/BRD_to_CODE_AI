"""Offline tests for A2 with a mock classifier — no API cost, deterministic."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.a2_classifier import (Classification, apply_threshold,
                                  load_few_shot_examples, run)
from schemas import Requirement


class MockClassifier:
    """Returns the layer encoded in the text as 'layer:<x>' for determinism,
    or a fixed low-confidence answer when marked 'unsure'."""

    def classify(self, text: str) -> Classification:
        for layer in ("frontend", "backend", "shared"):
            if f"layer:{layer}" in text:
                return Classification(layer=layer, confidence=0.95, reason="mock")
        return Classification(layer="backend", confidence=0.40, reason="mock unsure")


def test_load_few_shot_examples_from_eval_set():
    examples = load_few_shot_examples()
    assert len(examples) == 10          # eval/eval_set.jsonl has 10 rows
    assert all(layer in ("frontend", "backend", "shared") for _, layer in examples)


def test_apply_threshold_escalates_low_confidence():
    c = apply_threshold(Classification(layer="frontend", confidence=0.4))
    assert c.layer == "shared"
    assert c.confidence == 0.4          # confidence preserved, visible in reports


def test_apply_threshold_keeps_high_confidence():
    c = apply_threshold(Classification(layer="frontend", confidence=0.9))
    assert c.layer == "frontend"
    assert c.confidence == 0.9


def test_apply_threshold_never_downgrades_shared():
    c = apply_threshold(Classification(layer="shared", confidence=0.5))
    assert c.layer == "shared"


def test_run_sets_layer_and_confidence():
    req = Requirement(id="T1", title="A form", description="layer:frontend thing")
    state = {"requirement": req}
    out = run(state, classifier=MockClassifier())
    r = out["requirement"]
    assert r.layer == "frontend"
    assert r.confidence == 0.95


def test_run_escalates_unsure():
    req = Requirement(id="T2", title="Vague", description="something unspecific")
    out = run({"requirement": req}, classifier=MockClassifier())
    r = out["requirement"]
    assert r.layer == "shared"          # 0.40 < 0.6 threshold → escalated
    assert r.confidence == 0.40
