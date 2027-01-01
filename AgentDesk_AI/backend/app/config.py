"""Application configuration loaded from environment variables.

All secrets come from the environment (or a local .env file). Nothing here
prints or exposes secret values.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", populate_by_name=True
    )

    app_name: str = "AgentDesk AI"
    app_version: str = "0.2.0"

    # --- AI provider ---
    # "groq" (primary, real LLM with tool calling), "openai" (alternative),
    # or "mock" (explicit offline/test mode only - never a silent fallback).
    ai_provider: str = "groq"
    # Verified tool-calling model on Groq (see docs/GROQ_SETUP.md). Check
    # https://console.groq.com/docs/models for the current catalogue -
    # model IDs and availability change over time.
    ai_model: str = "openai/gpt-oss-120b"
    # AI_PROVIDER=ollama: the agent's brain runs on this PC (app/ai/ollama_provider.py).
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b"
    ollama_timeout_seconds: int = 300
    ollama_num_ctx: int = 8192
    # True: call Groq only when the local model fails (needs a Groq key). False: never use the cloud for the agent.
    ollama_cloud_backup: bool = True
    # AI_PROVIDER=groq: when Groq's limit is used up or Groq cannot be reached, the local model takes over (if Ollama is running).
    ollama_backup: bool = True
    # A Groq limit that resets within this many seconds is waited out: that is faster than one local step on a CPU.
    ollama_backup_wait_seconds: int = 45
    groq_api_key: str | None = None
    # Extra keys (comma separated). When one hits its limit the next is used automatically (ai/key_pool.py).
    groq_api_keys: str = ""
    # Optional cloud brain (Render): planning/chat/speech run there, tools still run on this PC. See app/cloud_main.py.
    cloud_brain_url: str = ""
    # Contact e-mail sent to Wikipedia in the User-Agent (their policy). Empty = Wikipedia is not used.
    wikipedia_contact_email: str = ""
    cloud_brain_token: str | None = None
    openai_api_key: str | None = None
    gemini_api_key: str | None = None
    # Explicit opt-in: another provider may have separate billing/data handling.
    ai_fallback_provider: str = "none"
    ai_fallback_model: str = ""
    gemini_model: str = "gemini-3.8-flash"
    openai_agent_model: str = "gpt-5.4-mini"
    # Local agent handles PC work. Cloud is explicit unless automatic fallback is opted in.
    ai_cloud_mode: str = "explicit"
    discovery_directories: str = Field(default="", validation_alias=AliasChoices("AGENTDESK_DISCOVERY_DIRECTORIES", "discovery_directories"))
    ai_timeout_seconds: int = 15          # one model turn: a stuck call is dropped after 15 s so the next key / model is tried (was 30)
    reply_script: str = "latin"           # "latin" = answers are written in English or Roman Urdu only (never Hindi / Urdu script); "native" = in the script of the question
    ai_reasoning_effort: str = "low"      # gpt-oss models think before answering; "low" cuts seconds from every planner turn ("" = model default)
    # Speech models on Groq (used by ai/groq_client.py). STT falls back in order.
    groq_stt_model: str = "whisper-large-v3"
    groq_stt_fallback_model: str = "whisper-large-v3-turbo"
    groq_tts_model: str = "canopylabs/orpheus-v1-english"
    groq_tts_voice: str = "autumn"
    ai_max_retries: int = 2
    # Strict-JSON planner rollout: legacy | shadow | structured (see orchestration/planner_mode.py).
    planner_mode: str = "legacy"
    # Bound on agentic-loop tool steps per task (cost + runaway protection).
    agent_max_steps: int = 40

    # Layer 3 (look at the screen): an image-capable Groq model. Checked on 2026-11-02: qwen/qwen3.8-27b accepted a picture and named the right button.
    vision_model: str = "qwen/qwen3.8-27b"
    stt_force_language: bool = False        # True = send the language box to Whisper as a hard setting (the old behaviour)

    # --- E-mail (OAuth client ids; see docs/EMAIL_SETUP.md). The ids are not secrets in a desktop app, but they are not committed either. ---
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    ms_oauth_client_id: str = ""

    # --- Remote (phone app): the server this PC and the phone both sign in to. The Remote page can change it. ---
    remote_server_url: str = "http://127.0.0.1:8001"
    # Ready-made steps of the phone's tool screens: "local" = only from a server on this PC, "on" = from any server, "off" = never.
    remote_tools: str = "local"

    # --- Database ---
    database_url: str = "sqlite:///./agentdesk.db"

    # --- Frontend ---
    frontend_origin: str = "http://localhost:5173"

    # --- Security ---
    allowed_directories: str = Field(
        default="", validation_alias=AliasChoices("AGENTDESK_ALLOWED_DIRECTORIES", "allowed_directories")
    )
    approved_applications: str = Field(
        default="chrome,notepad,calc,explorer,paint,task manager",
        validation_alias=AliasChoices("AGENTDESK_APPROVED_APPLICATIONS", "approved_applications"),
    )
    test_dir: str = Field(
        default="./agentdesk_test", validation_alias=AliasChoices("AGENTDESK_TEST_DIR", "test_dir")
    )
    tool_timeout_seconds: int = 30
    # "process" (default): tools run in a worker process that is killed on timeout/pause/cancel.
    # "thread": in-process (tests only; a timed-out thread cannot be stopped).
    tool_isolation: str = "process"
    # Pilot: append one privacy-safe CSV row per finished task (app/metrics.py). Off by default.
    pilot_metrics: bool = False
    # Medium/high-risk approvals expire if the action is not run in time.
    approval_ttl_seconds: int = 600

    # --- Retention (0 = disabled; nothing is ever deleted unless the user sets this) ---
    # After this many days, finished tasks lose their stored AI conversation
    # (agent_state_json) and expired rollback backups are deleted. Task rows,
    # actions and results are never deleted.
    retention_days: int = 0

    # --- Local entitlement plan: "unlimited" (default), "standard" or "free". See app/usage.py ---
    entitlement_plan: str = Field(default="unlimited", validation_alias=AliasChoices("AGENTDESK_PLAN", "entitlement_plan"))

    def resolved_allowed_directories(self) -> list[Path]:
        raw = [p.strip() for p in self.allowed_directories.split(",") if p.strip()]
        if not raw:
            raw = [str(Path.home()), str(Path(self.test_dir).resolve())]
            # Full-PC control: every other fixed drive too (D:, E: ...). The system drive stays limited to the user's home; deletes still need approval.
            system = (os.environ.get("SystemDrive") or "C:").upper()
            raw += [f"{d}:\\" for d in "DEFGHIJKLMNOPQRSTUVWXYZ" if f"{d}:" != system and Path(f"{d}:\\").exists()]
        return [Path(p).expanduser() for p in raw]

    def resolved_approved_applications(self) -> list[str]:
        return [a.strip().lower() for a in self.approved_applications.split(",") if a.strip()]

    def resolved_discovery_directories(self) -> list[Path]:
        extra = [Path(p.strip()).expanduser() for p in self.discovery_directories.split(",") if p.strip()]
        if not extra and os.name == "nt":
            # "open my FYP folder": look on every local drive (C:, D:, E: ...), not just the home folder.
            # Searching only names the user can then open; changes to files stay limited to the allowed directories.
            extra = [Path(f"{letter}:/") for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{letter}:/").exists()]
        return list(dict.fromkeys([*self.resolved_allowed_directories(), *extra]))

    @property
    def is_mock_mode(self) -> bool:
        return self.ai_provider.strip().lower() == "mock"

    @property
    def groq_configured(self) -> bool:
        return bool(self.groq_api_key or self.groq_api_keys.strip())

    @property
    def cloud_configured(self) -> bool:
        return bool(self.cloud_brain_url.strip() and (self.cloud_brain_token or "").strip())

    def resolved_groq_keys(self) -> list[str]:
        from .ai.key_pool import parse_keys

        return parse_keys(self.groq_api_key, self.groq_api_keys)


@lru_cache
def get_settings() -> Settings:
    return Settings()
