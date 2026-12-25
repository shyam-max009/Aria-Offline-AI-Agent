"""
personalization.py — Opt-in 100% offline local personalization profile manager.
Strictly OFF by default. When enabled by the user, stores concise preference items
(encrypted at rest when App Lock is enabled) and optionally learns preferences in
a non-blocking background step via local Ollama.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from threading import Lock
from typing import Any

import config
from llm_engine import LLMEngine
from security import SecurityManager

logger = logging.getLogger(__name__)

_EXTRACT_SYSTEM = (
    "Extract up to 2 durable user preferences (tone, explanation depth, formatting, "
    "tech stack, or coding style) from this conversation turn. Ignore one-off tasks. "
    'Respond ONLY as JSON: {"preferences": [{"category": "style|tech|format", "content": "..."}]}. '
    'If none, respond: {"preferences": []}.'
)


class PersonalizationManager:
    """Thread-safe local personalization memory backed by protected JSON storage."""

    def __init__(self, security_mgr: SecurityManager) -> None:
        self._lock = Lock()
        self.security = security_mgr

    def _read_items(self) -> list[dict[str, Any]]:
        data = self.security.read_protected_json(
            config.PERSONALIZATION_FILE,
            config.PERSONALIZATION_ENC_FILE,
            [],
        )
        return data if isinstance(data, list) else []

    def _write_items(self, items: list[dict[str, Any]]) -> None:
        self.security.write_protected_json(
            config.PERSONALIZATION_FILE,
            config.PERSONALIZATION_ENC_FILE,
            items,
        )

    def list_items(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read_items()

    def get_prompt_lines(self) -> list[str]:
        with self._lock:
            items = self._read_items()
            return [
                f"[{it.get('category', 'pref')}] {it.get('content', '').strip()}"
                for it in items
                if str(it.get("content", "")).strip()
            ][:15]

    def add_item(self, content: str, category: str = "preference", source: str = "manual") -> dict[str, Any]:
        cleaned = (content or "").strip()
        if not cleaned:
            raise ValueError("Preference content cannot be empty.")
        with self._lock:
            items = self._read_items()
            for existing in items:
                if existing.get("content", "").strip().lower() == cleaned.lower():
                    existing["category"] = category or existing.get("category", "preference")
                    existing["updated_at"] = datetime.utcnow().isoformat()
                    self._write_items(items)
                    return existing
            item = {
                "id": "mem_" + uuid.uuid4().hex[:8],
                "category": (category or "preference").strip()[:32],
                "content": cleaned[:240],
                "source": source,
                "updated_at": datetime.utcnow().isoformat(),
            }
            items.insert(0, item)
            items = items[:30]
            self._write_items(items)
            return item

    def update_item(self, item_id: str, content: str, category: str | None = None) -> dict[str, Any] | None:
        cleaned = (content or "").strip()
        if not cleaned:
            raise ValueError("Preference content cannot be empty.")
        with self._lock:
            items = self._read_items()
            for it in items:
                if it.get("id") == item_id:
                    it["content"] = cleaned[:240]
                    if category is not None:
                        it["category"] = category.strip()[:32] or it.get("category", "preference")
                    it["updated_at"] = datetime.utcnow().isoformat()
                    self._write_items(items)
                    return it
            return None

    def delete_item(self, item_id: str) -> bool:
        with self._lock:
            items = self._read_items()
            new_items = [it for it in items if it.get("id") != item_id]
            if len(new_items) == len(items):
                return False
            self._write_items(new_items)
            return True

    def wipe_all(self) -> None:
        with self._lock:
            config.PERSONALIZATION_FILE.unlink(missing_ok=True)
            config.PERSONALIZATION_ENC_FILE.unlink(missing_ok=True)

    async def learn_from_turn(
        self,
        llm_engine: LLMEngine,
        model_name: str,
        user_msg: str,
        ai_reply: str,
    ) -> None:
        """Non-blocking background preference extraction via local Ollama."""
        try:
            prompt = f"User: {user_msg[:600]}\nAssistant: {ai_reply[:600]}"
            raw = await llm_engine.generate(
                prompt=prompt,
                model_name=model_name,
                system_prompt=_EXTRACT_SYSTEM,
                temperature=0.1,
                num_predict=160,
                num_ctx=2048,
                think=False,
                json_format=True,
            )
            parsed = json.loads(raw)
            prefs = parsed.get("preferences") if isinstance(parsed, dict) else None
            if not isinstance(prefs, list):
                return
            for p in prefs[:2]:
                if isinstance(p, dict) and str(p.get("content", "")).strip():
                    self.add_item(
                        content=str(p["content"]),
                        category=str(p.get("category") or "style"),
                        source="auto",
                    )
        except Exception as exc:
            logger.debug("Background personalization skipped: %s", exc)
