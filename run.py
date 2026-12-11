"""CLI entrypoint. Try it now, before implementing anything:

    python run.py data/sample_brd.md

Runs A1 (BRD → requirements), then the per-requirement graph
(classify → retrieve → generate → judge, loop bounded), then A6 delivery
(layer-organised files + report, idempotent, remembered for next time)."""
import argparse
import hashlib
import sys

# Windows consoles default to cp1252 which can't print arrows/em-dashes.
# Force UTF-8 so output never crashes on Unicode characters.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from pathlib import Path
from typing import Callable, Optional, Sequence

from config import settings, get_callbacks
from agents import a1_brd_reader, a6_delivery
from agents.memory import MemoryStore
from graph import build_graph


def confirm_delivery(artifact_count: int, approve: bool,
                     input_fn: Callable[[str], str] = input) -> bool:
    """Require a human confirmation before code or email delivery."""
    if artifact_count == 0:
        return True
    if approve:
        return True
    print(f"\nReady to deliver {artifact_count} validated artifact(s).")
    try:
        answer = input_fn("Approve file and email delivery? [y/N]: ")
    except EOFError:
        print("No approval received; delivery cancelled.")
        return False
    return answer.strip().lower() in {"y", "yes"}


def main(argv: Optional[Sequence[str]] = None):
    parser = argparse.ArgumentParser(description="Generate reviewed code from a BRD.")
    parser.add_argument("brd", help="Path to a BRD file")
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Explicitly approve delivery without an interactive prompt",
    )
    args = parser.parse_args(argv)

    brd_name = Path(args.brd).name
    callbacks = get_callbacks()

    memory = MemoryStore()
    prior = memory.recall(brd_name)
    if prior:
        print(f"memory: {len(prior)} record(s) from a prior run of this BRD")
        print(f"  last: {prior[-1]['text']}")

    requirements = a1_brd_reader.run(args.brd)
    print(f"A1 → {len(requirements)} requirement(s)")
    brd_hash = hashlib.sha256(Path(args.brd).read_bytes()).hexdigest()[:24]

    artifacts = []
    req_summary = []
    checkpoint_path = Path(settings().checkpoint_db)
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    from langgraph.checkpoint.sqlite import SqliteSaver

    with SqliteSaver.from_conn_string(str(checkpoint_path)) as checkpointer:
        app = build_graph(checkpointer=checkpointer)
        for req in requirements:
            thread_id = f"{brd_hash}:{req.id}"
            out = app.invoke(
                {"requirement": req, "attempts": 0},
                config={
                    "callbacks": callbacks,
                    "configurable": {"thread_id": thread_id},
                },
            )
            r = out.get("requirement", req)
            v = out.get("verdict")
            status = "pass" if (v and v.passed) else "fail"
            artifact = out.get("artifact") if (v and v.passed) else None
            print(f"  {r.id}  [{r.layer}]  attempts={out.get('attempts', 0)}  → {status}")
            req_summary.append({
                "id": r.id, "title": r.title, "layer": r.layer,
                "attempts": out.get("attempts", 0), "status": status,
                "file": artifact.filename if artifact else "",
            })
            if artifact:
                artifacts.append(artifact)

    if not confirm_delivery(len(artifacts), args.approve):
        return

    summary = {"brd": brd_name, "requirements": req_summary,
               "delivered": len(artifacts)}
    for artifact in artifacts:
        req = next(r for r in requirements if r.id == artifact.requirement_id)
        attempts = next(
            row["attempts"] for row in req_summary if row["id"] == req.id)
        memory.add(brd_name, f"{req.id} delivered {artifact.filename}",
                   {"req_id": req.id, "layer": req.layer, "attempts": attempts})

    delivery = a6_delivery.run(artifacts, summary)
    d = delivery["directory"]
    print(f"A6 → written {len(d['written'])}, skipped {len(d['skipped'])}"
          f" (identical), errors {len(d['errors'])} → {settings().output_dir}")


if __name__ == "__main__":
    main()
