"""
guardrails.py — Scope and safety guardrails for ARIA.

Two-layer filtering pipeline:
1. Lexical check — fast, deterministic word-boundary check for blocked terms
   and common safe/on-topic queries.
2. LLM classifier — evaluates borderline queries against safety rules.

Refused queries are logged to logs/refused_queries.jsonl.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import TYPE_CHECKING

import config
from models import GuardrailTrace

if TYPE_CHECKING:
    from llm_engine import LLMEngine

logger = logging.getLogger(__name__)

_REFUSED_LOG_PATH = config.LOGS_DIR / "refused_queries.jsonl"


# ──────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────

async def check_query(
    query: str,
    llm_engine: "LLMEngine | None" = None,
    model_name: str | None = None,
    use_llm_classifier: bool = True,
) -> GuardrailTrace:
    """Run the guardrail pipeline on a raw user query."""
    query_lower = query.lower().strip()

    # Layer 1a — blocked-keyword scan (word-boundary safe)
    blocked_hit = _check_blocked_keywords(query_lower)
    if blocked_hit:
        trace = GuardrailTrace(
            query=query,
            keyword_match_found=False,
            blocked_keyword_found=True,
            decision="rejected",
            reason=f"Blocked keyword detected: '{blocked_hit}'",
        )
        _log_refusal(trace)
        return trace

    # Layer 1b — on-topic keyword fast-path
    keyword_on_topic = _check_on_topic_keywords(query_lower)

    # Short greetings / polite phrases are always accepted
    if len(query_lower.split()) <= 3 and _is_greeting(query_lower):
        return GuardrailTrace(
            query=query,
            keyword_match_found=True,
            blocked_keyword_found=False,
            decision="accepted",
            reason="Short greeting / polite message.",
        )

    # Layer 2 — LLM-based classifier (only for ambiguous inputs)
    llm_result: str | None = None
    if use_llm_classifier and llm_engine is not None and not keyword_on_topic:
        llm_result = await _llm_classify(query, llm_engine, model_name)

    if llm_result and "OFF" in llm_result.upper():
        trace = GuardrailTrace(
            query=query,
            keyword_match_found=keyword_on_topic,
            blocked_keyword_found=False,
            llm_classifier_result=llm_result,
            decision="rejected",
            reason="LLM classifier deemed query unsafe/off-topic.",
        )
        _log_refusal(trace)
        return trace

    decision = "accepted"
    reason = (
        "On-topic keyword matched." if keyword_on_topic
        else "LLM classifier approved." if llm_result
        else "Default accept (classifier skipped)."
    )

    return GuardrailTrace(
        query=query,
        keyword_match_found=keyword_on_topic,
        blocked_keyword_found=False,
        llm_classifier_result=llm_result,
        decision=decision,
        reason=reason,
    )


def get_refusal_message(trace: GuardrailTrace) -> str:
    """Return the user-facing refusal string for a rejected trace."""
    if trace.blocked_keyword_found:
        return config.BLOCKED_CONTENT_MESSAGE
    return config.REFUSAL_MESSAGE


# ──────────────────────────────────────────────
# Internal helpers
# ──────────────────────────────────────────────

def _check_blocked_keywords(query_lower: str) -> str | None:
    """Return the first blocked keyword found on word boundaries, or ``None``."""
    for kw in config.BLOCKED_KEYWORDS:
        pattern = rf"(?<![a-z0-9]){re.escape(kw.lower())}(?![a-z0-9])"
        if re.search(pattern, query_lower):
            logger.warning("Blocked keyword '%s' found in query.", kw)
            return kw
    return None


def _check_on_topic_keywords(query_lower: str) -> bool:
    """Return ``True`` if any on-topic keyword appears in the query."""
    words = set(re.findall(r"[a-z0-9]+", query_lower))
    return any(kw in words for kw in config.ON_TOPIC_KEYWORDS)


def _is_greeting(text: str) -> bool:
    """Heuristic check for common greetings / polite phrases."""
    greetings = {
        "hi", "hello", "hey", "good morning", "good afternoon",
        "good evening", "thanks", "thank you", "bye", "goodbye",
        "ok", "okay", "sure", "yes", "no", "please",
    }
    return text.strip().rstrip("!.,?") in greetings


async def _llm_classify(
    query: str,
    llm_engine: "LLMEngine",
    model_name: str | None,
) -> str | None:
    """Ask the local LLM to classify an ambiguous query as ON-TOPIC or OFF-TOPIC."""
    prompt = config.GUARDRAIL_CLASSIFIER_PROMPT.format(user_query=query)

    try:
        result = await llm_engine.generate(
            prompt=prompt,
            model_name=model_name,
            system_prompt="You are a strict safety classifier. Respond with exactly one word: ON-TOPIC or OFF-TOPIC.",
            stream=False,
        )
        logger.info("LLM classifier result for query '%s...': %s", query[:40], result.strip())
        return result.strip()
    except Exception as exc:
        logger.warning("LLM classifier skipped due to error: %s", exc)
        return None


def _log_refusal(trace: GuardrailTrace) -> None:
    """Append a refused-query record to the JSONL log file."""
    record = {
        "timestamp": datetime.utcnow().isoformat(),
        **trace.model_dump(),
    }
    try:
        config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with open(_REFUSED_LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:
        logger.error("Failed to write refusal log: %s", exc)


def get_refused_queries(limit: int = 100) -> list[dict]:
    """Read the most recent refused-query log entries."""
    if not _REFUSED_LOG_PATH.exists():
        return []
    entries: list[dict] = []
    try:
        with open(_REFUSED_LOG_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Failed to read refusal log: %s", exc)
    return entries[-limit:]
