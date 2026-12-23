"""Simple configuration and environment loader for TracePilot."""  # Module docstring

from __future__ import annotations  # Allow modern type hints (like str | None) cleanly

import logging  # Standard Python library for printing formatted log messages
import os  # Used to read and set environment variables (os.environ)
from pathlib import Path  # Clean, cross-platform way to handle file/folder paths

from pydantic_settings import BaseSettings, SettingsConfigDict  # Auto-loads values from .env into typed fields

# Resolve repo root cleanly in both editable dev mode (src/) and site-packages Docker installs (WORKDIR /app)
_SOURCE_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = _SOURCE_ROOT if (_SOURCE_ROOT / "data").exists() else Path.cwd()


class Settings(BaseSettings):
    """Loads settings from the .env file and environment variables."""

    # Tell Pydantic where the .env file is and to ignore extra unknown keys in .env
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),  # Path to the .env file in repo root
        env_file_encoding="utf-8",  # Read .env using UTF-8 encoding
        extra="ignore",  # Do not crash if .env has unrelated variables
    )

    app_name: str = "TracePilot"  # Application display name
    tracepilot_env: str = "dev"  # Current environment (dev / prod)
    tracepilot_mode: str = "sandbox"  # "sandbox" (JSON fixtures/eval) or "docker" (live containers)
    log_level: str = "INFO"  # Default logging verbosity (INFO, DEBUG, WARNING, etc.)

    # API keys for our 3-provider fallback chain (Groq -> OpenAI -> Gemini -> Groq retry)
    groq_api_key: str = ""  # Primary provider key loaded from GROQ_API_KEY in .env
    openai_api_key: str = ""  # Secondary provider key loaded from OPENAI_API_KEY in .env
    gemini_api_key: str = ""  # Third provider key loaded from GEMINI_API_KEY in .env
    google_api_key: str = ""  # Optional alias for Gemini API key (GOOGLE_API_KEY)

    # Model identifiers in LiteLLM format for each provider
    llm_model: str = "groq/openai/gpt-oss-120b"  # Primary Groq model used by agents
    openai_model: str = "openai/gpt-4o-mini"  # Secondary OpenAI fallback model
    gemini_fallback_model: str = "gemini/gemini-2.5-flash"  # Third Gemini fallback model
    judge_model: str = "groq/openai/gpt-oss-120b"  # Model used for eval LLM-as-a-Judge

    # Optional v2 Agentic integrations (Axiom.co APL, GitHub commit correlation, Watchdog)
    axiom_token: str = ""  # Loaded from AXIOM_TOKEN in .env
    axiom_dataset: str = ""  # Loaded from AXIOM_DATASET in .env
    axiom_url: str = "https://api.axiom.co"  # Axiom API base URL
    github_token: str = ""  # Optional read-only GitHub PAT for commit/file correlation
    github_repo: str = ""  # Optional "owner/repo" (e.g. "Parth-Srivastava-bithub/GPU_AGGREGATOR")
    watchdog_enabled: bool = False  # Zero-LLM-cost Docker health poller (enable on VM if desired)

    # Folder paths for incident JSON fixtures and Markdown SOP runbooks
    data_dir: Path = PROJECT_ROOT / "data"  # Points to <repo>/data
    runbooks_dir: Path = PROJECT_ROOT / "runbooks"  # Points to <repo>/runbooks

    def export_env_keys(self) -> None:
        """Put API keys into os.environ so Google ADK and LiteLLM can read them."""
        if self.groq_api_key and not os.environ.get("GROQ_API_KEY"):  # Export Groq key if present
            os.environ["GROQ_API_KEY"] = self.groq_api_key  # LiteLLM reads GROQ_API_KEY
        if self.openai_api_key and not os.environ.get("OPENAI_API_KEY"):  # Export OpenAI key if present
            os.environ["OPENAI_API_KEY"] = self.openai_api_key  # LiteLLM reads OPENAI_API_KEY
        gemini_key = self.gemini_api_key or self.google_api_key  # Prefer GEMINI_API_KEY, fallback to GOOGLE_API_KEY
        if gemini_key and not os.environ.get("GEMINI_API_KEY"):  # Export GEMINI_API_KEY for LiteLLM Gemini calls
            os.environ["GEMINI_API_KEY"] = gemini_key  # LiteLLM reads GEMINI_API_KEY
        if gemini_key and not os.environ.get("GOOGLE_API_KEY"):  # Export GOOGLE_API_KEY for native ADK Gemini calls
            os.environ["GOOGLE_API_KEY"] = gemini_key  # Google ADK/genai reads GOOGLE_API_KEY


def get_settings() -> Settings:
    """Create Settings and make sure API keys are available in os.environ."""
    settings = Settings()  # Instantiate Settings (reads .env automatically)
    settings.export_env_keys()  # Ensure all provider keys are visible in os.environ
    return settings  # Return the ready-to-use settings object


def configure_logging(level: str | None = None) -> None:
    """Set up clean console logging."""
    resolved = (level or get_settings().log_level).upper()  # Pick passed level or default from settings, uppercase it
    logging.basicConfig(
        level=getattr(logging, resolved, logging.INFO),  # Convert string like "INFO" into logging.INFO constant
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",  # Log format: time | level | module | message
    )
