"""FastAPI application entrypoint for My Finance AI Avatar PD Platform.

Startup lifecycle (`lifespan`):
1. Initializes native Python logging (console + rotating `backend/logs/backend.log`).
2. Ensures persistent session & temporary recording directories exist.
3. Preloads and validates all startup prompt text files from the active persona folder.
4. Registers CORS middleware, REST API router (`/api/*`), and WebSocket routers
   (`/ws/interview/{session_id}`, `/ws/recording/{session_id}`).
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.logging_config import configure_logging
from app.routes.interview_ws import router as ws_router
from app.routes.sessions_api import router as sessions_router
from app.services.prompt_loader import PromptLoader

# Configure logging early so module-level startup messages are captured.
_settings = get_settings()
configure_logging(log_dir=_settings.log_path, level_name=_settings.log_level)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Validate startup dependencies and directories before serving traffic."""
    settings = get_settings()
    settings.sessions_path.mkdir(parents=True, exist_ok=True)
    settings.temp_recording_path.mkdir(parents=True, exist_ok=True)

    # Preload startup prompt files from the active persona folder so any missing
    # file or malformed metadata fails fast at boot instead of mid-call.
    prompt_loader = PromptLoader(settings.prompts_path)
    loaded = prompt_loader.load_all()
    ctx = prompt_loader.persona_context
    app.state.prompt_loader = prompt_loader

    logger.info(
        "%s PD Backend ready | project=%s | location=%s | model=%s | context=%s (%s, %d questions) | prompts=%d",
        settings.brand_name,
        settings.resolve_project_id() or "(unset)",
        settings.gcp_location,
        settings.gemini_model,
        settings.prompt_context_dir,
        ctx.context_name,
        len(ctx.questions),
        len(loaded),
    )
    yield
    logger.info("%s PD Backend shutting down.", settings.brand_name)


app = FastAPI(
    title="My Finance AI Avatar Personal Discussion Backend",
    description="Real-time Vertex AI Gemini 3.8 Live Avatar backend with bilingual credit evaluation & side-by-side recording.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sessions_router)
app.include_router(ws_router)
