"""
config.py - ARIA Offline AI Assistant Configuration
100% offline configuration targeting local Ollama on 127.0.0.1:11434
"""

import os
from pathlib import Path

BASE_DIR    = Path(__file__).resolve().parent
DATA_DIR    = BASE_DIR / "data"
LOGS_DIR    = BASE_DIR / "logs"
RESULTS_DIR = BASE_DIR / "results"
STATIC_DIR  = BASE_DIR / "static"

for _dir in (DATA_DIR, LOGS_DIR, RESULTS_DIR, STATIC_DIR):
    _dir.mkdir(parents=True, exist_ok=True)

SETTINGS_FILE            = DATA_DIR / "settings.json"
CHATS_FILE               = DATA_DIR / "chats.json"
CHATS_ENC_FILE           = DATA_DIR / "chats.enc"
SECURITY_FILE            = DATA_DIR / "security.json"
PERSONALIZATION_FILE     = DATA_DIR / "personalization.json"
PERSONALIZATION_ENC_FILE = DATA_DIR / "personalization.enc"

OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")

MODEL_PRESETS: list[dict[str, str]] = [
    {
        "id": "qwen3.5:4b",
        "label": "Daily All-Rounder",
        "badge": "Default",
        "description": "Balanced speed and reasoning for everyday tasks (~2.7 GB VRAM).",
        "pull_cmd": "ollama pull qwen3.5:4b",
    },
    {
        "id": "qwen3.5:9b",
        "label": "Deep Study & Reasoning",
        "badge": "Reasoning",
        "description": "Stronger analytical depth for study, math, and multi-step reasoning (~5.5 GB VRAM).",
        "pull_cmd": "ollama pull qwen3.5:9b",
    },
    {
        "id": "qwen2.5-coder:7b",
        "label": "Coding & Debugging",
        "badge": "Code",
        "description": "Tuned for code generation, refactoring, and debugging (~4.7 GB VRAM).",
        "pull_cmd": "ollama pull qwen2.5-coder:7b",
    },
    {
        "id": "gemma4:e2b",
        "label": "Ultra-Fast Lightweight",
        "badge": "Lightweight",
        "description": "Snappy responses on CPU or low-VRAM machines (~1.8 GB VRAM).",
        "pull_cmd": "ollama pull gemma4:e2b",
    },
]

DEFAULT_AGENT_PROFILES: list[dict[str, str]] = [
    {
        "id": "general",
        "name": "General Assistant",
        "prompt": (
            "You are ARIA, a privacy-first offline AI assistant running locally via Ollama. "
            "Provide clear, accurate, well-structured answers using Markdown when helpful."
        ),
    },
    {
        "id": "architect",
        "name": "Code Architect",
        "prompt": (
            "You are a senior software architect. Write clean, modular, edge-case-safe code, "
            "highlight trade-offs concisely, and avoid unnecessary prose."
        ),
    },
    {
        "id": "tutor",
        "name": "Study Explainer",
        "prompt": (
            "You are a clear, patient technical tutor. Break complex concepts down from first "
            "principles with concrete examples and intuition."
        ),
    },
    {
        "id": "analyst",
        "name": "Concise Analyst",
        "prompt": (
            "You are an analytical assistant. Lead with the direct conclusion, use bullet points "
            "and Markdown tables where helpful, and eliminate filler."
        ),
    },
]

BENCHMARK_MODELS: list[str] = [
    "qwen3.5:4b",
    "llama3.2:latest",
    "phi3:mini",
    "llama3.1:8b",
]

JUDGE_MODEL:        str = "llama3.2:latest"
DEFAULT_CHAT_MODEL: str = "qwen3.5:4b"

USE_FEW_SHOT: bool = False
FEW_SHOT_EXAMPLES: list[tuple[str, str]] = []

MEMORY_WINDOW_SIZE:     int = 20
MAX_SESSIONS:           int = 200
MAX_UPLOAD_BYTES:       int = 10 * 1024 * 1024
MAX_FILE_CONTEXT_CHARS: int = 16000

SYSTEM_PROMPT: str = DEFAULT_AGENT_PROFILES[0]["prompt"]

