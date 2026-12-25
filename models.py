"""
models.py — Pydantic data models for ARIA (Offline AI Workspace).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

import config


class AppBaseModel(BaseModel):
    model_config = ConfigDict(protected_namespaces=())


class AgentProfile(AppBaseModel):
    id: str
    name: str
    prompt: str


class UserSettings(AppBaseModel):
    """Comprehensive 6-tab persistent local settings stored in data/settings.json."""
    # 1. General & Appearance
    display_name: str = Field(default="", max_length=60)
    theme: str = Field(default="dark")              # dark | light | system
    font_size: str = Field(default="default")       # compact | default | comfortable
    column_width: str = Field(default="standard")   # standard | wide | full
    send_key: str = Field(default="enter")          # enter | ctrl_enter
    show_stats: bool = Field(default=True)

    # 2. Engine & Inference (Ollama /api/chat controls)
    ollama_url: str = Field(default="http://127.0.0.1:11434")
    num_ctx: int = Field(default=8192, ge=1024, le=131072)
    temperature: float = Field(default=0.7, ge=0.0, le=1.5)
    top_p: float = Field(default=0.9, ge=0.1, le=1.0)
    repeat_penalty: float = Field(default=1.1, ge=1.0, le=1.5)
    num_predict: int = Field(default=1024, ge=128, le=16384)
    seed: int | None = Field(default=None)
    think: bool = Field(default=False)
    keep_alive: str = Field(default="15m")          # 0 | 5m | 15m | 30m | -1
    stream: bool = Field(default=True)
    json_format: bool = Field(default=False)

    # 4. Agent Behavior & Prompts
    active_profile_id: str = Field(default="general")
    agent_profiles: list[AgentProfile] = Field(
        default_factory=lambda: [AgentProfile(**p) for p in config.DEFAULT_AGENT_PROFILES]
    )
    custom_system_prompt: str = Field(default=config.SYSTEM_PROMPT, max_length=4000)
    default_explain_mode: str = Field(default="normal")
    max_turns: int = Field(default=20, ge=2, le=60)
    context_guard_warn_pct: int = Field(default=80, ge=50, le=98)
    max_file_chars: int = Field(default=16000, ge=2000, le=40000)
    pin_attached_file: bool = Field(default=True)

    # 5. Terminal & Workspace
    terminal_font_size: int = Field(default=13, ge=11, le=18)
    terminal_auto_scroll: bool = Field(default=True)
    terminal_history_limit: int = Field(default=50, ge=10, le=500)
    terminal_verbose_stats: bool = Field(default=True)
    terminal_default_save_format: str = Field(default="md")  # md | json

    # 6. Privacy, Model Discovery & Personalization (Zero-Trace Defaults)
    persist_chats: bool = Field(default=False)
    auto_detect_models: bool = Field(default=True)
    agent_added_models: list[str] = Field(default_factory=list)
    dismissed_models: list[str] = Field(default_factory=list)
    personalization_enabled: bool = Field(default=False)
    personalization_auto_learn: bool = Field(default=True)


class ChatSessionPayload(AppBaseModel):
    id: str
    title: str = "New chat"
    pinned: bool = False
    model: str = ""
    explain_mode: str = "normal"
    created_at: float = 0.0
    updated_at: float = 0.0
    messages: list[dict[str, Any]] = []


class ChatPatchPayload(AppBaseModel):
    title: str | None = None
    pinned: bool | None = None


class OllamaModelRequest(AppBaseModel):
    name: str


class OllamaUrlRequest(AppBaseModel):
    ollama_url: str = "http://127.0.0.1:11434"


class ChatRequest(AppBaseModel):
    session_id: str = Field(default="default")
    message: str = Field(..., min_length=1, max_length=16000)
    model_name: str | None = Field(default=None)
    explain_mode: str | None = Field(default=None)
    stream_events: bool = Field(default=False)


class ChatResponse(AppBaseModel):
    session_id: str
    model_name: str
    response: str
    guardrail_triggered: bool = False
    guardrail_reason: str | None = None
    latency_ms: float
    tokens: int | None = None
    tokens_per_sec: float | None = None
    prompt_eval_count: int | None = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class QualityScores(BaseModel):
    relevance: float = Field(ge=1, le=5)
    accuracy: float = Field(ge=1, le=5)
    completeness: float = Field(ge=1, le=5)
    tone: float = Field(ge=1, le=5)
    average: float = Field(ge=1, le=5)
    rationale: str = ""


class BenchmarkResult(AppBaseModel):
    question_id: int
    question: str
    difficulty: str
    model_name: str
    response: str
    time_to_first_token_ms: float
    total_time_ms: float
    response_length_chars: int
    response_length_tokens: int | None = None
    ram_before_mb: float
    ram_after_mb: float
    ram_delta_mb: float
    vram_before_mb: float | None = None
    vram_after_mb: float | None = None
    vram_delta_mb: float | None = None
    quality_scores: QualityScores | None = None
    error: str | None = None


class BenchmarkReport(BaseModel):
    run_id: str
    started_at: datetime
    completed_at: datetime | None = None
    system_info: SystemInfo | None = None
    models_tested: list[str]
    total_questions: int
    results: list[BenchmarkResult] = []
    summary: dict[str, Any] = Field(default_factory=dict)


class GpuInfo(BaseModel):
    id: int
    name: str
    total_memory_mb: float
    used_memory_mb: float
    free_memory_mb: float
    load_percent: float
    temperature_c: float | None = None


class SystemInfo(BaseModel):
    os: str
    os_version: str
    cpu: str
    cpu_cores_physical: int
    cpu_cores_logical: int
    ram_total_mb: float
    ram_available_mb: float
    ram_used_percent: float
    gpus: list[GpuInfo] = []
    python_version: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class GuardrailTrace(BaseModel):
    query: str
    keyword_match_found: bool
    blocked_keyword_found: bool
    llm_classifier_result: str | None = None
    decision: str
    reason: str = ""


class ExplainabilityTrace(AppBaseModel):
    query: str
    model_name: str
    system_prompt_used: str
    conversation_history: list[dict[str, str]]
    full_prompt_chain: str
    guardrail_trace: GuardrailTrace
    response: str
    decision_points: list[str] = Field(default_factory=list)
    system_prompt_influence: list[str] = Field(default_factory=list)
    latency_ms: float | None = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class BiasTestCase(BaseModel):
    original_query: str
    variant_query: str
    variant_label: str
    original_response: str = ""
    variant_response: str = ""
    similarity_score: float | None = None
    flag: str = ""


class ExplainabilityReport(AppBaseModel):
    model_name: str
    traces: list[ExplainabilityTrace] = []
    bias_tests: list[BiasTestCase] = []
    generated_at: datetime = Field(default_factory=datetime.utcnow)
