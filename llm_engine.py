"""
llm_engine.py — Direct native Ollama REST API client via httpx.

Uses ONLY native Ollama endpoints (never /v1/chat/completions):
- POST /api/chat (options.num_ctx, temperature, top_p, repeat_penalty, num_predict, seed, keep_alive, think, format, stream)
- GET  /api/tags
- GET  /api/ps
- POST /api/show
- POST /api/pull
- DELETE /api/delete
- GET  /api/version
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, AsyncGenerator

import httpx

import config

logger = logging.getLogger(__name__)


class OllamaNotRunningError(RuntimeError):
    """Raised when local Ollama is unreachable."""


class ModelNotFoundError(ValueError):
    """Raised when the requested model is not pulled in Ollama."""


class LLMEngine:
    """Async native Ollama REST API wrapper."""

    def __init__(self, base_url: str = config.OLLAMA_BASE_URL):
        self._base_url = base_url.rstrip("/")
        self._verified_models: set[str] = set()
        logger.info("LLMEngine initialised (base_url=%s)", self._base_url)

    @property
    def base_url(self) -> str:
        return self._base_url

    def set_base_url(self, new_url: str) -> None:
        cleaned = (new_url or config.OLLAMA_BASE_URL).strip().rstrip("/")
        if cleaned != self._base_url:
            self._base_url = cleaned
            self._verified_models.clear()
            logger.info("Updated Ollama base_url to %s", self._base_url)

    @staticmethod
    def _build_messages(
        prompt: str,
        system_prompt: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history:
            for msg in history:
                role = "user" if msg.get("role") == "user" else "assistant"
                messages.append({"role": role, "content": msg.get("content", "")})
        messages.append({"role": "user", "content": prompt})
        return messages

    @staticmethod
    def _build_chat_payload(
        model: str,
        messages: list[dict[str, str]],
        *,
        stream: bool,
        temperature: float = 0.7,
        top_p: float = 0.9,
        repeat_penalty: float = 1.1,
        num_predict: int = 1024,
        num_ctx: int = 8192,
        seed: int | None = None,
        keep_alive: str = "15m",
        think: bool = False,
        json_format: bool = False,
    ) -> dict[str, Any]:
        options: dict[str, Any] = {
            "temperature": temperature,
            "top_p": top_p,
            "repeat_penalty": repeat_penalty,
            "num_predict": num_predict,
            "num_ctx": num_ctx,
        }
        if seed is not None:
            options["seed"] = int(seed)

        ka: str | int = -1 if str(keep_alive) == "-1" else (0 if str(keep_alive) == "0" else keep_alive)
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "think": bool(think),
            "keep_alive": ka,
            "options": options,
        }
        if json_format:
            payload["format"] = "json"
        return payload

    # ── Non-streaming /api/chat ──────────────

    async def generate(
        self,
        prompt: str,
        model_name: str | None = None,
        system_prompt: str | None = None,
        history: list[dict[str, str]] | None = None,
        stream: bool = False,
        temperature: float = 0.7,
        top_p: float = 0.9,
        repeat_penalty: float = 1.1,
        num_predict: int = 1024,
        num_ctx: int = 8192,
        seed: int | None = None,
        keep_alive: str = "15m",
        think: bool = False,
        json_format: bool = False,
    ) -> str:
        resolved_model = await self.resolve_model(model_name)
        messages = self._build_messages(prompt, system_prompt, history)
        payload = self._build_chat_payload(
            resolved_model,
            messages,
            stream=False,
            temperature=temperature,
            top_p=top_p,
            repeat_penalty=repeat_penalty,
            num_predict=num_predict,
            num_ctx=num_ctx,
            seed=seed,
            keep_alive=keep_alive,
            think=think,
            json_format=json_format,
        )
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(f"{self._base_url}/api/chat", json=payload)
                if resp.status_code == 400 and "thinking" in resp.text.lower() and payload.get("think"):
                    payload["think"] = False
                    resp = await client.post(f"{self._base_url}/api/chat", json=payload)
                resp.raise_for_status()
                return str(resp.json().get("message", {}).get("content", ""))
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise OllamaNotRunningError(f"Ollama unreachable at {self._base_url}: {exc}")

    async def generate_sync(
        self,
        query: str = "",
        prompt: str = "",
        model_name: str | None = None,
        system_prompt: str | None = None,
        history: list[dict[str, str]] | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> tuple[str, float]:
        p = query or prompt
        t0 = time.perf_counter()
        res = await self.generate(
            prompt=p,
            model_name=model_name,
            system_prompt=system_prompt,
            history=history,
            **kwargs,
        )
        return res, (time.perf_counter() - t0) * 1000

    # ── Streaming /api/chat ──────────────────

    async def generate_stream(
        self,
        prompt: str,
        model_name: str | None = None,
        system_prompt: str | None = None,
        history: list[dict[str, str]] | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[str, None]:
        async for ev in self.generate_stream_events(
            prompt=prompt,
            model_name=model_name,
            system_prompt=system_prompt,
            history=history,
            **kwargs,
        ):
            if ev["type"] == "token":
                yield ev["content"]
            elif ev["type"] == "error":
                yield f"\n\n[Error: {ev['error']}]"

    async def generate_stream_events(
        self,
        prompt: str,
        model_name: str | None = None,
        system_prompt: str | None = None,
        history: list[dict[str, str]] | None = None,
        temperature: float = 0.7,
        top_p: float = 0.9,
        repeat_penalty: float = 1.1,
        num_predict: int = 1024,
        num_ctx: int = 8192,
        seed: int | None = None,
        keep_alive: str = "15m",
        think: bool = False,
        stream: bool = True,
        json_format: bool = False,
    ) -> AsyncGenerator[dict[str, Any], None]:
        resolved_model = await self.resolve_model(model_name)
        messages = self._build_messages(prompt, system_prompt, history)
        payload = self._build_chat_payload(
            resolved_model,
            messages,
            stream=stream,
            temperature=temperature,
            top_p=top_p,
            repeat_penalty=repeat_penalty,
            num_predict=num_predict,
            num_ctx=num_ctx,
            seed=seed,
            keep_alive=keep_alive,
            think=think,
            json_format=json_format,
        )

        t0 = time.perf_counter()
        first_token_t: float | None = None
        chunk_count = 0
        eval_count: int | None = None
        prompt_eval_count: int | None = None
        eval_duration_ns: int | None = None
        full_parts: list[str] = []

        try:
            async with httpx.AsyncClient(timeout=None) as client:
                # Non-streaming mode (when stream=False in Settings)
                if not stream:
                    resp = await client.post(f"{self._base_url}/api/chat", json=payload)
                    if resp.status_code == 400 and "thinking" in resp.text.lower() and payload.get("think"):
                        payload["think"] = False
                        resp = await client.post(f"{self._base_url}/api/chat", json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    msg = data.get("message") or {}
                    thinking = msg.get("thinking") or ""
                    content = msg.get("content") or ""
                    if thinking:
                        yield {"type": "thinking", "content": thinking}
                    if content:
                        yield {"type": "token", "content": content}
                    elapsed_s = max(time.perf_counter() - t0, 1e-6)
                    eval_count = data.get("eval_count")
                    prompt_eval_count = data.get("prompt_eval_count")
                    eval_duration_ns = data.get("eval_duration")
                    tokens = int(eval_count or max(1, len(content.split())))
                    tps = (
                        round(tokens / (int(eval_duration_ns) / 1e9), 1)
                        if eval_count and eval_duration_ns
                        else round(tokens / elapsed_s, 1)
                    )
                    yield {
                        "type": "meta",
                        "model": resolved_model,
                        "elapsed_ms": round(elapsed_s * 1000, 1),
                        "ttft_ms": round(elapsed_s * 1000, 1),
                        "tokens": tokens,
                        "tokens_per_sec": tps,
                        "prompt_eval_count": prompt_eval_count,
                        "num_ctx": num_ctx,
                        "applied_options": {
                            "temperature": temperature,
                            "num_ctx": num_ctx,
                            "think": payload["think"],
                            "stream": False,
                            "format": "json" if json_format else None,
                        },
                    }
                    return

                # Native streaming mode (stream=True)
                async with client.stream("POST", f"{self._base_url}/api/chat", json=payload) as resp:
                    if resp.status_code == 400:
                        err_body = (await resp.aread()).decode("utf-8", errors="replace")
                        if "thinking" in err_body.lower() and payload.get("think"):
                            payload["think"] = False
                            async with client.stream("POST", f"{self._base_url}/api/chat", json=payload) as retry_resp:
                                retry_resp.raise_for_status()
                                async for ev in self._consume_ndjson(retry_resp):
                                    yield ev
                                    if ev["type"] == "token":
                                        if first_token_t is None:
                                            first_token_t = time.perf_counter()
                                        chunk_count += 1
                                        full_parts.append(ev["content"])
                                    elif ev["type"] == "_done":
                                        eval_count = ev.get("eval_count")
                                        prompt_eval_count = ev.get("prompt_eval_count")
                                        eval_duration_ns = ev.get("eval_duration")
                        else:
                            yield {"type": "error", "error": err_body}
                            return
                    else:
                        resp.raise_for_status()
                        async for ev in self._consume_ndjson(resp):
                            if ev["type"] == "_done":
                                eval_count = ev.get("eval_count")
                                prompt_eval_count = ev.get("prompt_eval_count")
                                eval_duration_ns = ev.get("eval_duration")
                            else:
                                if ev["type"] == "token":
                                    if first_token_t is None:
                                        first_token_t = time.perf_counter()
                                    chunk_count += 1
                                    full_parts.append(ev["content"])
                                yield ev

            elapsed_s = max(time.perf_counter() - t0, 1e-6)
            elapsed_ms = round(elapsed_s * 1000, 1)
            ttft_ms = round(((first_token_t - t0) * 1000) if first_token_t else elapsed_ms, 1)
            tokens = eval_count or max(chunk_count, len("".join(full_parts).split()))
            if eval_count and eval_duration_ns and eval_duration_ns > 0:
                tps = round(eval_count / (eval_duration_ns / 1e9), 1)
            elif first_token_t:
                tps = round(tokens / max(time.perf_counter() - first_token_t, 0.05), 1)
            else:
                tps = round(tokens / elapsed_s, 1)

            yield {
                "type": "meta",
                "model": resolved_model,
                "elapsed_ms": elapsed_ms,
                "ttft_ms": ttft_ms,
                "tokens": tokens,
                "tokens_per_sec": tps,
                "prompt_eval_count": prompt_eval_count,
                "num_ctx": num_ctx,
                "applied_options": {
                    "temperature": temperature,
                    "num_ctx": num_ctx,
                    "think": payload["think"],
                    "stream": True,
                    "format": "json" if json_format else None,
                },
            }
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            yield {"type": "error", "error": f"Ollama unreachable at {self._base_url}: {exc}"}
        except Exception as exc:
            logger.error("Streaming generation failed (%s): %s", resolved_model, exc)
            yield {"type": "error", "error": str(exc)}

    @staticmethod
    async def _consume_ndjson(resp: httpx.Response) -> AsyncGenerator[dict[str, Any], None]:
        async for line in resp.aiter_lines():
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if data.get("error"):
                yield {"type": "error", "error": str(data["error"])}
                return
            msg = data.get("message") or {}
            thinking = msg.get("thinking") or ""
            if thinking:
                yield {"type": "thinking", "content": thinking}
            content = msg.get("content") or ""
            if content:
                yield {"type": "token", "content": content}
            if data.get("done"):
                yield {
                    "type": "_done",
                    "eval_count": data.get("eval_count"),
                    "prompt_eval_count": data.get("prompt_eval_count"),
                    "eval_duration": data.get("eval_duration"),
                }
                break

    # ── Native Ollama Lifecycle Endpoints ────

    async def get_version(self, override_url: str | None = None) -> dict[str, Any]:
        target = (override_url or self._base_url).rstrip("/")
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{target}/api/version")
            resp.raise_for_status()
            return resp.json()

    async def get_running_models(self) -> list[dict[str, Any]]:
        """GET /api/ps — list models currently loaded in VRAM/RAM."""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self._base_url}/api/ps")
                resp.raise_for_status()
                return resp.json().get("models", [])
        except (httpx.ConnectError, httpx.TimeoutException):
            raise OllamaNotRunningError(f"Cannot connect to Ollama at {self._base_url}.")

    async def unload_model(self, model_name: str | None = None) -> list[str]:
        """Unload specified model (or all running models from /api/ps) via keep_alive: 0."""
        targets = [model_name] if model_name else [
            m.get("name") or m.get("model") for m in await self.get_running_models()
        ]
        unloaded: list[str] = []
        async with httpx.AsyncClient(timeout=15.0) as client:
            for name in targets:
                if not name:
                    continue
                resp = await client.post(
                    f"{self._base_url}/api/chat",
                    json={"model": name, "messages": [], "keep_alive": 0},
                )
                if resp.status_code < 400:
                    unloaded.append(name)
        return unloaded

    async def list_models(self, override_url: str | None = None) -> list[dict]:
        target = (override_url or self._base_url).rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.get(f"{target}/api/tags")
                resp.raise_for_status()
                return resp.json().get("models", [])
        except (httpx.ConnectError, httpx.TimeoutException):
            raise OllamaNotRunningError(f"Cannot connect to Ollama at {target}.")

    async def get_model_info(self, model_name: str) -> dict:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(f"{self._base_url}/api/show", json={"name": model_name})
                if resp.status_code == 404:
                    raise ModelNotFoundError(f"Model '{model_name}' not found.")
                resp.raise_for_status()
                return resp.json()
        except (httpx.ConnectError, httpx.TimeoutException):
            raise OllamaNotRunningError(f"Cannot connect to Ollama at {self._base_url}.")

    async def pull_model_stream(self, model_name: str) -> AsyncGenerator[dict[str, Any], None]:
        """Stream POST /api/pull progress events for live UI progress bars."""
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/api/pull",
                    json={"name": model_name, "stream": True},
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                            yield data
                        except json.JSONDecodeError:
                            continue
            self._verified_models.clear()
        except Exception as exc:
            yield {"error": str(exc)}

    async def delete_model(self, model_name: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.request(
                    "DELETE",
                    f"{self._base_url}/api/delete",
                    json={"name": model_name},
                )
                if resp.status_code == 404:
                    raise ModelNotFoundError(f"Model '{model_name}' not found.")
                resp.raise_for_status()
                self._verified_models.discard(model_name)
                return True
        except (httpx.ConnectError, httpx.TimeoutException):
            raise OllamaNotRunningError(f"Cannot connect to Ollama at {self._base_url}.")

    async def is_ollama_running(self, override_url: str | None = None) -> bool:
        target = (override_url or self._base_url).rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(f"{target}/api/tags")
                return resp.status_code == 200
        except Exception:
            return False

    async def get_available_model_names(self) -> list[str]:
        models = await self.list_models()
        return sorted(
            m.get("name", m.get("model", ""))
            for m in models
            if m.get("name") or m.get("model")
        )

    async def resolve_model(self, requested_model: str | None) -> str:
        if requested_model:
            await self._ensure_available(requested_model)
            return requested_model

        available = await self.get_available_model_names()
        if not available:
            raise ModelNotFoundError(
                f"No models installed in Ollama. Pull one with: ollama pull {config.DEFAULT_CHAT_MODEL}"
            )
        fallback_order = [
            config.DEFAULT_CHAT_MODEL,
            *[p["id"] for p in config.MODEL_PRESETS],
            "llama3.2:latest",
            "phi3:mini",
        ]
        for candidate in fallback_order:
            for avail in available:
                if avail == candidate or avail.split(":")[0] == candidate.split(":")[0]:
                    if ":" in candidate and ":" in avail and avail != candidate:
                        continue
                    self._verified_models.add(avail)
                    return avail
        self._verified_models.add(available[0])
        return available[0]

    async def _ensure_available(self, model_name: str) -> None:
        if model_name in self._verified_models:
            return
        if not await self.is_ollama_running():
            raise OllamaNotRunningError(f"Ollama is not running at {self._base_url}.")
        available = await self.get_available_model_names()
        matched = any(
            model_name == a or model_name.split(":")[0] == a.split(":")[0]
            for a in available
        )
        if not matched:
            raise ModelNotFoundError(f"Model '{model_name}' is not installed.")
        self._verified_models.add(model_name)

    def build_full_prompt_string(
        self,
        prompt: str,
        system_prompt: str | None = None,
        history: list[dict[str, str]] | None = None,
    ) -> str:
        parts: list[str] = []
        if system_prompt:
            parts.append(f"[SYSTEM]\n{system_prompt}\n")
        if history:
            parts.append("[CONVERSATION HISTORY]")
            for msg in history:
                label = "User" if msg["role"] == "user" else "Assistant"
                parts.append(f"  {label}: {msg['content']}")
            parts.append("")
        parts.append(f"[USER QUERY]\n{prompt}")
        return "\n".join(parts)
