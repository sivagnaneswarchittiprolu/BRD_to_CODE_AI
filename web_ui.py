"""Web UI server for the Multi-Agent Code Factory (A1-A6).

Run locally:
    python web_ui.py
    python web_ui.py --host 127.0.0.1 --port 8080
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from aiohttp import web

from auth import AuthError, UserStore
from config import settings
from ui_runner import (
    PipelineManager,
    build_artifacts_zip,
    get_workspace_artifacts,
    list_kb_functions,
    list_sample_brds,
)

WEB_DIR = Path(__file__).resolve().parent / "web"
UPLOAD_DIR = Path(".ui_uploads")
ALLOWED_BRD_EXTS = {".md", ".txt", ".pdf", ".docx"}
MANAGER_KEY = web.AppKey("manager", PipelineManager)
AUTH_KEY = web.AppKey("auth", UserStore)


def _extract_bearer_token(request: web.Request) -> Optional[str]:
    auth_hdr = (request.headers.get("Authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return None


def _is_safe_child(root: Path, candidate: Path) -> bool:
    try:
        resolved_root = root.resolve()
        resolved_cand = candidate.resolve()
        return resolved_cand.is_file() and resolved_root in resolved_cand.parents
    except OSError:
        return False


def create_app(
    manager: Optional[PipelineManager] = None,
    user_store: Optional[UserStore] = None,
) -> web.Application:
    mgr = manager or PipelineManager()
    auth = user_store or UserStore()
    app = web.Application(client_max_size=15 * 1024 * 1024)
    app[MANAGER_KEY] = mgr
    app[AUTH_KEY] = auth

    async def index(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(WEB_DIR / "index.html")

    async def api_auth_signup(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        try:
            res = auth.signup(str(body.get("email") or ""), str(body.get("password") or ""))
            return web.json_response(res, status=201)
        except AuthError as exc:
            return web.json_response({"error": exc.message}, status=exc.status)

    async def api_auth_login(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        try:
            res = auth.login(str(body.get("email") or ""), str(body.get("password") or ""))
            return web.json_response(res, status=200)
        except AuthError as exc:
            return web.json_response({"error": exc.message}, status=exc.status)

    async def api_auth_me(request: web.Request) -> web.Response:
        token = _extract_bearer_token(request)
        if not token:
            return web.json_response({"error": "Missing bearer token"}, status=401)
        try:
            user = auth.verify_user_token(token)
            return web.json_response({"user": {"email": user["email"], "created_at": user["created_at"]}})
        except AuthError as exc:
            return web.json_response({"error": exc.message}, status=exc.status)

    async def api_status(_request: web.Request) -> web.Response:
        s = settings()
        kb_funcs = list_kb_functions(s.kb_dir)
        return web.json_response({
            "provider": s.llm_provider,
            "model": s.llm_model,
            "base_url": s.llm_base_url or "",
            "key_configured": bool(s.llm_api_key or s.llm_provider == "ollama"),
            "auth_backend": auth.backend_name,
            "langfuse_active": bool(
                os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
            ),
            "max_retries": s.max_retries,
            "kb_count": len(kb_funcs),
            "kb_functions": kb_funcs,
            "sample_brds": list_sample_brds(),
            "artifacts": get_workspace_artifacts(s.output_dir),
            "recent_runs": mgr.list_runs(),
        })

    async def api_list_runs(_request: web.Request) -> web.Response:
        return web.json_response({"runs": mgr.list_runs()})

    async def api_get_run(request: web.Request) -> web.Response:
        run_id = request.match_info["run_id"]
        run = mgr.get_run(run_id)
        if not run:
            return web.json_response({"error": "Run not found"}, status=404)
        return web.json_response(run.to_dict())

    async def api_start_run(request: web.Request) -> web.Response:
        token = _extract_bearer_token(request)
        recipient_email: Optional[str] = None
        if token is not None:
            try:
                recipient_email = auth.verify_user_token(token)["email"]
            except AuthError as exc:
                return web.json_response({"error": exc.message}, status=exc.status)

        content_type = request.content_type or ""
        auto_approve = False
        brd_path: Optional[Path] = None
        brd_name: Optional[str] = None

        if content_type.startswith("multipart/"):
            reader = await request.multipart()
            uploaded_bytes = b""
            uploaded_name = ""
            while True:
                part = await reader.next()
                if part is None:
                    break
                if part.name == "auto_approve":
                    val = (await part.text()).strip().lower()
                    auto_approve = val in {"1", "true", "yes", "on"}
                elif part.name == "notify_email" and not recipient_email:
                    recipient_email = (await part.text()).strip().lower() or None
                elif part.name == "file":
                    uploaded_name = Path(part.filename or "uploaded_brd.md").name
                    uploaded_bytes = await part.read()

            if not uploaded_name or not uploaded_bytes:
                return web.json_response({"error": "No BRD file uploaded"}, status=400)
            ext = Path(uploaded_name).suffix.lower()
            if ext not in ALLOWED_BRD_EXTS:
                return web.json_response(
                    {"error": f"Unsupported file type '{ext}'. Allowed: .md, .txt, .pdf, .docx"},
                    status=400,
                )
            dest_dir = UPLOAD_DIR / uuid.uuid4().hex[:8]
            dest_dir.mkdir(parents=True, exist_ok=True)
            brd_path = dest_dir / uploaded_name
            brd_path.write_bytes(uploaded_bytes)
            brd_name = uploaded_name
        else:
            try:
                body = await request.json()
            except json.JSONDecodeError:
                return web.json_response({"error": "Invalid JSON body"}, status=400)

            auto_approve = bool(body.get("auto_approve", False))
            if not recipient_email and body.get("notify_email"):
                recipient_email = str(body["notify_email"]).strip().lower() or None
            if body.get("sample_name"):
                sample_name = Path(str(body["sample_name"])).name
                cand = Path("data") / sample_name
                if not cand.is_file():
                    return web.json_response(
                        {"error": f"Sample BRD '{sample_name}' not found"},
                        status=404,
                    )
                brd_path = cand
                brd_name = sample_name
            elif body.get("brd_text"):
                raw_name = Path(str(body.get("filename") or "custom_brd.md")).name
                if Path(raw_name).suffix.lower() not in {".md", ".txt"}:
                    raw_name = f"{raw_name}.md"
                dest_dir = UPLOAD_DIR / uuid.uuid4().hex[:8]
                dest_dir.mkdir(parents=True, exist_ok=True)
                brd_path = dest_dir / raw_name
                brd_path.write_text(str(body["brd_text"]), encoding="utf-8")
                brd_name = raw_name
            else:
                return web.json_response(
                    {"error": "Provide 'sample_name', 'brd_text', or upload a file"},
                    status=400,
                )

        run = mgr.start_run(
            str(brd_path),
            brd_name=brd_name,
            auto_approve=auto_approve,
            recipient_email=recipient_email,
        )
        return web.json_response(run.to_dict(), status=202)

    async def api_approve_run(request: web.Request) -> web.Response:
        run_id = request.match_info["run_id"]
        run = mgr.get_run(run_id)
        if not run:
            return web.json_response({"error": "Run not found"}, status=404)
        await asyncio.to_thread(mgr.approve_delivery, run_id)
        return web.json_response(run.to_dict())

    async def api_reject_run(request: web.Request) -> web.Response:
        run_id = request.match_info["run_id"]
        run = mgr.get_run(run_id)
        if not run:
            return web.json_response({"error": "Run not found"}, status=404)
        mgr.reject_delivery(run_id)
        return web.json_response(run.to_dict())

    async def api_run_events(request: web.Request) -> web.StreamResponse:
        run_id = request.match_info["run_id"]
        run = mgr.get_run(run_id)
        if not run:
            return web.json_response({"error": "Run not found"}, status=404)

        resp = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )
        await resp.prepare(request)

        loop = asyncio.get_running_loop()
        q = mgr.subscribe(run_id, loop)
        try:
            init_payload = json.dumps(run.to_dict())
            await resp.write(f"event: state\ndata: {init_payload}\n\n".encode("utf-8"))
            if run.status in {"completed", "failed", "cancelled"}:
                return resp

            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15.0)
                    ev_type = msg["type"]
                    data = json.dumps(msg["payload"])
                    await resp.write(f"event: {ev_type}\ndata: {data}\n\n".encode("utf-8"))
                    if (
                        ev_type == "state"
                        and msg["payload"].get("status") in {"completed", "failed", "cancelled"}
                    ):
                        break
                except asyncio.TimeoutError:
                    await resp.write(b": heartbeat\n\n")
        except (asyncio.CancelledError, ConnectionResetError):
            pass
        finally:
            mgr.unsubscribe(run_id, q)
        return resp

    async def api_artifacts(_request: web.Request) -> web.Response:
        return web.json_response(get_workspace_artifacts(settings().output_dir))

    async def api_download_artifact(request: web.Request) -> web.StreamResponse:
        rel_path = request.query.get("path", "")
        if not rel_path:
            return web.json_response({"error": "Missing 'path' query parameter"}, status=400)
        out_root = Path(settings().output_dir)
        target = out_root / rel_path
        if not _is_safe_child(out_root, target):
            return web.json_response({"error": "Artifact not found"}, status=404)
        return web.FileResponse(
            target,
            headers={
                "Content-Disposition": f'attachment; filename="{target.name}"',
            },
        )

    async def api_download_bundle(request: web.Request) -> web.Response:
        files_param = request.query.get("files", "")
        rel_paths = [f.strip() for f in files_param.split(",") if f.strip()] or None
        raw_zip = build_artifacts_zip(settings().output_dir, rel_paths=rel_paths)
        return web.Response(
            body=raw_zip,
            headers={
                "Content-Type": "application/zip",
                "Content-Disposition": 'attachment; filename="code-factory-artifacts.zip"',
            },
        )

    app.router.add_get("/", index)
    app.router.add_static("/static", WEB_DIR)
    app.router.add_post("/api/auth/signup", api_auth_signup)
    app.router.add_post("/api/auth/login", api_auth_login)
    app.router.add_get("/api/auth/me", api_auth_me)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/runs", api_list_runs)
    app.router.add_post("/api/runs", api_start_run)
    app.router.add_get("/api/runs/{run_id}", api_get_run)
    app.router.add_get("/api/runs/{run_id}/events", api_run_events)
    app.router.add_post("/api/runs/{run_id}/approve", api_approve_run)
    app.router.add_post("/api/runs/{run_id}/reject", api_reject_run)
    app.router.add_get("/api/artifacts", api_artifacts)
    app.router.add_get("/api/artifacts/download", api_download_artifact)
    app.router.add_get("/api/artifacts/bundle.zip", api_download_bundle)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Code Factory Web UI server.")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind")
    parser.add_argument("--port", type=int, default=8080, help="HTTP port to bind")
    args = parser.parse_args()

    app = create_app()
    print(f"Code Factory Web UI running at http://{args.host}:{args.port}")
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
