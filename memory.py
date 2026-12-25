"""
memory.py — Thread-safe sliding-window conversation memory manager for ARIA.
"""

from __future__ import annotations

import logging
from collections import deque
from datetime import datetime
from threading import Lock
from typing import Any

import config

logger = logging.getLogger(__name__)


class SessionRecord:
    """Bookkeeping and bounded turn window for a single conversation session."""

    def __init__(self, session_id: str, window_size: int = config.MEMORY_WINDOW_SIZE):
        self.session_id = session_id
        self.window_size = max(1, window_size)
        self.messages: deque[dict[str, str]] = deque(maxlen=self.window_size * 2)
        self.created_at = datetime.utcnow()
        self.last_active = datetime.utcnow()
        self.turn_count: int = 0

    def resize(self, window_size: int) -> None:
        w = max(1, window_size)
        if w != self.window_size:
            self.window_size = w
            self.messages = deque(list(self.messages)[-(w * 2) :], maxlen=w * 2)

    def touch(self) -> None:
        self.last_active = datetime.utcnow()


class MemoryManager:
    """Thread-safe manager for multiple conversation sessions."""

    def __init__(self, window_size: int = config.MEMORY_WINDOW_SIZE):
        self._sessions: dict[str, SessionRecord] = {}
        self._lock = Lock()
        self._window_size = window_size
        logger.info("MemoryManager initialised (window=%d)", window_size)

    def set_window_size(self, window_size: int) -> None:
        with self._lock:
            self._window_size = max(1, window_size)
            for rec in self._sessions.values():
                rec.resize(self._window_size)

    def _get_or_create(self, session_id: str) -> SessionRecord:
        if session_id not in self._sessions:
            if len(self._sessions) >= config.MAX_SESSIONS:
                self._evict_oldest()
            self._sessions[session_id] = SessionRecord(session_id, self._window_size)
        return self._sessions[session_id]

    def _evict_oldest(self) -> None:
        if not self._sessions:
            return
        oldest_id = min(self._sessions, key=lambda k: self._sessions[k].last_active)
        del self._sessions[oldest_id]

    def add_message(self, session_id: str, *, user_input: str, ai_output: str) -> None:
        with self._lock:
            rec = self._get_or_create(session_id)
            rec.messages.append({"role": "user", "content": user_input})
            rec.messages.append({"role": "assistant", "content": ai_output})
            rec.turn_count += 1
            rec.touch()

    def hydrate_session(self, session_id: str, messages: list[dict[str, Any]]) -> None:
        with self._lock:
            rec = self._get_or_create(session_id)
            if rec.messages:
                return
            for m in messages[-(self._window_size * 2) :]:
                role = m.get("role")
                content = m.get("content", "")
                if role in {"user", "assistant"} and content:
                    rec.messages.append({"role": role, "content": content})
            rec.turn_count = len(rec.messages) // 2
            rec.touch()

    def get_history(self, session_id: str) -> list[dict[str, str]]:
        with self._lock:
            rec = self._get_or_create(session_id)
            rec.touch()
            return list(rec.messages)

    def get_history_as_string(self, session_id: str) -> str:
        history = self.get_history(session_id)
        return "\n".join(
            f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content']}"
            for m in history
        )

    def clear_session(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def get_all_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "session_id": rec.session_id,
                    "turn_count": rec.turn_count,
                    "created_at": rec.created_at.isoformat(),
                    "last_active": rec.last_active.isoformat(),
                }
                for rec in self._sessions.values()
            ]

    @property
    def active_session_count(self) -> int:
        return len(self._sessions)
