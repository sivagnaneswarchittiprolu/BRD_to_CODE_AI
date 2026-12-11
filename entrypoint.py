"""Container entrypoint: ensures Chroma KB is seeded, then execs the command."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from config import settings


def ensure_kb_seeded() -> None:
    chroma_dir = Path(settings().chroma_dir)
    chroma_dir.mkdir(parents=True, exist_ok=True)
    sqlite_file = chroma_dir / "chroma.sqlite3"
    if not sqlite_file.exists():
        print(f"[entrypoint] Seeding Chroma KB into {chroma_dir}...")
        subprocess.run([sys.executable, "kb/seed_kb.py"], check=True)


def main() -> None:
    s = settings()
    for path_str in (s.output_dir, s.memory_dir, str(Path(s.checkpoint_db).parent), ".ui_uploads"):
        Path(path_str).mkdir(parents=True, exist_ok=True)

    ensure_kb_seeded()

    cmd = sys.argv[1:] or [sys.executable, "web_ui.py", "--host", "0.0.0.0", "--port", "8080"]
    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main()
