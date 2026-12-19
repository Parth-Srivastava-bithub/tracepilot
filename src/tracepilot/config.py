"""Simple configuration and environment loader for TracePilot."""  # Module docstring

from __future__ import annotations  # Allow modern type hints (like str | None) cleanly

import logging  # Standard Python library for printing formatted log messages
import os  # Used to read and set environment variables (os.environ)
from pathlib import Path  # Clean, cross-platform way to handle file/folder paths

from pydantic_settings import BaseSettings, SettingsConfigDict  # Auto-loads values from .env into typed fields

# Find the root folder of the repo (config.py -> tracepilot -> src -> logger_agents)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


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
    log_level: str = "INFO"  # Default logging verbosity (INFO, DEBUG, WARNING, etc.)

    # API keys and model names (defaulting to Groq via LiteLLM)
    groq_api_key: str = ""  # Loaded from GROQ_API_KEY in .env
    google_api_key: str = ""  # Optional: loaded from GOOGLE_API_KEY if using Gemini
    llm_model: str = "groq/llama-3.3-70b-versatile"  # Main model used by the agents
    judge_model: str = "groq/llama-3.3-70b-versatile"  # Model used for eval LLM-as-a-Judge

    # Folder paths for incident JSON fixtures and Markdown SOP runbooks
    data_dir: Path = PROJECT_ROOT / "data"  # Points to <repo>/data
    runbooks_dir: Path = PROJECT_ROOT / "runbooks"  # Points to <repo>/runbooks

    def export_env_keys(self) -> None:
        """Put API keys into os.environ so Google ADK and LiteLLM can read them."""
        if self.groq_api_key and not os.environ.get("GROQ_API_KEY"):  # If Groq key exists and isn't already exported
            os.environ["GROQ_API_KEY"] = self.groq_api_key  # Export GROQ_API_KEY for LiteLLM
        if self.google_api_key and not os.environ.get("GOOGLE_API_KEY"):  # If Google key exists and isn't exported
            os.environ["GOOGLE_API_KEY"] = self.google_api_key  # Export GOOGLE_API_KEY for Google ADK


def get_settings() -> Settings:
    """Create Settings and make sure API keys are available in os.environ."""
    settings = Settings()  # Instantiate Settings (reads .env automatically)
    settings.export_env_keys()  # Ensure keys are visible in os.environ
    return settings  # Return the ready-to-use settings object


def configure_logging(level: str | None = None) -> None:
    """Set up clean console logging."""
    resolved = (level or get_settings().log_level).upper()  # Pick passed level or default from settings, uppercase it
    logging.basicConfig(
        level=getattr(logging, resolved, logging.INFO),  # Convert string like "INFO" into logging.INFO constant
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",  # Log format: time | level | module | message
    )
