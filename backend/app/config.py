"""Application configuration powered by Pydantic Settings and `.env` loading.

Automatically resolves the Google Cloud project ID from:
1. Explicit `GCP_PROJECT_ID` (or `GOOGLE_CLOUD_PROJECT`) environment variable / `.env`
2. Application Default Credentials (`google.auth.default()`)
3. Active `gcloud config get-value project` CLI fallback

This ensures zero-friction local execution on Vertex AI (`asia-south1`) without
hardcoding developer-specific project IDs in source code.
"""

from __future__ import annotations

import logging
import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Resolve the `backend/` root directory regardless of current working directory.
BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _detect_gcp_project_id() -> str:
    """Auto-detect the active GCP project ID from env, ADC, or gcloud CLI."""
    # 1. Check standard Google Cloud environment variables first.
    for env_key in ("GCP_PROJECT_ID", "GOOGLE_CLOUD_PROJECT", "GCLOUD_PROJECT"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val

    # 2. Try Google Application Default Credentials (ADC).
    try:
        import google.auth

        _, detected_project = google.auth.default()
        if detected_project:
            logger.info("Auto-detected GCP_PROJECT_ID from ADC: %s", detected_project)
            return str(detected_project).strip()
    except Exception as exc:
        logger.debug("ADC project auto-detection skipped: %s", exc)

    # 3. Fallback to `gcloud config get-value project`.
    try:
        completed = subprocess.run(
            ["gcloud", "config", "get-value", "project"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        candidate = (completed.stdout or "").strip()
        if candidate and candidate != "(unset)":
            logger.info("Auto-detected GCP_PROJECT_ID from gcloud CLI: %s", candidate)
            return candidate
    except Exception as exc:
        logger.debug("gcloud project auto-detection skipped: %s", exc)

    return ""


class Settings(BaseSettings):
    """Typed runtime settings loaded from `backend/.env` and environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Brand & active persona prompt context configuration
    brand_name: str = Field(default="My Finance", alias="BRAND_NAME")
    prompt_context_dir: str = Field(default="prompts/doctor", alias="PROMPT_CONTEXT_DIR")

    # Google Cloud / Vertex AI Live API configuration
    gcp_project_id: str = Field(default="", alias="GCP_PROJECT_ID")
    gcp_location: str = Field(default="asia-south1", alias="GCP_LOCATION")
    gemini_model: str = Field(default="gemini-3.8-live", alias="GEMINI_MODEL")
    avatar_name: str = Field(default="Jay", alias="AVATAR_NAME")
    voice_name: str = Field(default="Charon", alias="VOICE_NAME")

    # FastAPI HTTP/WebSocket server settings
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )

    # Storage & logging directories (relative paths resolved against BACKEND_ROOT)
    data_dir: str = Field(default="data", alias="DATA_DIR")
    temp_recording_dir: str = Field(default="data/tmp_recordings", alias="TEMP_RECORDING_DIR")
    log_dir: str = Field(default="logs", alias="LOG_DIR")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # INR conversion rate for live token cost telemetry ($1 ~ Rs 95)
    usd_to_inr_rate: float = Field(default=95.0, alias="USD_TO_INR_RATE")

    def resolve_project_id(self) -> str:
        """Return configured GCP project ID, falling back to ADC/gcloud auto-detection."""
        if self.gcp_project_id and self.gcp_project_id.strip():
            return self.gcp_project_id.strip()
        detected = _detect_gcp_project_id()
        if detected:
            self.gcp_project_id = detected
        return self.gcp_project_id

    @property
    def cors_origin_list(self) -> List[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def data_path(self) -> Path:
        """Absolute path to the persistent data directory (`backend/data`)."""
        p = Path(self.data_dir)
        return p if p.is_absolute() else (BACKEND_ROOT / p)

    @property
    def sessions_path(self) -> Path:
        """Absolute path to per-session storage (`backend/data/sessions`)."""
        return self.data_path / "sessions"

    @property
    def temp_recording_path(self) -> Path:
        """Absolute path to temporary live recording stream buffers."""
        p = Path(self.temp_recording_dir)
        return p if p.is_absolute() else (BACKEND_ROOT / p)

    @property
    def log_path(self) -> Path:
        """Absolute path to the rotating log directory (`backend/logs`)."""
        p = Path(self.log_dir)
        return p if p.is_absolute() else (BACKEND_ROOT / p)

    @property
    def prompts_path(self) -> Path:
        """Absolute path to the active persona prompt folder."""
        raw = self.prompt_context_dir.strip()
        p = Path(raw)
        if p.is_absolute():
            return p

        candidate_backend = BACKEND_ROOT / p
        if candidate_backend.exists():
            return candidate_backend

        candidate_repo = BACKEND_ROOT.parent / p
        if candidate_repo.exists():
            return candidate_repo

        candidate_short = BACKEND_ROOT / "prompts" / p
        if candidate_short.exists():
            return candidate_short

        return candidate_backend


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached singleton Settings instance with resolved project ID."""
    settings = Settings()
    settings.resolve_project_id()
    return settings