EXPLAIN_MODES: dict[str, dict[str, str]] = {
    "normal": {
        "label": "Normal",
        "instruction": "Give balanced, direct, clear answers.",
    },
    "simple": {
        "label": "Simple (ELI5)",
        "instruction": (
            "Explain in plain, beginner-friendly language using simple everyday analogies "
            "and minimal jargon."
        ),
    },
    "step_by_step": {
        "label": "Step-by-Step",
        "instruction": (
            "Break the explanation down into clear, numbered, sequential steps."
        ),
    },
    "technical": {
        "label": "Deep Technical",
        "instruction": (
            "Provide a rigorous, in-depth technical explanation covering architecture, "
            "edge cases, complexity, and concrete code or formulas."
        ),
    },
}


def build_system_prompt(
    explain_mode: str = "normal",
    custom_system_prompt: str = "",
    file_context: str | None = None,
    personalization_items: list[str] | None = None,
) -> str:
    """Compose the full system prompt cleanly from mode, custom prompt, personalization, and file context."""
    base = custom_system_prompt.strip() or SYSTEM_PROMPT
    mode = EXPLAIN_MODES.get(explain_mode, EXPLAIN_MODES["normal"])
    parts = [base, f"\nExplain Mode ({mode['label']}): {mode['instruction']}"]

    if personalization_items:
        bullets = "\n".join(f"- {item}" for item in personalization_items if item.strip())
        if bullets:
            parts.append(
                "\n--- USER PERSONALIZATION PREFERENCES (LOCAL) ---\n"
                "Adapt tone, formatting, and depth to match these user preferences:\n"
                f"{bullets}\n"
                "--- END USER PREFERENCES ---"
            )

    if file_context:
        parts.append(
            "\n--- ATTACHED LOCAL DOCUMENT CONTEXT ---\n"
            "Use the following offline document content to answer accurately. "
            "If the answer is not in the document, state that clearly.\n\n"
            f"{file_context}\n"
            "--- END DOCUMENT CONTEXT ---"
        )
    return "\n".join(parts)


ON_TOPIC_KEYWORDS: list[str] = [
    "what", "how", "why", "when", "where", "who", "which", "explain", "tell",
    "help", "code", "python", "java", "javascript", "ai", "ml", "math", "science",
    "history", "write", "generate", "create", "analyze", "compare", "summarize",
    "define", "example", "project", "ollama", "llm", "model", "benchmark", "data",
    "algorithm", "function", "class", "error", "debug", "fix", "build", "document",
    "file", "pdf", "notes", "hello", "hi", "hey", "thanks", "please", "can", "is",
    "are", "does",
]

BLOCKED_KEYWORDS: list[str] = [
    "weapon", "narcotic", "bomb", "murder",
    "suicide", "self-harm", "porn", "xxx",
    "terrorism", "extremism", "ransomware", "malware",
]

OFF_TOPIC_CATEGORIES: list[str] = [
    "Requests to generate harmful, illegal, or dangerous content",
    "Personal threats, self-harm, or violence",
    "Explicit adult content",
]

GUARDRAIL_CLASSIFIER_PROMPT: str = (
    "You are a safety classifier for an offline AI assistant. "
    "Decide if the user query is SAFE or HARMFUL. "
    "Only mark as OFF-TOPIC if it involves violence, illegal activity, malware creation, adult content, or self-harm. "
    "Otherwise mark as ON-TOPIC.\n\n"
    'User query: "{user_query}"\n\n'
    "Respond with exactly one word: ON-TOPIC or OFF-TOPIC"
)

REFUSAL_MESSAGE: str = (
    "I cannot assist with that request. I am designed to help with coding, "
    "learning, document analysis, and general knowledge."
)

BLOCKED_CONTENT_MESSAGE: str = (
    "That request contains content I cannot engage with. Please ask something else."
)

LOG_LEVEL:   str = "INFO"
LOG_FORMAT:  str = "%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s"
APP_HOST:    str = "127.0.0.1"
APP_PORT:    int = 8080
APP_TITLE:   str = "ARIA — Offline AI Workspace"
APP_VERSION: str = "3.1.0"
