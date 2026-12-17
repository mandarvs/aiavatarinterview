"""REST API endpoints for Personal Discussion session management & video playback.

Endpoints:
- `GET  /api/health`: Liveness check + Vertex AI project/location status
- `GET  /api/config`: Frontend bootstrap configuration (master 18 questions, languages, USD/INR rate)
- `POST /api/sessions`: Create a new Personal Discussion session
- `GET  /api/sessions`: List all past & active Personal Discussion sessions (newest first)
- `GET  /api/sessions/{session_id}`: Full discussion package (metadata, Q&As, transcript, credit facts)
- `GET  /api/sessions/{session_id}/video`: HTTP 206 Partial Content Range streaming for HTML5 video seek
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.config import get_settings
from app.models import (
    CreateSessionRequest,
    SessionDetailResponse,
    SessionMetadata,
)
from app.services.prompt_loader import PersonaContext, PromptLoader
from app.services.session_store import SessionStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["sessions"])

# 64 KB chunk size for smooth HTTP 206 Range video streaming.
VIDEO_STREAM_CHUNK_SIZE = 64 * 1024
RANGE_HEADER_RE = re.compile(r"bytes=(\d*)-(\d*)")


def _get_store() -> SessionStore:
    """Return a SessionStore bound to the configured sessions directory."""
    return SessionStore(get_settings().sessions_path)


def _load_active_persona_context() -> PersonaContext:
    """Load and parse the active persona context from `settings.prompts_path`."""
    settings = get_settings()
    loader = PromptLoader(settings.prompts_path)
    return loader.persona_context


@router.get("/health")
async def health_check() -> Dict[str, Any]:
    """Return backend liveness, active persona context, and Vertex AI target metadata."""
    settings = get_settings()
    project_id = settings.resolve_project_id()
    ctx = _load_active_persona_context()
    return {
        "status": "ok",
        "service": "myf-pd-avatar-backend",
        "brand_name": settings.brand_name,
        "prompt_context_dir": settings.prompt_context_dir,
        "context_profile": ctx.context_name,
        "gcp_project_configured": bool(project_id),
        "gcp_location": settings.gcp_location,
        "gemini_model": settings.gemini_model,
    }


@router.get("/config")
async def get_public_config() -> Dict[str, Any]:
    """Return non-sensitive configuration needed by the React frontend."""
    settings = get_settings()
    ctx = _load_active_persona_context()
    return {
        "brand_name": settings.brand_name,
        "loan_product_title": ctx.loan_product_title,
        "context_profile": ctx.context_name,
        "default_language": "en-in",
        "supported_languages": [
            {"code": "en-in", "label": "English", "native_label": "English"},
            {"code": "hi-in", "label": "Hindi", "native_label": "हिन्दी"},
        ],
        "total_questions": len(ctx.questions),
        "questions": [q.model_dump() for q in ctx.questions],
        "categories": [c.model_dump() for c in ctx.categories],
        "usd_to_inr_rate": settings.usd_to_inr_rate,
        "applicant_defaults": {
            "applicant_name": ctx.applicant_name,
            "application_id": ctx.application_id,
        },
    }


@router.post("/sessions", response_model=SessionMetadata)
async def create_session(payload: CreateSessionRequest) -> SessionMetadata:
    """Create and persist a new Personal Discussion session.

    Enforces recording consent on the backend as well as the frontend consent
    modal: if recording is enabled without explicit applicant consent ('I agree'),
    reject the request with HTTP 400 so the session does not begin.
    """
    if payload.recording_enabled and not payload.recording_consent:
        logger.warning(
            "REST POST /api/sessions rejected: recording_enabled=True without recording_consent"
        )
        raise HTTPException(
            status_code=400,
            detail="Recording consent ('I agree') is required before starting a recorded session.",
        )
    ctx = _load_active_persona_context()
    store = _get_store()
    metadata = store.create_session(
        payload,
        default_applicant_name=ctx.applicant_name,
        default_application_id=ctx.application_id,
        total_questions=len(ctx.questions),
    )
    logger.info("REST POST /api/sessions -> created %s", metadata.session_id)
    return metadata


@router.get("/sessions", response_model=List[SessionMetadata])
async def list_sessions() -> List[SessionMetadata]:
    """List all persisted Personal Discussion sessions sorted newest-first."""
    store = _get_store()
    sessions = store.list_sessions()
    logger.debug("REST GET /api/sessions -> %d sessions", len(sessions))
    return sessions


@router.get("/sessions/{session_id}", response_model=SessionDetailResponse)
async def get_session_detail(session_id: str) -> SessionDetailResponse:
    """Retrieve the complete Personal Discussion package for a session."""
    store = _get_store()
    detail = store.get_session_detail(session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
    return detail


def _iter_file_range(path: Path, start: int, end: int) -> Iterator[bytes]:
    """Yield chunks from `path` covering inclusive byte range `[start, end]`."""
    remaining = end - start + 1
    with open(path, "rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(VIDEO_STREAM_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.get("/sessions/{session_id}/video")
async def stream_session_video(session_id: str, request: Request) -> StreamingResponse:
    """Stream the composited side-by-side MP4 with full HTTP 206 Byte-Range support.

    HTTP 206 Range support is required so HTML5 `<video>` elements can scrub and
    seek directly to clickable transcript timestamps on the Past Discussions page.
    """
    store = _get_store()
    if not store.exists(session_id):
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")

    vpath = store.video_path(session_id)
    if not vpath.exists() or vpath.stat().st_size == 0:
        raise HTTPException(
            status_code=404,
            detail=f"Recording video for session '{session_id}' is not available.",
        )

    file_size = vpath.stat().st_size
    range_header: Optional[str] = request.headers.get("range")

    if range_header:
        match = RANGE_HEADER_RE.match(range_header.strip())
        if not match:
            raise HTTPException(status_code=416, detail="Invalid Range header.")

        start_str, end_str = match.groups()
        if start_str == "" and end_str == "":
            raise HTTPException(status_code=416, detail="Empty Range header.")

        if start_str == "":
            # Suffix byte range: `bytes=-500`
            suffix_len = int(end_str)
            start = max(0, file_size - suffix_len)
            end = file_size - 1
        else:
            start = int(start_str)
            end = int(end_str) if end_str else file_size - 1

        if start >= file_size or end < start:
            raise HTTPException(
                status_code=416,
                detail="Requested range not satisfiable.",
                headers={"Content-Range": f"bytes */{file_size}"},
            )

        end = min(end, file_size - 1)
        content_length = end - start + 1
        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Cache-Control": "no-cache",
        }
        return StreamingResponse(
            _iter_file_range(vpath, start, end),
            status_code=206,
            media_type="video/mp4",
            headers=headers,
        )

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(file_size),
        "Cache-Control": "no-cache",
    }
    return StreamingResponse(
        _iter_file_range(vpath, 0, file_size - 1),
        status_code=200,
        media_type="video/mp4",
        headers=headers,
    )
