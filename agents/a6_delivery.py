"""A6 · Delivery
IN : approved artifacts + a run summary
OUT: files organised by layer under the output dir, a markdown report, and
     (optionally) an email — all behind one clean `run()` interface.

Behaviours:
- two delivery channels: local directory (default) and email (opt-in via
  SMTP_* env vars). Both are plain functions returning the same
  DeliveryResult shape, so another channel is a drop-in.
- idempotent: every file's sha256 is recorded in out/manifest.json; a re-run
  with identical content is a no-op — identical output is never rewritten or
  resent.
- fail safely: per-file and per-channel errors are collected and surfaced in
  the report. A broken SMTP server never crashes the pipeline, and a partial
  delivery is visible, not silent.
- memory: prior deliveries are remembered per-BRD via agents/memory.py.
"""
import hashlib
import json
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from config import settings
from schemas import CodeArtifact


class DeliveryResult(BaseModel):
    """Uniform outcome for one delivery channel."""
    channel: str
    written: List[str] = Field(default_factory=list)
    skipped: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _layer_folder(language: str) -> str:
    """frontend ↔ react, backend/shared ↔ python."""
    return "frontend" if language == "react" else "backend"


def deliver_directory(artifacts: List[CodeArtifact],
                      out_dir: Optional[str] = None) -> DeliveryResult:
    """Write artifacts into layer folders, skipping files whose content hash
    already matches the manifest (idempotency). Errors are collected, never
    raised — a failed write is reported, not silent."""
    out = Path(out_dir) if out_dir else Path(settings().output_dir)
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.json"
    manifest: Dict[str, str] = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = {}      # corrupt manifest → rewrite everything

    result = DeliveryResult(channel="directory")
    for a in artifacts:
        rel = f"{_layer_folder(a.language)}/{a.filename}"
        content_hash = _sha256(a.body)
        if manifest.get(rel) == content_hash:
            result.skipped.append(rel)          # identical → no-op
            continue
        target = out / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(a.body, encoding="utf-8")
            manifest[rel] = content_hash
            result.written.append(rel)
        except OSError as e:
            result.errors.append(f"{rel}: {e}")

    if not result.errors:
        try:
            manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True),
                                     encoding="utf-8")
        except OSError as e:
            result.errors.append(f"manifest: {e}")
    return result


def render_report(artifacts: List[CodeArtifact], summary: dict,
                  results: List[DeliveryResult]) -> str:
    """Deterministic human-readable markdown report (no timestamps, so the
    report itself is idempotent)."""
    reqs = summary.get("requirements", [])
    lines = [
        "# Code Factory run report",
        "",
        f"BRD: {summary.get('brd', 'unknown')}",
        f"Delivered {len(artifacts)} of {len(reqs)} requirements.",
        "",
        "| Req | Layer | Attempts | Status | File |",
        "|---|---|---|---|---|",
    ]
    for r in reqs:
        lines.append(
            f"| {r.get('id', '?')} | {r.get('layer', '?')} | "
            f"{r.get('attempts', 0)} | {r.get('status', '?')} | "
            f"{r.get('file', '—')} |")
    lines += ["", "## Delivery", ""]
    for res in results:
        lines.append(f"### {res.channel}")
        if res.written:
            lines.append("written: " + ", ".join(f"`{w}`" for w in res.written))
        if res.skipped:
            lines.append("skipped (identical): " + ", ".join(f"`{s}`" for s in res.skipped))
        if res.errors:
            lines.append("ERRORS: " + "; ".join(res.errors))
        if not (res.written or res.skipped or res.errors):
            lines.append("(nothing to deliver)")
        lines.append("")
    return "\n".join(lines)


def deliver_email(report: str, subject: str,
                  to_addr: Optional[str] = None) -> DeliveryResult:
    """Email channel — opt-in. Unconfigured → clean skip; connection or SMTP
    failure → collected error, never raised."""
    s = settings()
    target_to = (to_addr or s.smtp_to or "").strip()
    if not (s.smtp_host and target_to):
        return DeliveryResult(channel="email", skipped=["not configured"])
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = s.smtp_user or "code-factory@localhost"
        msg["To"] = target_to
        msg.set_content(report)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as server:
            try:
                server.starttls()
            except smtplib.SMTPException:
                pass                      # server may not support STARTTLS
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_pass)
            server.send_message(msg)
        return DeliveryResult(channel="email",
                              written=[f"sent to {target_to}"])
    except (OSError, smtplib.SMTPException) as e:
        return DeliveryResult(channel="email", errors=[str(e)])


def run(artifacts: List[CodeArtifact], summary: dict,
        recipient_email: Optional[str] = None) -> dict:
    """Deliver via every configured channel + render the report. Fails safe:
    returns a dict of results; only a total directory-write failure raises."""
    dir_result = deliver_directory(artifacts)
    report = render_report(artifacts, summary, [dir_result])
    email_result = deliver_email(
        report,
        subject=f"Code Factory — {summary.get('brd', 'run')}",
        to_addr=recipient_email,
    )

    out = Path(settings().output_dir)
    report_path = out / "report.md"
    existing = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    if existing != report:                    # idempotent report writes too
        report_path.write_text(report, encoding="utf-8")

    return {
        "report": report,
        "directory": dir_result.model_dump(),
        "email": email_result.model_dump(),
    }
