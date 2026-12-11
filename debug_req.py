"""Debug one requirement through the graph — shows judge feedback on failure.
Run: python debug_req.py data/sample_brd.md REQ-1"""
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, ".")

from agents import a1_brd_reader
from graph import build_graph


def main():
    brd, req_id = sys.argv[1], sys.argv[2]
    reqs = a1_brd_reader.run(brd)
    req = next(r for r in reqs if r.id == req_id)
    print(f"{req.id}: {req.title}")
    for c in req.acceptance_criteria:
        print(f"  - {c}")
    app = build_graph()
    out = app.invoke({"requirement": req, "attempts": 0})
    v = out["verdict"]
    print(f"\nattempts={out['attempts']}  passed={v.passed}")
    print(f"scores: {v.scores}")
    print(f"feedback: {v.feedback}")
    if out.get("artifact"):
        print(f"\n--- generated body (first 40 lines) ---")
        print("\n".join(out["artifact"].body.splitlines()[:40]))


if __name__ == "__main__":
    main()
