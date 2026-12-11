"""Cross-run memory: recall what previous runs delivered (mem0-swappable).

A tiny local JSON store scoped per project/BRD. The interface — `add(project,
text, metadata)` / `recall(project, limit)` — matches what mem0 would expose,
so swapping in mem0 later means replacing this class, not the callers.
"""
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


class MemoryStore:
    """Append-only JSON memory, scoped per project. Thread-hostile by design —
    the pipeline is single-process."""

    def __init__(self, path: Optional[str] = None):
        base = Path(path) if path else Path("./.memory")
        base.mkdir(parents=True, exist_ok=True)
        self.file = base / "memory.json"

    def _load(self) -> List[dict]:
        if not self.file.exists():
            return []
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []          # corrupted memory is treated as empty, not fatal

    def _save(self, entries: List[dict]) -> None:
        self.file.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def add(self, project: str, text: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Remember one event, scoped to the project/BRD name."""
        entries = self._load()
        entries.append({
            "project": project,
            "text": text,
            "metadata": metadata or {},
            "ts": time.time(),
        })
        self._save(entries)

    def recall(self, project: str, limit: int = 5) -> List[dict]:
        """Most recent `limit` events for this project (oldest first)."""
        entries = [e for e in self._load() if e.get("project") == project]
        return entries[-limit:]
