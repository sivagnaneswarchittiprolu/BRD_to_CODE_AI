"""Web UI pipeline runner and workspace state inspector.

Wraps the existing six-agent pipeline (A1-A6) and LangGraph graph without
altering core agent logic. Captures per-agent summaries, retry history, live
logs, and SSE progress events for the dashboard.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from agents import a1_brd_reader, a6_delivery
from agents.a4_generator import SNIPPET_BUDGET_TOKENS, count_tokens
from agents.guardrails import InjectionDetected
from agents.memory import MemoryStore
from config import get_callbacks, settings
from graph import build_graph


def _now_iso() -> str:
    return time.strftime("%H:%M:%S")


def _safe_read_text(path: Path, limit: int = 20000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        if len(text) > limit:
            return text[:limit] + "\n... [truncated]"
        return text
    except OSError:
        return ""


def _layer_folder(language: str) -> str:
    return "frontend" if language == "react" else "backend"


def list_sample_brds(root: Path = Path(".")) -> List[Dict[str, Any]]:
    data_dir = root / "data"
    if not data_dir.exists():
        return []
    items = []
    for p in sorted(data_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in {".md", ".txt", ".pdf", ".docx"}:
            preview = _safe_read_text(p, limit=1200) if p.suffix.lower() in {".md", ".txt"} else ""
            items.append({
                "name": p.name,
                "path": p.as_posix(),
                "size": p.stat().st_size,
                "preview": preview,
            })
    return items


def list_kb_functions(kb_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    base = Path(kb_dir or settings().kb_dir)
    if not base.exists():
        return []
    items: List[Dict[str, Any]] = []
    for p in sorted(base.rglob("*")):
        if p.is_file() and p.suffix.lower() in {".py", ".jsx", ".js", ".ts", ".tsx"}:
            layer = p.parent.name if p.parent != base else "shared"
            content = _safe_read_text(p, limit=8000)
            items.append({
                "name": p.stem,
                "layer": layer,
                "path": p.as_posix(),
                "language": "react" if p.suffix.lower() in {".jsx", ".tsx"} else "python",
                "code": content,
            })
    return items


def get_workspace_artifacts(out_dir: Optional[str] = None) -> Dict[str, Any]:
    out = Path(out_dir or settings().output_dir)
    if not out.exists():
        return {"files": [], "manifest": {}, "report": ""}

    manifest_path = out / "manifest.json"
    manifest: Dict[str, str] = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = {}

    report_path = out / "report.md"
    report = _safe_read_text(report_path, limit=30000) if report_path.exists() else ""

    files: List[Dict[str, Any]] = []
    for p in sorted(out.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(out).as_posix()
        if rel in {"manifest.json", "report.md"}:
            continue
        ext = p.suffix.lower()
        lang = "react" if ext in {".jsx", ".tsx", ".js", ".ts"} else "python"
        files.append({
            "rel_path": rel,
            "filename": p.name,
            "layer": p.parent.name if p.parent != out else "root",
            "language": lang,
            "size": p.stat().st_size,
            "sha256": manifest.get(rel, ""),
            "code": _safe_read_text(p, limit=40000),
        })
    return {"files": files, "manifest": manifest, "report": report}


def build_artifacts_zip(
    out_dir: Optional[str] = None,
    rel_paths: Optional[List[str]] = None,
) -> bytes:
    out = Path(out_dir or settings().output_dir).resolve()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if not out.exists():
            return buf.getvalue()
        targets: List[Path] = []
        if rel_paths:
            for rp in rel_paths:
                cand = (out / rp).resolve()
                if cand.is_file() and (out == cand or out in cand.parents):
                    targets.append(cand)
            report = out / "report.md"
            if report.is_file():
                targets.append(report)
        else:
            targets = [p for p in sorted(out.rglob("*")) if p.is_file()]
        seen = set()
        for file_path in targets:
            arc = file_path.relative_to(out).as_posix()
            if arc not in seen:
                seen.add(arc)
                zf.write(file_path, arcname=arc)
    return buf.getvalue()


def _initial_agents_state() -> Dict[str, Dict[str, Any]]:
    return {
        "A1": {
            "id": "A1",
            "name": "BRD Reader",
            "role": "Parse & Guardrail Scan",
            "status": "idle",
            "input_summary": "Waiting for BRD file (.md, .pdf, .docx)",
            "output_summary": "No requirements extracted yet",
            "duration_ms": 0,
            "details": {},
        },
        "A2": {
            "id": "A2",
            "name": "Classifier",
            "role": "Layer Routing & Confidence",
            "status": "idle",
            "input_summary": "Waiting for extracted requirements",
            "output_summary": "No routing decisions yet",
            "duration_ms": 0,
            "details": {},
        },
        "A3": {
            "id": "A3",
            "name": "Knowledge Retriever",
            "role": "Hybrid Chroma + BM25 + RRF",
            "status": "idle",
            "input_summary": "Waiting for classified requirements",
            "output_summary": "No KB citations retrieved yet",
            "duration_ms": 0,
            "details": {},
        },
        "A4": {
            "id": "A4",
            "name": "Code Generator",
            "role": "Grounded Generation",
            "status": "idle",
            "input_summary": "Waiting for requirement + KB snippets",
            "output_summary": "No artifacts generated yet",
            "duration_ms": 0,
            "details": {},
        },
        "A5": {
            "id": "A5",
            "name": "Judge",
            "role": "Deterministic + LLM Rubric Gate",
            "status": "idle",
            "input_summary": "Waiting for generated artifact",
            "output_summary": "No verdicts recorded yet",
            "duration_ms": 0,
            "details": {},
        },
        "A6": {
            "id": "A6",
            "name": "Delivery",
            "role": "Idempotent Files, Email & Memory",
            "status": "idle",
            "input_summary": "Waiting for judge-approved artifacts",
            "output_summary": "Nothing delivered yet",
            "duration_ms": 0,
            "details": {},
        },
    }


@dataclass
class RunRecord:
    run_id: str
    brd_name: str
    brd_path: str
    auto_approve: bool
    status: str = "queued"  # queued | running | awaiting_approval | completed | failed | cancelled
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    error: Optional[str] = None
    current_req_index: int = 0
    total_requirements: int = 0
    current_agent: Optional[str] = None
    brd_preview: str = ""
    memory_recall: List[Dict[str, Any]] = field(default_factory=list)
    agents: Dict[str, Dict[str, Any]] = field(default_factory=_initial_agents_state)
    requirements: List[Dict[str, Any]] = field(default_factory=list)
    logs: List[Dict[str, Any]] = field(default_factory=list)
    delivery: Optional[Dict[str, Any]] = None
    recipient_email: Optional[str] = None
    email_notification: Optional[Dict[str, Any]] = None
    passing_artifacts_raw: List[Any] = field(default_factory=list)
    req_summary_raw: List[Dict[str, Any]] = field(default_factory=list)
    raw_requirements_obj: List[Any] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "brd_name": self.brd_name,
            "brd_path": self.brd_path,
            "auto_approve": self.auto_approve,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "current_req_index": self.current_req_index,
            "total_requirements": self.total_requirements,
            "current_agent": self.current_agent,
            "brd_preview": self.brd_preview,
            "memory_recall": self.memory_recall,
            "agents": self.agents,
            "requirements": self.requirements,
            "logs": self.logs[-300:],
            "delivery": self.delivery,
            "recipient_email": self.recipient_email,
            "email_notification": self.email_notification,
        }


class PipelineManager:
    """Manages pipeline runs, live SSE event broadcasting, and approval gates."""

    def __init__(self, checkpointer_factory: Optional[Callable[[], Any]] = None):
        self._runs: Dict[str, RunRecord] = {}
        self._latest_run_id: Optional[str] = None
        self._lock = threading.Lock()
        self._subscribers: Dict[str, List[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        self._checkpointer_factory = checkpointer_factory

    def get_run(self, run_id: str) -> Optional[RunRecord]:
        with self._lock:
            return self._runs.get(run_id)

    def get_latest_run(self) -> Optional[RunRecord]:
        with self._lock:
            if not self._latest_run_id:
                return None
            return self._runs.get(self._latest_run_id)

    def list_runs(self) -> List[Dict[str, Any]]:
        with self._lock:
            ordered = sorted(self._runs.values(), key=lambda r: r.created_at, reverse=True)
            return [
                {
                    "run_id": r.run_id,
                    "brd_name": r.brd_name,
                    "status": r.status,
                    "total_requirements": r.total_requirements,
                    "created_at": r.created_at,
                    "error": r.error,
                }
                for r in ordered[:20]
            ]

    def subscribe(self, run_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._subscribers.setdefault(run_id, []).append((loop, q))
        return q

    def unsubscribe(self, run_id: str, q: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(run_id, [])
            self._subscribers[run_id] = [(lp, qq) for lp, qq in subs if qq is not q]

    def _emit(self, run_id: str, event_type: str, payload: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers.get(run_id, []))
        msg = {"type": event_type, "payload": payload}
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(self._safe_put, q, msg)
            except RuntimeError:
                pass

    @staticmethod
    def _safe_put(q: asyncio.Queue, item: Dict[str, Any]) -> None:
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def _log(self, run: RunRecord, level: str, agent: str, message: str) -> None:
        entry = {
            "ts": _now_iso(),
            "level": level,
            "agent": agent,
            "message": message,
        }
        run.logs.append(entry)
        self._emit(run.run_id, "log", entry)

    def _broadcast_snapshot(self, run: RunRecord) -> None:
        self._emit(run.run_id, "state", run.to_dict())

    def start_run(
        self,
        brd_path: str,
        brd_name: Optional[str] = None,
        auto_approve: bool = False,
        llm: Any = None,
        recipient_email: Optional[str] = None,
    ) -> RunRecord:
        path = Path(brd_path)
        run_id = uuid.uuid4().hex[:10]
        clean_recipient = (recipient_email or "").strip().lower() or None
        rec = RunRecord(
            run_id=run_id,
            brd_name=brd_name or path.name,
            brd_path=path.as_posix(),
            auto_approve=auto_approve,
            recipient_email=clean_recipient,
            brd_preview=_safe_read_text(path, limit=12000)
            if path.suffix.lower() in {".md", ".txt"}
            else "",
        )
        with self._lock:
            self._runs[run_id] = rec
            self._latest_run_id = run_id

        t = threading.Thread(
            target=self._execute_run,
            args=(rec, llm),
            daemon=True,
        )
        t.start()
        return rec

    def _execute_run(self, run: RunRecord, injected_llm: Any = None) -> None:
        run.status = "running"
        run.started_at = time.time()
        self._log(run, "info", "SYSTEM", f"Starting pipeline for {run.brd_name}")
        self._broadcast_snapshot(run)

        try:
            # --- Memory recall ---
            memory = MemoryStore()
            prior = memory.recall(run.brd_name)
            run.memory_recall = prior
            if prior:
                self._log(
                    run,
                    "info",
                    "A6",
                    f"Recalled {len(prior)} prior memory record(s) for {run.brd_name}",
                )

            # --- A1: BRD Reader ---
            run.current_agent = "A1"
            run.agents["A1"]["status"] = "running"
            run.agents["A1"]["input_summary"] = f"File: {run.brd_name}"
            self._log(run, "info", "A1", f"Parsing BRD and scanning for prompt injection: {run.brd_name}")
            self._broadcast_snapshot(run)

            t0 = time.time()
            raw_text = a1_brd_reader.load_text(run.brd_path)
            if not run.brd_preview:
                run.brd_preview = raw_text[:12000]
            chunks = a1_brd_reader.split_text(raw_text)
            requirements = a1_brd_reader.run(run.brd_path, llm=injected_llm)
            a1_ms = int((time.time() - t0) * 1000)

            run.raw_requirements_obj = requirements
            run.total_requirements = len(requirements)
            run.agents["A1"]["status"] = "passed"
            run.agents["A1"]["duration_ms"] = a1_ms
            run.agents["A1"]["output_summary"] = (
                f"Extracted {len(requirements)} typed requirement(s) across {len(chunks)} chunk(s)"
            )
            run.agents["A1"]["details"] = {
                "filename": run.brd_name,
                "characters": len(raw_text),
                "chunks": len(chunks),
                "guardrail": "passed (no injection patterns detected)",
                "requirements": [r.model_dump() for r in requirements],
            }
            self._log(run, "success", "A1", f"Extracted {len(requirements)} requirement(s) in {a1_ms}ms")

            for req in requirements:
                run.requirements.append({
                    "id": req.id,
                    "title": req.title,
                    "description": req.description,
                    "acceptance_criteria": list(req.acceptance_criteria),
                    "source": req.source,
                    "status": "pending",
                    "classification": None,
                    "retrieved": [],
                    "attempts": [],
                    "final_artifact": None,
                    "final_verdict": None,
                })
            self._broadcast_snapshot(run)

            brd_hash = hashlib.sha256(Path(run.brd_path).read_bytes()).hexdigest()[:24]
            callbacks = get_callbacks()

            # Build LangGraph app (with SqliteSaver unless a custom checkpointer factory is supplied)
            if self._checkpointer_factory is not None:
                with self._checkpointer_factory() as cp:
                    app = build_graph(checkpointer=cp)
                    self._run_requirements_loop(run, requirements, app, brd_hash, callbacks)
            else:
                cp_path = Path(settings().checkpoint_db)
                cp_path.parent.mkdir(parents=True, exist_ok=True)
                from langgraph.checkpoint.sqlite import SqliteSaver
                with SqliteSaver.from_conn_string(str(cp_path)) as cp:
                    app = build_graph(checkpointer=cp)
                    self._run_requirements_loop(run, requirements, app, brd_hash, callbacks)

            # --- Notify registered user after code generation completes for all requirements ---
            self._send_completion_notification(run)

            # --- A6: Approval gate or immediate delivery ---
            passing = run.passing_artifacts_raw
            if len(passing) == 0 or run.auto_approve:
                self._finalize_delivery(run)
            else:
                run.status = "awaiting_approval"
                run.current_agent = "A6"
                run.agents["A6"]["status"] = "awaiting_approval"
                run.agents["A6"]["input_summary"] = (
                    f"{len(passing)} passing artifact(s) ready for delivery"
                )
                run.agents["A6"]["output_summary"] = "Waiting for human approval gate"
                self._log(
                    run,
                    "warn",
                    "A6",
                    f"Human approval required to deliver {len(passing)} validated artifact(s)",
                )
                self._broadcast_snapshot(run)

        except InjectionDetected as e:
            run.status = "failed"
            run.error = f"Guardrail blocked document: {e}"
            run.finished_at = time.time()
            run.agents["A1"]["status"] = "failed"
            run.agents["A1"]["output_summary"] = f"Blocked by input guardrail: {e}"
            run.agents["A1"]["details"] = {"guardrail": f"BLOCKED: {e}"}
            self._log(run, "error", "A1", f"Input guardrail blocked BRD: {e}")
            self._broadcast_snapshot(run)
        except Exception as e:
            run.status = "failed"
            run.error = str(e)
            run.finished_at = time.time()
            if run.current_agent and run.current_agent in run.agents:
                run.agents[run.current_agent]["status"] = "failed"
                run.agents[run.current_agent]["output_summary"] = f"Error: {e}"
            self._log(run, "error", run.current_agent or "SYSTEM", f"Pipeline failed: {e}")
            self._broadcast_snapshot(run)

    def _run_requirements_loop(
        self,
        run: RunRecord,
        requirements: List[Any],
        app: Any,
        brd_hash: str,
        callbacks: List[Any],
    ) -> None:
        passing_artifacts = []
        req_summary = []

        for idx, req in enumerate(requirements):
            run.current_req_index = idx + 1
            if idx > 0:
                self._reset_agents_for_cycle(run, req.id)
                self._broadcast_snapshot(run)

            req_rec = run.requirements[idx]
            req_rec["status"] = "running"

            # Mark A2 active while waiting for first stream event
            run.current_agent = "A2"
            run.agents["A2"]["status"] = "running"
            run.agents["A2"]["input_summary"] = f"{req.id}: {req.title}"
            self._log(run, "info", "A2", f"[{req.id}] Classifying requirement: {req.title}")
            self._broadcast_snapshot(run)

            thread_id = f"{brd_hash}:{req.id}"
            config = {
                "callbacks": callbacks,
                "configurable": {"thread_id": thread_id},
            }

            final_req = req
            final_artifact = None
            final_verdict = None
            total_attempts = 0
            node_t = time.time()

            for event in app.stream({"requirement": req, "attempts": 0}, config=config, stream_mode="updates"):
                elapsed = int((time.time() - node_t) * 1000)
                node_t = time.time()

                if "classify" in event:
                    c_req = event["classify"]["requirement"]
                    final_req = c_req
                    escalated = (
                        c_req.confidence is not None
                        and c_req.confidence < 0.6
                        and c_req.layer == "shared"
                    )
                    req_rec["classification"] = {
                        "layer": c_req.layer,
                        "confidence": c_req.confidence,
                        "escalated": escalated,
                    }
                    run.agents["A2"]["status"] = "passed"
                    run.agents["A2"]["duration_ms"] += elapsed
                    run.agents["A2"]["output_summary"] = (
                        f"{c_req.id} → {c_req.layer} ({(c_req.confidence or 0)*100:.0f}% confidence)"
                    )
                    run.agents["A2"]["details"] = {
                        "items": [
                            {
                                "id": r["id"],
                                "title": r["title"],
                                **(r["classification"] or {}),
                            }
                            for r in run.requirements
                            if r.get("classification")
                        ]
                    }
                    self._log(
                        run,
                        "info",
                        "A2",
                        f"[{c_req.id}] Routed to {c_req.layer} (confidence={(c_req.confidence or 0):.2f})"
                        + (" [escalated to shared]" if escalated else ""),
                    )
                    run.current_agent = "A3"
                    run.agents["A3"]["status"] = "running"
                    run.agents["A3"]["input_summary"] = f"{c_req.id} [{c_req.layer}]"
                    self._broadcast_snapshot(run)

                if "retrieve" in event:
                    snippets = event["retrieve"].get("retrieved", [])
                    enriched = []
                    for s in snippets:
                        d = s.model_dump()
                        d["source_code"] = _safe_read_text(Path(s.path), limit=6000)
                        enriched.append(d)
                    req_rec["retrieved"] = enriched
                    run.agents["A3"]["status"] = "passed"
                    run.agents["A3"]["duration_ms"] += elapsed
                    run.agents["A3"]["output_summary"] = (
                        f"Retrieved {len(enriched)} cited KB function(s) for {final_req.id}"
                    )
                    run.agents["A3"]["details"] = {
                        "by_requirement": [
                            {
                                "id": r["id"],
                                "title": r["title"],
                                "layer": (r.get("classification") or {}).get("layer"),
                                "snippets": r["retrieved"],
                            }
                            for r in run.requirements
                            if r["retrieved"]
                        ]
                    }
                    names = ", ".join(s["name"] for s in enriched[:3]) or "none"
                    self._log(
                        run,
                        "info",
                        "A3",
                        f"[{final_req.id}] Hybrid search retrieved {len(enriched)} function(s): {names}",
                    )
                    run.current_agent = "A4"
                    run.agents["A4"]["status"] = "running"
                    run.agents["A4"]["input_summary"] = (
                        f"{final_req.id} + {len(enriched)} snippet(s) (budget {SNIPPET_BUDGET_TOKENS} tok)"
                    )
                    self._broadcast_snapshot(run)

                if "generate" in event:
                    g_out = event["generate"]
                    artifact = g_out["artifact"]
                    attempt_no = g_out["attempts"]
                    total_attempts = attempt_no
                    final_artifact = artifact
                    art_dict = artifact.model_dump()
                    art_dict["token_count"] = count_tokens(artifact.body)
                    art_dict["line_count"] = len(artifact.body.splitlines())
                    req_rec["final_artifact"] = art_dict
                    req_rec["attempts"].append({
                        "attempt": attempt_no,
                        "artifact": art_dict,
                        "verdict": None,
                        "duration_ms": elapsed,
                        "ts": _now_iso(),
                    })
                    run.agents["A4"]["status"] = "passed"
                    run.agents["A4"]["duration_ms"] += elapsed
                    run.agents["A4"]["output_summary"] = (
                        f"Generated {artifact.filename} ({art_dict['line_count']} lines, attempt {attempt_no})"
                    )
                    run.agents["A4"]["details"] = {
                        "token_budget": SNIPPET_BUDGET_TOKENS,
                        "artifacts": [
                            r["final_artifact"]
                            for r in run.requirements
                            if r.get("final_artifact")
                        ],
                    }
                    self._log(
                        run,
                        "info",
                        "A4",
                        f"[{final_req.id}] Attempt {attempt_no}: generated {artifact.filename} "
                        f"({artifact.language}, {art_dict['line_count']} lines)",
                    )
                    run.current_agent = "A5"
                    run.agents["A5"]["status"] = "running"
                    run.agents["A5"]["input_summary"] = f"{artifact.filename} (attempt {attempt_no})"
                    self._broadcast_snapshot(run)

                if "judge" in event:
                    j_out = event["judge"]
                    verdict = j_out["verdict"]
                    final_verdict = verdict
                    if "artifact" in j_out and j_out["artifact"] is not None:
                        final_artifact = j_out["artifact"]
                        art_dict = final_artifact.model_dump()
                        art_dict["token_count"] = count_tokens(final_artifact.body)
                        art_dict["line_count"] = len(final_artifact.body.splitlines())
                        req_rec["final_artifact"] = art_dict
                        if req_rec["attempts"]:
                            req_rec["attempts"][-1]["artifact"] = art_dict

                    v_dict = verdict.model_dump()
                    req_rec["final_verdict"] = v_dict
                    if req_rec["attempts"]:
                        req_rec["attempts"][-1]["verdict"] = v_dict
                        req_rec["attempts"][-1]["judge_ms"] = elapsed

                    run.agents["A5"]["status"] = "passed" if verdict.passed else "warning"
                    run.agents["A5"]["duration_ms"] += elapsed
                    run.agents["A5"]["output_summary"] = (
                        f"{final_req.id} {'PASSED' if verdict.passed else 'FAILED'}: {verdict.feedback[:90]}"
                    )
                    run.agents["A5"]["details"] = {
                        "max_retries": settings().max_retries,
                        "reviews": [
                            {
                                "id": r["id"],
                                "title": r["title"],
                                "attempts": r["attempts"],
                                "final_verdict": r["final_verdict"],
                            }
                            for r in run.requirements
                            if r["attempts"]
                        ],
                    }
                    if verdict.passed:
                        self._log(run, "success", "A5", f"[{final_req.id}] Judge PASSED (attempt {total_attempts})")
                    else:
                        will_retry = total_attempts < settings().max_retries
                        self._log(
                            run,
                            "warn",
                            "A5",
                            f"[{final_req.id}] Judge FAILED (attempt {total_attempts}): {verdict.feedback}"
                            + (" — retrying A4" if will_retry else " — retry cap reached"),
                        )
                        if will_retry:
                            run.current_agent = "A4"
                            run.agents["A4"]["status"] = "running"
                            run.agents["A5"]["status"] = "pending"
                    self._broadcast_snapshot(run)

            passed = bool(final_verdict and final_verdict.passed)
            req_rec["status"] = "passed" if passed else "failed"
            art_for_delivery = final_artifact if passed else None
            req_summary.append({
                "id": final_req.id,
                "title": final_req.title,
                "layer": final_req.layer,
                "attempts": total_attempts,
                "status": "pass" if passed else "fail",
                "file": art_for_delivery.filename if art_for_delivery else "",
            })
            if art_for_delivery is not None:
                passing_artifacts.append(art_for_delivery)
            self._broadcast_snapshot(run)

        if requirements:
            run.agents["A1"]["status"] = "passed"
        run.passing_artifacts_raw = passing_artifacts
        run.req_summary_raw = req_summary

    @staticmethod
    def _reset_agents_for_cycle(run: RunRecord, req_id: str) -> None:
        """Keep A1 passed and reset A2–A6 to pending when a new requirement cycle begins."""
        for agent_id, agent in run.agents.items():
            if agent_id == "A1":
                continue
            agent["status"] = "pending"
            if agent_id in {"A2", "A3", "A4", "A5"}:
                agent["input_summary"] = f"Pending for {req_id}"
                agent["output_summary"] = f"Waiting in {req_id} cycle"
            elif agent_id == "A6":
                agent["input_summary"] = "Waiting for all requirement cycles to finish"
                agent["output_summary"] = "Pending delivery"

    def approve_delivery(self, run_id: str) -> Optional[RunRecord]:
        run = self.get_run(run_id)
        if not run or run.status != "awaiting_approval":
            return run
        self._finalize_delivery(run)
        return run

    def reject_delivery(self, run_id: str) -> Optional[RunRecord]:
        run = self.get_run(run_id)
        if not run or run.status != "awaiting_approval":
            return run
        run.status = "cancelled"
        run.finished_at = time.time()
        run.agents["A6"]["status"] = "cancelled"
        run.agents["A6"]["output_summary"] = "Delivery cancelled at human approval gate"
        self._log(run, "warn", "A6", "Delivery cancelled by user at approval gate")
        self._broadcast_snapshot(run)
        return run

    def _send_completion_notification(self, run: RunRecord) -> None:
        """Send/record completion message to the registered email after all requirements complete."""
        recipient = (run.recipient_email or "").strip()
        if not recipient:
            return

        rows = run.req_summary_raw or []
        passed_rows = [r for r in rows if r.get("status") == "pass"]
        subject = (
            f"Code Factory — Code generation complete for {run.brd_name} "
            f"({len(passed_rows)}/{len(rows)} passed)"
        )
        lines = [
            f"Hello,",
            "",
            f"Code Factory has finished generating code for all {len(rows)} requirement(s) in {run.brd_name} (Run #{run.run_id}).",
            f"Passed Judge checks: {len(passed_rows)} of {len(rows)}.",
            "",
            "Requirement Summary:",
        ]
        for r in rows:
            fname = r.get("file") or "not delivered (Judge failed)"
            lines.append(
                f"- {r.get('id')}: {r.get('title')} [{r.get('layer')}] -> {r.get('status')} (attempts={r.get('attempts')}, file={fname})"
            )
        lines += [
            "",
            "Open the Code Factory dashboard to inspect generated code and download artifacts.",
        ]
        message_body = "\n".join(lines)

        smtp_res = a6_delivery.deliver_email(
            message_body,
            subject=subject,
            to_addr=recipient,
        )
        if smtp_res.written:
            status = "sent_smtp"
        elif smtp_res.errors:
            status = "recorded_outbox_smtp_error"
        else:
            status = "recorded_outbox"

        outbox_dir = Path(os.getenv("AUTH_DIR", ".auth")) / "outbox"
        outbox_file = outbox_dir / f"{run.run_id}.json"
        record = {
            "run_id": run.run_id,
            "to": recipient,
            "subject": subject,
            "body": message_body,
            "status": status,
            "smtp_result": smtp_res.model_dump(),
            "ts": _now_iso(),
            "outbox_file": outbox_file.as_posix(),
        }
        try:
            outbox_dir.mkdir(parents=True, exist_ok=True)
            outbox_file.write_text(json.dumps(record, indent=2), encoding="utf-8")
        except OSError:
            pass

        run.email_notification = record
        if status == "sent_smtp":
            self._log(run, "success", "A6", f"Completion email sent to registered address: {recipient}")
        elif status == "recorded_outbox_smtp_error":
            self._log(
                run,
                "warn",
                "A6",
                f"SMTP failed ({'; '.join(smtp_res.errors)}); message saved to local outbox for {recipient}",
            )
        else:
            self._log(
                run,
                "success",
                "A6",
                f"Completion message dispatched to local outbox for registered email: {recipient}",
            )
        self._broadcast_snapshot(run)

    def _finalize_delivery(self, run: RunRecord) -> None:
        run.current_agent = "A6"
        run.agents["A6"]["status"] = "running"
        artifacts = run.passing_artifacts_raw
        req_summary = run.req_summary_raw
        self._log(run, "info", "A6", f"Delivering {len(artifacts)} approved artifact(s)")
        t0 = time.time()

        memory = MemoryStore()
        for artifact in artifacts:
            req = next((r for r in run.raw_requirements_obj if r.id == artifact.requirement_id), None)
            attempts = next(
                (row["attempts"] for row in req_summary if row["id"] == artifact.requirement_id),
                1,
            )
            if req is not None:
                memory.add(
                    run.brd_name,
                    f"{req.id} delivered {artifact.filename}",
                    {"req_id": req.id, "layer": req.layer, "attempts": attempts},
                )

        summary = {
            "brd": run.brd_name,
            "requirements": req_summary,
            "delivered": len(artifacts),
        }
        delivery = a6_delivery.run(
            artifacts,
            summary,
            recipient_email=None if run.email_notification else run.recipient_email,
        )
        if run.email_notification:
            delivery["email_notification"] = run.email_notification
            if delivery.get("email", {}).get("skipped") == ["not configured"]:
                delivery["email"] = run.email_notification["smtp_result"]
        a6_ms = int((time.time() - t0) * 1000)

        run.delivery = delivery
        run.memory_recall = memory.recall(run.brd_name)
        d = delivery["directory"]
        run.agents["A6"]["status"] = "passed"
        run.agents["A6"]["duration_ms"] = a6_ms
        run.agents["A6"]["input_summary"] = f"{len(artifacts)} approved artifact(s)"
        run.agents["A6"]["output_summary"] = (
            f"Written {len(d['written'])}, skipped {len(d['skipped'])} (identical), errors {len(d['errors'])}"
        )
        run.agents["A6"]["details"] = {
            **delivery,
            "memory_records": run.memory_recall,
            "out_dir": settings().output_dir,
        }
        run.status = "completed"
        run.finished_at = time.time()
        self._log(
            run,
            "success",
            "A6",
            f"Delivery complete — written {len(d['written'])}, skipped {len(d['skipped'])}, errors {len(d['errors'])}",
        )
        self._broadcast_snapshot(run)
