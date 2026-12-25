"""
app.py — FastAPI backend server for ARIA (Offline AI Workspace).

Proxies native Ollama REST API endpoints at http://127.0.0.1:11434:
- POST /api/chat, GET /api/tags, GET /api/ps, POST /api/show,
  POST /api/pull, DELETE /api/delete, GET /api/version
Manages auto-saved chats, full backup/restore, portable settings profiles,
local document context (.txt/.md/.pdf), guardrails, and benchmarks.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field

import config
from benchmark import BenchmarkHarness, get_report_html_path, load_latest_report
from explainability import ExplainabilityEngine
from guardrails import check_query, get_refusal_message
from llm_engine import LLMEngine, ModelNotFoundError, OllamaNotRunningError
from memory import MemoryManager
from models import (
    BenchmarkReport,
    ChatPatchPayload,
    ChatRequest,
    ChatResponse,
    ChatSessionPayload,
    ExplainabilityTrace,
    OllamaModelRequest,
    OllamaUrlRequest,
    UserSettings,
)
from personalization import PersonalizationManager
from security import SESSION_COOKIE_NAME, SecurityManager
from utils import get_system_info

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("app")

app = FastAPI(
    title=config.APP_TITLE,
    description="100% offline AI workspace powered by native Ollama REST APIs",
    version=config.APP_VERSION,
)

# Strict local loopback CORS (no unsafe wildcard '*')
ALLOWED_ORIGINS = [
    f"http://127.0.0.1:{config.APP_PORT}",
    f"http://localhost:{config.APP_PORT}",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)

TEMPLATES_DIR = config.BASE_DIR / "templates"
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

config.STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")

_store_lock = Lock()
_files_lock = Lock()
_session_files: dict[str, dict[str, Any]] = {}
_volatile_chats: dict[str, dict[str, Any]] = {}

security_mgr = SecurityManager()
personalization_mgr = PersonalizationManager(security_mgr)


@app.middleware("http")
async def app_lock_guard(request: Request, call_next):
    path = request.url.path
    public_paths = {"/", "/health", "/security/status", "/security/unlock"}
    if path in public_paths or path.startswith("/static/"):
        return await call_next(request)
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not security_mgr.is_request_authorized(token):
        return JSONResponse(status_code=401, content={"detail": "Workspace locked. Unlock to continue."})
    return await call_next(request)


def _load_settings() -> UserSettings:
    with _store_lock:
        if config.SETTINGS_FILE.exists():
            try:
                data = json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
                return UserSettings(**data)
            except Exception as exc:
                logger.warning("Failed parsing settings.json: %s", exc)
    return UserSettings(ollama_url=config.OLLAMA_BASE_URL)


def _save_settings(settings: UserSettings) -> UserSettings:
    prev = _load_settings()
    with _store_lock:
        config.SETTINGS_FILE.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
    llm_engine.set_base_url(settings.ollama_url)
    memory_mgr.set_window_size(settings.max_turns)

    # Handle persistence toggle transitions cleanly
    if prev.persist_chats and not settings.persist_chats:
        with _store_lock:
            _volatile_chats.clear()
            for item in []:
                pass
            config.CHATS_FILE.unlink(missing_ok=True)
            config.CHATS_ENC_FILE.unlink(missing_ok=True)
    elif not prev.persist_chats and settings.persist_chats:
        with _store_lock:
            current = list(_volatile_chats.values())
        if current:
            _write_persisted_chats(current)
    return settings


def _read_persisted_chats() -> list[dict[str, Any]]:
    with _store_lock:
        data = security_mgr.read_protected_json(config.CHATS_FILE, config.CHATS_ENC_FILE, [])
        return data if isinstance(data, list) else []


def _write_persisted_chats(chats: list[dict[str, Any]]) -> None:
    with _store_lock:
        security_mgr.write_protected_json(config.CHATS_FILE, config.CHATS_ENC_FILE, chats)


def _read_chats(settings: UserSettings | None = None) -> list[dict[str, Any]]:
    s = settings or _load_settings()
    if not s.persist_chats:
        with _store_lock:
            return [dict(c) for c in _volatile_chats.values()]
    return _read_persisted_chats()


def _write_chats(chats: list[dict[str, Any]], settings: UserSettings | None = None) -> None:
    s = settings or _load_settings()
    if not s.persist_chats:
        with _store_lock:
            _volatile_chats.clear()
            for ch in chats:
                if ch.get("id"):
                    _volatile_chats[ch["id"]] = ch
        return
    _write_persisted_chats(chats)


_initial_settings = _load_settings()
llm_engine = LLMEngine(base_url=_initial_settings.ollama_url)
memory_mgr = MemoryManager(window_size=_initial_settings.max_turns)
benchmark_harness = BenchmarkHarness(engine=llm_engine)
explainability_engine = ExplainabilityEngine(engine=llm_engine, memory_mgr=memory_mgr)


# ──────────────────────────────────────────────
# Extra Pydantic payloads
# ──────────────────────────────────────────────

class BenchmarkRunRequest(BaseModel):
    models: list[str] | None = Field(default=None)
    question_limit: int | None = Field(default=None)


class ExplainRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    query: str
    session_id: str = "default"
    model_name: str | None = None


class UnloadRequest(BaseModel):
    name: str | None = None


class SecuritySetupPayload(BaseModel):
    password: str | None = None
    pin: str | None = None
    auto_lock_minutes: int | None = None
    totp_required: bool | None = None


class SecurityUnlockPayload(BaseModel):
    credential: str = ""
    totp_code: str = ""
    recovery_code: str = ""


class TotpVerifyPayload(BaseModel):
    code: str
    required: bool = True


class PersonalizationItemPayload(BaseModel):
    content: str
    category: str = "preference"


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _extract_document_text(filename: str, raw_bytes: bytes) -> tuple[str, int | None]:
    ext = Path(filename).suffix.lower()
    if ext in {".txt", ".md"}:
        for enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                return raw_bytes.decode(enc), None
            except UnicodeDecodeError:
                continue
        return raw_bytes.decode("utf-8", errors="replace"), None

    if ext == ".pdf":
        from PyPDF2 import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        pages_text: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                pages_text.append(f"[Page {idx}]\n{text}")
        return "\n\n".join(pages_text), len(reader.pages)

    raise ValueError("Unsupported file type. Allowed: .txt, .md, .pdf")


def _get_session_file_context(session_id: str, settings: UserSettings) -> str | None:
    with _files_lock:
        info = _session_files.get(session_id)
        if not info:
            return None
        text = info["text"][: settings.max_file_chars]
        ctx = f"Filename: {info['filename']}\n\n{text}"
        if not settings.pin_attached_file:
            _session_files.pop(session_id, None)
        return ctx


def _match_installed(preset_id: str, installed_names: list[str]) -> str | None:
    for avail in installed_names:
        if avail == preset_id or avail.split(":")[0] == preset_id.split(":")[0]:
            if ":" in preset_id and ":" in avail and avail != preset_id:
                continue
            return avail
    return None


def _hydrate_memory_from_disk(session_id: str) -> None:
    if memory_mgr.get_history(session_id):
        return
    for chat in _read_chats():
        if chat.get("id") == session_id and chat.get("messages"):
            memory_mgr.hydrate_session(session_id, chat["messages"])
            break


def _chat_to_markdown(chat: dict[str, Any]) -> str:
    lines = [
        f"# {chat.get('title', 'ARIA Chat')}",
        "",
        f"- **Model:** {chat.get('model') or 'local'}",
        f"- **Explain Mode:** {chat.get('explain_mode') or 'normal'}",
        f"- **Exported:** {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC",
        "",
        "---",
        "",
    ]
    for msg in chat.get("messages", []):
        role = "User" if msg.get("role") == "user" else "ARIA"
        lines.append(f"## {role}\n")
        if msg.get("thinking"):
            lines.append(f"<details>\n<summary>Thought process</summary>\n\n{msg['thinking']}\n\n</details>\n")
        lines.append(str(msg.get("content", "")))
        meta = msg.get("meta")
        if isinstance(meta, dict) and meta.get("model"):
            sec = f"{meta.get('elapsed_ms', 0) / 1000:.2f}s" if meta.get("elapsed_ms") else ""
            tps = f"{meta.get('tokens_per_sec')} tok/s" if meta.get("tokens_per_sec") else ""
            lines.append("\n*" + " · ".join(p for p in [meta.get("model"), tps, sec] if p) + "*")
        lines.append("\n---\n")
    return "\n".join(lines)


def _validate_loopback_url(url: str) -> str:
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned.startswith(("http://127.0.0.1", "http://localhost")):
        raise HTTPException(
            status_code=400,
            detail="Offline-only mode: endpoint must use local loopback (127.0.0.1 or localhost).",
        )
    return cleaned


# ──────────────────────────────────────────────
# Web UI Route
# ──────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def serve_index(request: Request):
    # Enforce lock on every fresh page load / browser refresh when App Lock is enabled
    if security_mgr.is_enabled:
        security_mgr.lock_now()
    resp = templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "default_model": config.DEFAULT_CHAT_MODEL,
            "app_version": config.APP_VERSION,
        },
    )
    if security_mgr.is_enabled:
        resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


# ──────────────────────────────────────────────
# Settings & Portable Profiles
# ──────────────────────────────────────────────

@app.get("/settings")
async def get_settings():
    return _load_settings().model_dump()


@app.post("/settings")
async def update_settings(payload: UserSettings):
    _validate_loopback_url(payload.ollama_url)
    saved = _save_settings(payload)
    return {"status": "saved", "settings": saved.model_dump()}


@app.post("/settings/reset")
async def reset_settings():
    defaults = _save_settings(UserSettings(ollama_url=config.OLLAMA_BASE_URL))
    return {"status": "reset", "settings": defaults.model_dump()}


@app.get("/settings/export")
async def export_settings_profile():
    settings = _load_settings().model_dump()
    return JSONResponse(
        content=settings,
        headers={"Content-Disposition": 'attachment; filename="aria_settings_profile.json"'},
    )


@app.post("/settings/import")
async def import_settings_profile(payload: dict[str, Any] = Body(...)):
    try:
        parsed = UserSettings(**payload)
        _validate_loopback_url(parsed.ollama_url)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid settings JSON: {exc}")
    saved = _save_settings(parsed)
    return {"status": "imported", "settings": saved.model_dump()}


# ──────────────────────────────────────────────
# Offline Security, App Lock & TOTP MFA
# ──────────────────────────────────────────────

@app.get("/security/status")
async def security_status(request: Request):
    token = request.cookies.get(SESSION_COOKIE_NAME)
    return security_mgr.get_public_status(token)


@app.post("/security/setup")
async def security_setup(payload: SecuritySetupPayload):
    try:
        res = security_mgr.setup_credentials(
            password=payload.password,
            pin=payload.pin,
            auto_lock_minutes=payload.auto_lock_minutes,
            totp_required=payload.totp_required,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    security_mgr.migrate_files_to_encrypted([
        (config.CHATS_FILE, config.CHATS_ENC_FILE),
        (config.PERSONALIZATION_FILE, config.PERSONALIZATION_ENC_FILE),
    ])

    resp = JSONResponse(
        content={
            "status": "configured",
            "recovery_codes": res["recovery_codes"],
            "security": security_mgr.get_public_status(res["session_token"]),
        }
    )
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=res["session_token"],
        httponly=True,
        samesite="strict",
        path="/",
    )
    return resp


@app.post("/security/unlock")
async def security_unlock(payload: SecurityUnlockPayload):
    ok, token, retry_after, err = security_mgr.unlock(
        credential=payload.credential,
        totp_code=payload.totp_code,
        recovery_code=payload.recovery_code,
    )
    if not ok:
        status_code = 429 if retry_after > 0 else 401
        raise HTTPException(status_code=status_code, detail=err, headers={"Retry-After": str(retry_after)} if retry_after else None)

    resp = JSONResponse(content={"status": "unlocked", "security": security_mgr.get_public_status(token)})
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token or "",
        httponly=True,
        samesite="strict",
        path="/",
    )
    return resp


@app.post("/security/lock")
async def security_lock():
    security_mgr.lock_now()
    s = _load_settings()
    if not s.persist_chats:
        with _store_lock:
            _volatile_chats.clear()
        for sess in memory_mgr.get_all_sessions():
            memory_mgr.clear_session(sess["session_id"])
    resp = JSONResponse(content={"status": "locked", "security": security_mgr.get_public_status(None)})
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


@app.post("/security/totp/begin")
async def security_totp_begin():
    if not security_mgr.is_enabled:
        raise HTTPException(status_code=400, detail="Set a Master Password or PIN before enabling TOTP MFA.")
    return security_mgr.begin_totp_setup()


@app.post("/security/totp/verify")
async def security_totp_verify(payload: TotpVerifyPayload):
    try:
        ok = security_mgr.verify_and_enable_totp(payload.code, required=payload.required)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not ok:
        raise HTTPException(status_code=400, detail="Invalid 6-digit authenticator code.")
    return {"status": "totp_enabled"}


@app.post("/security/totp/disable")
async def security_totp_disable():
    security_mgr.disable_totp()
    return {"status": "totp_disabled"}


@app.post("/security/recovery/regenerate")
async def security_recovery_regenerate():
    if not security_mgr.is_enabled:
        raise HTTPException(status_code=400, detail="App Lock is not enabled.")
    codes = security_mgr.regenerate_recovery_codes()
    return {"recovery_codes": codes}


@app.post("/security/disable")
async def security_disable():
    security_mgr.migrate_files_to_plaintext([
        (config.CHATS_FILE, config.CHATS_ENC_FILE),
        (config.PERSONALIZATION_FILE, config.PERSONALIZATION_ENC_FILE),
    ])
    security_mgr.disable_security()
    resp = JSONResponse(content={"status": "disabled", "security": security_mgr.get_public_status(None)})
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


@app.post("/security/wipe-all")
async def security_wipe_all():
    with _store_lock:
        _volatile_chats.clear()
        for f in (
            config.CHATS_FILE,
            config.CHATS_ENC_FILE,
            config.PERSONALIZATION_FILE,
            config.PERSONALIZATION_ENC_FILE,
            config.SETTINGS_FILE,
            config.SECURITY_FILE,
        ):
            f.unlink(missing_ok=True)
    for sess in memory_mgr.get_all_sessions():
        memory_mgr.clear_session(sess["session_id"])
    with _files_lock:
        _session_files.clear()
    security_mgr.disable_security()
    resp = JSONResponse(content={"status": "wiped"})
    resp.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


# ──────────────────────────────────────────────
# Opt-In Local Personalization Routes
# ──────────────────────────────────────────────

@app.get("/personalization")
async def get_personalization():
    s = _load_settings()
    return {
        "enabled": s.personalization_enabled,
        "auto_learn": s.personalization_auto_learn,
        "items": personalization_mgr.list_items(),
    }


@app.post("/personalization/items")
async def add_personalization_item(payload: PersonalizationItemPayload):
    try:
        item = personalization_mgr.add_item(payload.content, payload.category, source="manual")
        return {"status": "added", "item": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/personalization/items/{item_id}")
async def update_personalization_item(item_id: str, payload: PersonalizationItemPayload):
    try:
        item = personalization_mgr.update_item(item_id, payload.content, payload.category)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not item:
        raise HTTPException(status_code=404, detail="Memory item not found.")
    return {"status": "updated", "item": item}


@app.delete("/personalization/items/{item_id}")
async def delete_personalization_item(item_id: str):
    return {"deleted": personalization_mgr.delete_item(item_id)}


@app.delete("/personalization")
async def wipe_personalization_memory():
    personalization_mgr.wipe_all()
    return {"wiped": True}


# ──────────────────────────────────────────────
# Native Ollama Proxy Endpoints
# ──────────────────────────────────────────────

@app.post("/ollama/test")
async def test_ollama_endpoint(req: OllamaUrlRequest):
    url = _validate_loopback_url(req.ollama_url)
    try:
        ver_data, models = await asyncio.gather(
            llm_engine.get_version(override_url=url),
            llm_engine.list_models(override_url=url),
        )
        names = [m.get("name") or m.get("model") for m in models if m.get("name") or m.get("model")]
        return {
            "online": True,
            "ollama_url": url,
            "version": ver_data.get("version", "unknown"),
            "count": len(names),
            "models": names,
        }
    except Exception as exc:
        return {"online": False, "ollama_url": url, "version": None, "count": 0, "error": str(exc)}


@app.get("/ollama/version")
async def ollama_version():
    try:
        return await llm_engine.get_version()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.get("/ollama/ps")
async def ollama_ps():
    try:
        models = await llm_engine.get_running_models()
        return {"online": True, "models": models}
    except OllamaNotRunningError as exc:
        return {"online": False, "models": [], "error": str(exc)}


@app.post("/ollama/unload")
async def ollama_unload(req: UnloadRequest = Body(default=UnloadRequest())):
    try:
        unloaded = await llm_engine.unload_model(req.name)
        return {"status": "unloaded", "models": unloaded}
    except OllamaNotRunningError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.post("/ollama/show")
async def ollama_show(req: OllamaModelRequest):
    try:
        info = await llm_engine.get_model_info(req.name)
        return {
            "name": req.name,
            "details": info.get("details", {}),
            "model_info": {
                k: v for k, v in (info.get("model_info") or {}).items()
                if any(tag in k for tag in ("context_length", "parameter_count", "architecture", "block_count"))
            },
            "capabilities": info.get("capabilities", []),
            "parameters": info.get("parameters", ""),
        }
    except ModelNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except OllamaNotRunningError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.post("/ollama/pull")
async def ollama_pull(req: OllamaModelRequest):
    async def event_stream():
        async for ev in llm_engine.pull_model_stream(req.name):
            yield json.dumps(ev) + "\n"
    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@app.delete("/ollama/delete")
async def ollama_delete(req: OllamaModelRequest):
    try:
        ok = await llm_engine.delete_model(req.name)
        return {"deleted": ok, "name": req.name}
    except ModelNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except OllamaNotRunningError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


# ──────────────────────────────────────────────
# Auto-Saved Chats, Explicit Save & Backup Restore
# ──────────────────────────────────────────────

@app.get("/chats")
async def list_chats(reset_ephemeral: bool = False):
    s = _load_settings()
    if not s.persist_chats:
        if reset_ephemeral:
            with _store_lock:
                _volatile_chats.clear()
            for sess in memory_mgr.get_all_sessions():
                memory_mgr.clear_session(sess["session_id"])
            with _files_lock:
                _session_files.clear()
            return {"chats": [], "ephemeral": True}
        chats = _read_chats(s)
        chats.sort(key=lambda c: (bool(c.get("pinned")), float(c.get("updated_at") or 0)), reverse=True)
        return {"chats": chats, "ephemeral": True}
    chats = _read_chats(s)
    chats.sort(key=lambda c: (bool(c.get("pinned")), float(c.get("updated_at") or 0)), reverse=True)
    return {"chats": chats, "ephemeral": False}


@app.put("/chats/{chat_id}")
async def upsert_chat(chat_id: str, payload: ChatSessionPayload):
    chats = _read_chats()
    now_ms = time.time() * 1000
    record = payload.model_dump()
    record["id"] = chat_id
    if not record.get("created_at"):
        record["created_at"] = now_ms
    if not record.get("updated_at"):
        record["updated_at"] = now_ms
    chats = [c for c in chats if c.get("id") != chat_id]
    chats.insert(0, record)
    _write_chats(chats)
    return {"status": "saved", "chat": record}


@app.patch("/chats/{chat_id}")
async def patch_chat(chat_id: str, payload: ChatPatchPayload):
    chats = _read_chats()
    target = next((c for c in chats if c.get("id") == chat_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Chat not found")
    if payload.title is not None:
        target["title"] = payload.title.strip() or target.get("title", "Untitled")
    if payload.pinned is not None:
        target["pinned"] = bool(payload.pinned)
    _write_chats(chats)
    return {"status": "updated", "chat": target}


@app.delete("/chats/{chat_id}")
async def delete_chat(chat_id: str):
    chats = _read_chats()
    new_chats = [c for c in chats if c.get("id") != chat_id]
    _write_chats(new_chats)
    memory_mgr.clear_session(chat_id)
    with _files_lock:
        _session_files.pop(chat_id, None)
    return {"deleted": len(new_chats) < len(chats)}


@app.delete("/chats")
async def clear_all_chats():
    _write_chats([])
    for sess in memory_mgr.get_all_sessions():
        memory_mgr.clear_session(sess["session_id"])
    with _files_lock:
        _session_files.clear()
    return {"cleared": True}


@app.get("/chats/export")
async def export_all_chats(format: str = "json"):
    chats = _read_chats()
    if format.lower() == "md":
        bundle = [
            f"# ARIA Conversation Backup\n\n- **Chats:** {len(chats)}\n- **Exported:** {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC\n\n---\n"
        ]
        for ch in chats:
            bundle.append(_chat_to_markdown(ch))
        return PlainTextResponse(
            content="\n\n".join(bundle),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="aria_all_chats.md"'},
        )
    return JSONResponse(
        content={"version": config.APP_VERSION, "exported_at": datetime.utcnow().isoformat(), "chats": chats},
        headers={"Content-Disposition": 'attachment; filename="aria_all_chats.json"'},
    )


@app.post("/chats/import")
async def import_chats_archive(payload: Any = Body(...)):
    raw_list = payload.get("chats") if isinstance(payload, dict) else payload
    if not isinstance(raw_list, list):
        raise HTTPException(status_code=400, detail="Expected a JSON array or {'chats': [...]} archive.")

    existing = {c.get("id"): c for c in _read_chats() if c.get("id")}
    imported_count = 0
    for item in raw_list:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        validated = ChatSessionPayload(**item).model_dump()
        existing[validated["id"]] = validated
        imported_count += 1

    merged = sorted(
        existing.values(),
        key=lambda c: (bool(c.get("pinned")), float(c.get("updated_at") or 0)),
        reverse=True,
    )
    _write_chats(merged)
    return {"status": "imported", "imported": imported_count, "total": len(merged)}


@app.get("/chats/{chat_id}/export")
async def export_single_chat(chat_id: str, format: str = "md"):
    chat = next((c for c in _read_chats() if c.get("id") == chat_id), None)
    if not chat:
        history = memory_mgr.get_history(chat_id)
        chat = {"id": chat_id, "title": f"ARIA Chat ({chat_id})", "messages": history}

    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in chat_id)
    if format.lower() == "json":
        return JSONResponse(
            content=chat,
            headers={"Content-Disposition": f'attachment; filename="aria_chat_{safe_id}.json"'},
        )
    return PlainTextResponse(
        content=_chat_to_markdown(chat),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="aria_chat_{safe_id}.md"'},
    )


# ──────────────────────────────────────────────
# Local File Context routes (.txt, .md, .pdf)
# ──────────────────────────────────────────────

@app.post("/files/upload")
async def upload_local_file(
    file: UploadFile = File(...),
    session_id: str = Form("default"),
):
    settings = _load_settings()
    filename = Path(file.filename or "document.txt").name
    ext = Path(filename).suffix.lower()
    if ext not in {".txt", ".md", ".pdf"}:
        raise HTTPException(status_code=400, detail="Allowed file types: .txt, .md, .pdf")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw_bytes) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 10 MB offline limit.")

    try:
        extracted, page_count = await asyncio.to_thread(_extract_document_text, filename, raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read file: {exc}")

    extracted = extracted.strip()
    if not extracted:
        raise HTTPException(status_code=400, detail="No readable text found in file.")

    limit = settings.max_file_chars
    truncated = len(extracted) > limit
    context_text = extracted[:limit]
    if truncated:
        context_text += "\n\n[...document truncated to configured file character limit...]"

    record = {
        "filename": filename,
        "ext": ext,
        "size_bytes": len(raw_bytes),
        "chars": len(extracted),
        "context_chars": len(context_text),
        "pages": page_count,
        "truncated": truncated,
        "preview": extracted[:260],
        "text": context_text,
        "uploaded_at": datetime.utcnow().isoformat(),
    }
    with _files_lock:
        _session_files[session_id] = record

    return {
        "status": "attached",
        "session_id": session_id,
        **{k: v for k, v in record.items() if k != "text"},
    }


@app.get("/files/{session_id}")
async def get_session_file(session_id: str):
    with _files_lock:
        record = _session_files.get(session_id)
        if not record:
            return {"file": None}
        return {"file": {k: v for k, v in record.items() if k != "text"}}


@app.delete("/files/{session_id}")
async def clear_session_file(session_id: str):
    with _files_lock:
        removed = _session_files.pop(session_id, None) is not None
    return {"session_id": session_id, "removed": removed}


# ──────────────────────────────────────────────
# Chat endpoints (Native /api/chat with full Settings options)
# ──────────────────────────────────────────────

@app.post("/chat")
async def chat_stream(request: ChatRequest):
    settings = _load_settings()
    session_id = request.session_id
    raw_query = request.message.strip()
    mode_cand = request.explain_mode or settings.default_explain_mode
    explain_mode = mode_cand if mode_cand in config.EXPLAIN_MODES else "normal"

    try:
        model_name = await llm_engine.resolve_model(request.model_name)
    except OllamaNotRunningError as exc:
        if request.stream_events:
            async def err_ndjson():
                yield json.dumps({"type": "error", "error": str(exc)}) + "\n"
            return StreamingResponse(err_ndjson(), media_type="application/x-ndjson", status_code=503)
        raise HTTPException(status_code=503, detail=str(exc))
    except ModelNotFoundError as exc:
        if request.stream_events:
            async def err_ndjson():
                yield json.dumps({"type": "error", "error": str(exc)}) + "\n"
            return StreamingResponse(err_ndjson(), media_type="application/x-ndjson", status_code=404)
        raise HTTPException(status_code=404, detail=str(exc))

    guardrail_trace = await check_query(
        query=raw_query,
        llm_engine=llm_engine,
        model_name=model_name,
        use_llm_classifier=True,
    )
    if guardrail_trace.decision == "rejected":
        refusal = get_refusal_message(guardrail_trace)
        memory_mgr.add_message(session_id, user_input=raw_query, ai_output=refusal)
        if request.stream_events:
            async def refusal_ndjson():
                yield json.dumps({"type": "token", "content": refusal}) + "\n"
                yield json.dumps({
                    "type": "meta",
                    "model": model_name,
                    "elapsed_ms": 1.0,
                    "tokens": len(refusal.split()),
                    "tokens_per_sec": 0.0,
                }) + "\n"
            return StreamingResponse(refusal_ndjson(), media_type="application/x-ndjson")

        async def refusal_text():
            yield refusal
        return StreamingResponse(refusal_text(), media_type="text/plain")

    _hydrate_memory_from_disk(session_id)
    history = memory_mgr.get_history(session_id)
    file_ctx = _get_session_file_context(session_id, settings)
    pers_lines = personalization_mgr.get_prompt_lines() if settings.personalization_enabled else None
    system_prompt = config.build_system_prompt(
        explain_mode=explain_mode,
        custom_system_prompt=settings.custom_system_prompt,
        file_context=file_ctx,
        personalization_items=pers_lines,
    )

    if request.stream_events:
        async def ndjson_generator():
            accumulated: list[str] = []
            try:
                async for ev in llm_engine.generate_stream_events(
                    prompt=raw_query,
                    model_name=model_name,
                    system_prompt=system_prompt,
                    history=history,
                    temperature=settings.temperature,
                    top_p=settings.top_p,
                    repeat_penalty=settings.repeat_penalty,
                    num_predict=settings.num_predict,
                    num_ctx=settings.num_ctx,
                    seed=settings.seed,
                    keep_alive=settings.keep_alive,
                    think=settings.think,
                    stream=settings.stream,
                    json_format=settings.json_format,
                ):
                    if ev["type"] == "token":
                        accumulated.append(ev["content"])
                    elif ev["type"] == "meta":
                        prompt_tokens = ev.get("prompt_eval_count") or 0
                        warn_limit = int(settings.num_ctx * (settings.context_guard_warn_pct / 100.0))
                        if prompt_tokens and prompt_tokens >= warn_limit:
                            ev["context_warning"] = (
                                f"Prompt used {prompt_tokens}/{settings.num_ctx} ctx tokens "
                                f"({round(prompt_tokens / settings.num_ctx * 100)}%)."
                            )
                    yield json.dumps(ev) + "\n"
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                accumulated.append(f"\n[Inference Error: {exc}]")
                yield json.dumps({"type": "error", "error": str(exc)}) + "\n"
            finally:
                full_reply = "".join(accumulated)
                if full_reply.strip():
                    memory_mgr.add_message(session_id, user_input=raw_query, ai_output=full_reply)
                    if settings.personalization_enabled and settings.personalization_auto_learn:
                        asyncio.create_task(
                            personalization_mgr.learn_from_turn(llm_engine, model_name, raw_query, full_reply)
                        )

        return StreamingResponse(ndjson_generator(), media_type="application/x-ndjson")

    async def text_generator():
        accumulated: list[str] = []
        try:
            async for chunk in llm_engine.generate_stream(
                prompt=raw_query,
                model_name=model_name,
                system_prompt=system_prompt,
                history=history,
                temperature=settings.temperature,
                top_p=settings.top_p,
                repeat_penalty=settings.repeat_penalty,
                num_predict=settings.num_predict,
                num_ctx=settings.num_ctx,
                seed=settings.seed,
                keep_alive=settings.keep_alive,
                think=settings.think,
                stream=settings.stream,
                json_format=settings.json_format,
            ):
                accumulated.append(chunk)
                yield chunk
        except asyncio.CancelledError:
            raise
        finally:
            full_reply = "".join(accumulated)
            if full_reply.strip():
                memory_mgr.add_message(session_id, user_input=raw_query, ai_output=full_reply)

    return StreamingResponse(text_generator(), media_type="text/plain")


@app.post("/chat/sync", response_model=ChatResponse)
async def chat_sync(request: ChatRequest):
    settings = _load_settings()
    session_id = request.session_id
    raw_query = request.message.strip()
    mode_cand = request.explain_mode or settings.default_explain_mode
    explain_mode = mode_cand if mode_cand in config.EXPLAIN_MODES else "normal"

    try:
        model_name = await llm_engine.resolve_model(request.model_name)
    except OllamaNotRunningError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ModelNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    start_t = time.perf_counter()

    guardrail_trace = await check_query(
        query=raw_query,
        llm_engine=llm_engine,
        model_name=model_name,
        use_llm_classifier=True,
    )
    if guardrail_trace.decision == "rejected":
        refusal = get_refusal_message(guardrail_trace)
        memory_mgr.add_message(session_id, user_input=raw_query, ai_output=refusal)
        return ChatResponse(
            session_id=session_id,
            model_name=model_name,
            response=refusal,
            guardrail_triggered=True,
            guardrail_reason=guardrail_trace.reason,
            latency_ms=round((time.perf_counter() - start_t) * 1000, 2),
            tokens=len(refusal.split()),
            tokens_per_sec=0.0,
            timestamp=datetime.utcnow(),
        )

    _hydrate_memory_from_disk(session_id)
    history = memory_mgr.get_history(session_id)
    file_ctx = _get_session_file_context(session_id, settings)
    pers_lines = personalization_mgr.get_prompt_lines() if settings.personalization_enabled else None
    system_prompt = config.build_system_prompt(
        explain_mode=explain_mode,
        custom_system_prompt=settings.custom_system_prompt,
        file_context=file_ctx,
        personalization_items=pers_lines,
    )

    try:
        reply = await llm_engine.generate(
            prompt=raw_query,
            model_name=model_name,
            system_prompt=system_prompt,
            history=history,
            temperature=settings.temperature,
            top_p=settings.top_p,
            repeat_penalty=settings.repeat_penalty,
            num_predict=settings.num_predict,
            num_ctx=settings.num_ctx,
            seed=settings.seed,
            keep_alive=settings.keep_alive,
            think=settings.think,
            json_format=settings.json_format,
        )
        memory_mgr.add_message(session_id, user_input=raw_query, ai_output=reply)
        elapsed_s = max(time.perf_counter() - start_t, 1e-6)
        tokens = max(1, len(reply.split()))
        return ChatResponse(
            session_id=session_id,
            model_name=model_name,
            response=reply,
            guardrail_triggered=False,
            guardrail_reason=None,
            latency_ms=round(elapsed_s * 1000, 2),
            tokens=tokens,
            tokens_per_sec=round(tokens / elapsed_s, 1),
            timestamp=datetime.utcnow(),
        )
    except Exception as exc:
        logger.error("Chat sync failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


# ──────────────────────────────────────────────
# Model & Session Management
# ──────────────────────────────────────────────

@app.get("/models")
async def list_models():
    settings = _load_settings()
    explain_modes = [
        {"id": k, "label": v["label"], "instruction": v["instruction"]}
        for k, v in config.EXPLAIN_MODES.items()
    ]
    try:
        models = await llm_engine.list_models()
        available_names = sorted(
            m.get("name") or m.get("model")
            for m in models
            if m.get("name") or m.get("model")
        )
        presets = []
        for preset in config.MODEL_PRESETS:
            matched = _match_installed(preset["id"], available_names)
            presets.append({
                **preset,
                "installed": matched is not None,
                "matched_name": matched,
            })

        try:
            default_model = await llm_engine.resolve_model(None)
        except Exception:
            default_model = config.DEFAULT_CHAT_MODEL

        # Seed initial agent_added_models once on first run with the auto-selected default model
        added = [m for m in settings.agent_added_models if m in available_names]
        if not added and available_names:
            seed_m = default_model if default_model in available_names else available_names[0]
            added = [seed_m]
            settings.agent_added_models = added
            _save_settings(settings)

        dismissed = [m for m in settings.dismissed_models if m in available_names]
        meta_by_name = {(m.get("name") or m.get("model")): m for m in models}
        discovered = [
            {
                "name": name,
                "size": meta_by_name.get(name, {}).get("size", 0),
                "details": meta_by_name.get(name, {}).get("details", {}),
            }
            for name in available_names
            if name not in added and name not in dismissed
        ]

        return {
            "status": "online",
            "ollama_url": llm_engine.base_url,
            "count": len(available_names),
            "default_model": added[0] if added else default_model,
            "available_models": available_names,
            "agent_added_models": added,
            "dismissed_models": dismissed,
            "discovered_models": discovered,
            "presets": presets,
            "explain_modes": explain_modes,
            "models_meta": models,
        }
    except OllamaNotRunningError as err:
        presets = [{**p, "installed": False, "matched_name": None} for p in config.MODEL_PRESETS]
        return {
            "status": "offline",
            "ollama_url": llm_engine.base_url,
            "error": str(err),
            "count": 0,
            "default_model": config.DEFAULT_CHAT_MODEL,
            "available_models": [],
            "agent_added_models": [],
            "dismissed_models": [],
            "discovered_models": [],
            "presets": presets,
            "explain_modes": explain_modes,
            "models_meta": [],
        }


@app.post("/models/agent/add")
async def add_agent_model(req: OllamaModelRequest):
    settings = _load_settings()
    info = {}
    try:
        info = await llm_engine.get_model_info(req.name)
    except Exception:
        pass
    if req.name not in settings.agent_added_models:
        settings.agent_added_models.append(req.name)
    settings.dismissed_models = [m for m in settings.dismissed_models if m != req.name]
    _save_settings(settings)
    return {
        "status": "added",
        "name": req.name,
        "details": info.get("details", {}),
        "agent_added_models": settings.agent_added_models,
    }


@app.post("/models/agent/dismiss")
async def dismiss_agent_model(req: OllamaModelRequest):
    settings = _load_settings()
    if req.name not in settings.dismissed_models:
        settings.dismissed_models.append(req.name)
    _save_settings(settings)
    return {"status": "dismissed", "name": req.name, "dismissed_models": settings.dismissed_models}


@app.post("/models/agent/restore")
async def restore_agent_model(req: OllamaModelRequest):
    settings = _load_settings()
    settings.dismissed_models = [m for m in settings.dismissed_models if m != req.name]
    _save_settings(settings)
    return {"status": "restored", "name": req.name, "dismissed_models": settings.dismissed_models}


@app.get("/sessions")
async def get_sessions():
    return {"sessions": memory_mgr.get_all_sessions()}


@app.delete("/sessions/{session_id}")
async def clear_session(session_id: str):
    cleared = memory_mgr.clear_session(session_id)
    with _files_lock:
        _session_files.pop(session_id, None)
    return {"session_id": session_id, "cleared": cleared}


@app.get("/sessions/{session_id}/export")
async def export_session_markdown(session_id: str):
    return await export_single_chat(session_id, format="md")


# ──────────────────────────────────────────────
# Benchmark & Explainability endpoints
# ──────────────────────────────────────────────

@app.post("/benchmark/run")
async def run_benchmark(req: BenchmarkRunRequest):
    models_to_test = req.models or config.BENCHMARK_MODELS
    try:
        report: BenchmarkReport = await benchmark_harness.run_benchmark(
            models=models_to_test,
            limit_questions=req.question_limit,
        )
        return {"message": "Benchmark completed", "run_id": report.run_id, "summary": report.summary}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/benchmark/results")
async def get_benchmark_results():
    report = load_latest_report()
    if not report:
        return {"status": "no_results_found"}
    return report.model_dump()


@app.get("/benchmark/report", response_class=HTMLResponse)
async def get_benchmark_html_report():
    html_path = get_report_html_path()
    if not html_path or not html_path.exists():
        return HTMLResponse(content="<h3>No benchmark report available yet.</h3>", status_code=404)
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


@app.post("/explain", response_model=ExplainabilityTrace)
async def get_explainability_trace(req: ExplainRequest):
    try:
        return await explainability_engine.generate_trace(
            query=req.query,
            session_id=req.session_id,
            model_name=req.model_name,
        )
    except OllamaNotRunningError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ModelNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/explain/audit")
async def get_rai_audit_report(model_name: str | None = None):
    try:
        report = await explainability_engine.build_full_report(model_name=model_name)
        return report.model_dump()
    except OllamaNotRunningError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ModelNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ──────────────────────────────────────────────
# Health & Hardware Info
# ──────────────────────────────────────────────

@app.get("/health")
async def health_check():
    is_running, sys_info = await asyncio.gather(
        llm_engine.is_ollama_running(),
        asyncio.to_thread(get_system_info),
    )
    return {
        "status": "healthy" if is_running else "ollama_disconnected",
        "ollama_online": is_running,
        "ollama_url": llm_engine.base_url,
        "version": config.APP_VERSION,
        "timestamp": datetime.utcnow().isoformat(),
        "hardware": sys_info.model_dump(),
    }
