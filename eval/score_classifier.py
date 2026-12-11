"""Score the classifier against eval/eval_set.jsonl — the Step 3 'done when' bar.
Run: python eval/score_classifier.py  (use the venv python, -X utf8 on Windows)"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.a2_classifier import Classifier, apply_threshold


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    eval_path = Path(__file__).resolve().parents[1] / "eval" / "eval_set.jsonl"
    rows = [json.loads(line) for line in eval_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    clf = Classifier()
    correct = 0
    escalated = 0
    for row in rows:
        c = apply_threshold(clf.classify(row["text"]))
        if c.confidence < 0.6 and c.layer == "shared":
            escalated += 1
        mark = "OK  " if c.layer == row["layer"] else "MISS"
        if c.layer == row["layer"]:
            correct += 1
        print(f"{row['id']}  expect={row['layer']:<8} got={c.layer:<8} "
              f"conf={c.confidence:.2f}  {mark}")
    print(f"\naccuracy: {correct}/{len(rows)}  ({escalated} escalated to shared)")


if __name__ == "__main__":
    main()
