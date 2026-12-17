"""WebSocket endpoints for real-time Gemini 3.8 Live Avatar interviews and recording.

Routes:
1. `/ws/interview/{session_id}`:
   - Bidirectional bridge between the browser SPA and Vertex AI Gemini 3.8 Live.
   - Browser -> Backend:
     - Binary frames: 16 kHz 16-bit LE mono PCM microphone audio
     - JSON frames: `video_frame` (1 FPS JPEG), `applicant_video_ready`,
       `switch_language`, `repeat_question`, `end_session`, `ping`
   - Backend -> Browser:
     - `session_ready`, `agent_media` (`mime_type`, base64 `data`), `agent_interrupted`,
       `agent_turn_complete`, `transcript`, `qa_update`, `risk_flag`,
       `financial_validation`, `token_usage`, `recording_status`,
       `session_complete`, `pong`, `error`
2. `/ws/recording/{session_id}`:
   - Dedicated binary ingestion channel receiving 400 kbps applicant WebM chunks
     from the browser's `MediaRecorder` ONLY after the backend's dual-stream gate
     emits `recording_status: "recording"`.

CRITICAL GUARDRAIL (`GEMINI.md` #3):
- Every `send_json` / `receive` call is guarded by:
  `websocket.client_state == WebSocketState.CONNECTED and websocket.application_state == WebSocketState.CONNECTED`
- Every WebSocket handler catches `(WebSocketDisconnect, WebSocketDisconnected)` together
  so abrupt disconnects never fall through to generic `Exception` handlers.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from google.genai import types
from starlette.websockets import WebSocketDisconnected, WebSocketState

from app.config import get_settings
from app.models import LanguageCode, RecordingStatus, TranscriptEntry
from app.services.credit_engines import (
    run_bureau_debt_engine,
    run_financial_consistency_engine,
)
from app.services.gemini_live import (
    build_live_connect_config,
    create_vertex_genai_client,
)
from app.services.prompt_loader import PromptLoader
from app.services.session_store import SessionStore, build_qa_record
from app.services.stream_buffer import SessionStreamBuffer
from app.services.token_tracker import TokenUsageTracker
from app.services.video_compositor import composite_session_recording

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])

# Active per-session stream buffers shared between `/ws/interview/{session_id}`
# and `/ws/recording/{session_id}` so both sockets write to the same temp folder.
_ACTIVE_STREAM_BUFFERS: Dict[str, SessionStreamBuffer] = {}
# Keep references to background compositing tasks so Python GC never collects them.
_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()


def _is_ws_connected(websocket: WebSocket) -> bool:
    """Return True only when both client and application WebSocket states are CONNECTED."""
    return (
        websocket.client_state == WebSocketState.CONNECTED
        and websocket.application_state == WebSocketState.CONNECTED
    )


async def _safe_send_json(websocket: WebSocket, payload: Dict[str, Any]) -> bool:
    """Safely send a JSON message over WebSocket, suppressing disconnect races cleanly."""
    if not _is_ws_connected(websocket):
        return False
    try:
        await websocket.send_json(payload)
        return True
    except (WebSocketDisconnect, WebSocketDisconnected, RuntimeError) as exc:
        logger.debug("WebSocket send_json skipped after disconnect: %s", exc)
        return False


def _schedule_compositing(
    session_id: str,
    store: SessionStore,
    stream_buffer: SessionStreamBuffer,
    brand_name: str = "My Finance",
) -> None:
    """Close the stream buffer and kick off async post-call MP4 compositing."""
    manifest = stream_buffer.close()
    output_mp4 = store.video_path(session_id)

    if not manifest.dual_stream_active:
        reason = manifest.skip_reason or "Dual video streams were not both active."
        store.set_recording_status(session_id, "skipped", skip_reason=reason)
        logger.info("Session %s recording skipped: %s", session_id, reason)
        return

    store.set_recording_status(session_id, "compositing")

    def _on_status_change(status: str, reason: Optional[str] = None) -> None:
        normalized = "compositing" if status == "processing" else status
        mapped: RecordingStatus = (
            normalized
            if normalized in ("disabled", "waiting_for_streams", "recording", "compositing", "ready", "skipped", "error")
            else "error"
        )
        store.set_recording_status(session_id, mapped, skip_reason=reason)

    async def _run_composite() -> None:
        try:
            result = await composite_session_recording(
                manifest=manifest,
                output_mp4_path=output_mp4,
                on_status_change=_on_status_change,
                brand_name=brand_name,
            )
            logger.info("Session %s compositing finished: %s", session_id, result)
        except Exception as exc:
            logger.exception("Session %s compositing failed: %s", session_id, exc)
            store.set_recording_status(session_id, "error", skip_reason=str(exc))

    task = asyncio.create_task(_run_composite(), name=f"composite-{session_id}")
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


@router.websocket("/ws/recording/{session_id}")
async def recording_ws_endpoint(websocket: WebSocket, session_id: str) -> None:
    """Receive 400 kbps applicant MediaRecorder WebM chunks and buffer to disk."""
    await websocket.accept()
    logger.info("Recording WS connected for session %s", session_id)

    try:
        while _is_ws_connected(websocket):
            message = await websocket.receive()
            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                break

            buf = _ACTIVE_STREAM_BUFFERS.get(session_id)
            if message.get("bytes") is not None:
                chunk = message["bytes"]
                if buf is not None and chunk:
                    buf.append_applicant_webm(chunk)
            elif message.get("text") is not None:
                try:
                    data = json.loads(message["text"])
                except json.JSONDecodeError:
                    continue
                if data.get("type") == "recording_stop":
                    logger.info("Recording WS received recording_stop for session %s", session_id)
                    break
    except (WebSocketDisconnect, WebSocketDisconnected):
        logger.info("Recording WS disconnected for session %s", session_id)
    except Exception as exc:
        logger.exception("Unexpected error in recording WS for session %s: %s", session_id, exc)
    finally:
        if _is_ws_connected(websocket):
            try:
                await websocket.close()
            except Exception:
                pass


@router.websocket("/ws/interview/{session_id}")
async def interview_ws_endpoint(websocket: WebSocket, session_id: str) -> None:
    """Primary bidirectional WebSocket bridging the browser SPA and Gemini 3.8 Live."""
    await websocket.accept()
    settings = get_settings()
    store = SessionStore(settings.sessions_path)

    metadata = store.get_metadata(session_id)
    if metadata is None:
        await _safe_send_json(
            websocket,
            {"type": "error", "message": f"Session '{session_id}' does not exist."},
        )
        if _is_ws_connected(websocket):
            await websocket.close(code=4404)
        return

    store.set_status(session_id, "active")
    session_start_mono = time.monotonic()
    active_language: LanguageCode = metadata.current_language
    current_question_num = max(1, metadata.questions_answered + 1)

    token_tracker = TokenUsageTracker(usd_to_inr_rate=settings.usd_to_inr_rate)
    stream_buffer = SessionStreamBuffer(
        session_id=session_id,
        temp_root=settings.temp_recording_path,
        recording_enabled=metadata.recording_enabled,
    )
    _ACTIVE_STREAM_BUFFERS[session_id] = stream_buffer

    recording_started_notified = False
    session_completed_flag = False
    stop_event = asyncio.Event()

    # Load active persona prompts and build the Vertex AI Gemini 3.8 Live client before
    # registering session handlers so all tools and directives use the active PersonaContext.
    try:
        prompt_loader = PromptLoader(settings.prompts_path)
        prompt_loader.load_all()
        ctx = prompt_loader.persona_context
        question_by_number = ctx.question_by_number
        total_questions = max(1, len(ctx.questions))
        system_instruction = prompt_loader.build_system_instruction(initial_language=active_language)
        live_config = build_live_connect_config(
            settings=settings,
            system_instruction=system_instruction,
            language=active_language,
            vertexai=True,
            persona_context=ctx,
        )
        client = create_vertex_genai_client(settings)
    except Exception as exc:
        logger.exception("Failed to initialize Gemini Live client for session %s: %s", session_id, exc)
        await _safe_send_json(
            websocket,
            {"type": "error", "message": f"Gemini Live initialization failed: {exc}"},
        )
        if _is_ws_connected(websocket):
            await websocket.close(code=1011)
        _ACTIVE_STREAM_BUFFERS.pop(session_id, None)
        return

    async def _try_activate_dual_stream_recording() -> None:
        """Start recording and notify frontend ONLY once both video streams are live."""
        nonlocal recording_started_notified
        if recording_started_notified or not metadata.recording_enabled:
            return
        if stream_buffer.is_dual_stream_ready() and stream_buffer.start_recording():
            recording_started_notified = True
            store.set_recording_status(session_id, "recording")
            await _safe_send_json(
                websocket,
                {
                    "type": "recording_status",
                    "status": "recording",
                    "message": "Dual-stream recording active.",
                },
            )
            logger.info("Session %s dual-stream recording gate OPENED", session_id)

    async def _persist_and_emit_transcript(speaker: str, text: str) -> None:
        """Save a non-empty transcript line to `transcript.json` and stream to CaptionBar."""
        cleaned = (text or "").strip()
        if not cleaned:
            return
        offset_sec = round(max(0.0, time.monotonic() - session_start_mono), 2)
        entry = TranscriptEntry(
            id=uuid.uuid4().hex[:10],
            speaker=speaker,  # type: ignore[arg-type]
            text=cleaned,
            language=active_language,
            offset_seconds=offset_sec,
            question_number=min(total_questions, current_question_num),
        )
        store.append_transcript(session_id, entry)
        await _safe_send_json(
            websocket,
            {
                "type": "transcript",
                "entry": entry.model_dump(),
            },
        )

    async def _execute_tool_call(fc: Any) -> types.FunctionResponse:
        """Execute one Gemini Live tool call deterministically and return FunctionResponse."""
        nonlocal current_question_num, session_completed_flag
        name = getattr(fc, "name", "") or ""
        call_id = getattr(fc, "id", None)
        args: Dict[str, Any] = dict(getattr(fc, "args", None) or {})
        offset_sec = round(max(0.0, time.monotonic() - session_start_mono), 2)

        logger.info("Session %s executing tool=%s id=%s args=%s", session_id, name, call_id, args)

        try:
            if name == "record_interview_answer":
                qnum = int(args.get("question_number", current_question_num))
                qnum = max(1, min(total_questions, qnum))
                raw_ans = str(args.get("raw_answer", "")).strip()
                canonical_ans = str(args.get("canonical_english_answer", raw_ans)).strip()
                norm_val = args.get("normalized_numeric_value")
                spoken_lang: LanguageCode = (
                    "hi-in" if str(args.get("spoken_language", active_language)) == "hi-in" else "en-in"
                )
                confidence = str(args.get("confidence", "high"))

                record = build_qa_record(
                    question_number=qnum,
                    raw_answer=raw_ans,
                    canonical_english_answer=canonical_ans,
                    normalized_value=norm_val,
                    spoken_language=spoken_lang,
                    offset_seconds=offset_sec,
                    confidence=confidence,
                    question_by_number=question_by_number,
                )
                saved_record = store.upsert_qa_answer(session_id, record)
                all_answers = store.get_qa_answers(session_id)
                answered_nums = {a.question_number for a in all_answers}
                resume_qnum = store.get_next_unanswered_question(
                    session_id, total_questions=total_questions
                )
                current_question_num = resume_qnum if resume_qnum is not None else total_questions

                resume_meta = question_by_number.get(resume_qnum) if resume_qnum is not None else None
                resume_label = resume_meta.label if resume_meta else None

                # Flag re-validation if applicant revised financials (after Q15) or Q16 debt.
                re_validation_required = False
                re_validation_note = ""
                if saved_record.is_revised:
                    if qnum in (11, 12, 13, 14, 15) and 15 in answered_nums:
                        re_validation_required = True
                        re_validation_note = (
                            " Financial parameter revised after Q15; please re-run "
                            "`validate_financial_consistency` with the updated Q11-Q15 figures."
                        )
                    elif qnum == 16:
                        re_validation_required = True
                        re_validation_note = (
                            " Debt obligations revised; please re-run "
                            "`check_bureau_debt_obligations` with the updated monthly EMI."
                        )

                await _safe_send_json(
                    websocket,
                    {
                        "type": "qa_update",
                        "qa": saved_record.model_dump(),
                        "was_revision": saved_record.is_revised,
                        "questions_answered": len(all_answers),
                        "total_questions": total_questions,
                        "resume_question_number": resume_qnum,
                    },
                )

                if saved_record.is_revised:
                    if resume_qnum is not None:
                        guidance = (
                            f"Updated canonical English answer for Q{qnum:02d} ({saved_record.question_label}, "
                            f"revision #{saved_record.revision_count}).{re_validation_note} "
                            f"Now resume the interview from Q{resume_qnum:02d} ({resume_label}) "
                            "without repeating already-answered questions."
                        )
                    else:
                        guidance = (
                            f"Updated canonical English answer for Q{qnum:02d} ({saved_record.question_label}, "
                            f"revision #{saved_record.revision_count}).{re_validation_note} "
                            f"All {total_questions} questions are now answered; ask if the applicant wishes to revise "
                            "anything else before concluding and calling `complete_interview_session`."
                        )
                else:
                    if resume_qnum is not None:
                        guidance = (
                            f"Recorded canonical English answer for Q{qnum:02d}. "
                            f"Proceed to Q{resume_qnum:02d} ({resume_label})."
                        )
                    else:
                        guidance = (
                            f"Recorded canonical English answer for Q{qnum:02d}. "
                            f"All {total_questions} questions are now answered."
                        )

                response_payload = {
                    "status": "ok",
                    "retryable": False,
                    "question_number": qnum,
                    "was_revision": saved_record.is_revised,
                    "revision_count": saved_record.revision_count,
                    "next_question_number": resume_qnum,
                    "resume_question_number": resume_qnum,
                    "resume_question_label": resume_label,
                    "re_validation_required": re_validation_required,
                    "questions_answered": len(all_answers),
                    "message": guidance,
                }

            elif name == "validate_financial_consistency":
                validation, flags = run_financial_consistency_engine(
                    primary_volume=float(args.get("primary_volume", 0)),
                    unit_fee_inr=float(args.get("unit_fee_inr", 0)),
                    staff_count=int(args.get("staff_count", 0)),
                    stated_gross_monthly_inr=float(args.get("stated_gross_monthly_inr", 0)),
                    stated_net_monthly_inr=float(args.get("stated_net_monthly_inr", 0)),
                    baseline=ctx.financial_baseline,
                )
                store.save_financial_validation(session_id, validation)
                if flags:
                    store.add_risk_flags(session_id, flags)

                await _safe_send_json(
                    websocket,
                    {
                        "type": "financial_validation",
                        "validation": validation.model_dump(),
                    },
                )
                for flag in flags:
                    await _safe_send_json(
                        websocket,
                        {"type": "risk_flag", "flag": flag.model_dump()},
                    )

                response_payload = {
                    "status": "ok",
                    "retryable": False,
                    "overall_consistent": validation.overall_consistent,
                    "computed_gross_monthly_inr": validation.computed_gross_monthly_inr,
                    "gross_variance_pct": validation.gross_variance_pct,
                    "derived_net_monthly_inr": validation.derived_net_monthly_inr,
                    "net_variance_pct": validation.net_variance_pct,
                    "message": validation.summary,
                }

            elif name == "check_bureau_debt_obligations":
                debt_payload, flags, checklist = run_bureau_debt_engine(
                    declared_monthly_emi_inr=float(args.get("declared_monthly_emi_inr", 0)),
                    bureau_hook=ctx.bureau_hook,
                    unlisted_facility_mentioned=bool(args.get("unlisted_facility_mentioned", False)),
                    probe_resolution=args.get("probe_resolution"),
                    applicant_explanation=str(args.get("applicant_explanation", "")),
                )
                store.update_debt_facts(session_id, debt_payload)
                if flags or checklist:
                    store.add_risk_flags(session_id, flags, checklist_items=checklist)
                for flag in flags:
                    await _safe_send_json(
                        websocket,
                        {"type": "risk_flag", "flag": flag.model_dump()},
                    )
                response_payload = debt_payload

            elif name == "complete_interview_session":
                closing_summary = str(args.get("closing_summary", "Personal Discussion completed."))
                session_completed_flag = True
                store.set_status(session_id, "completed")
                qa_count = len(store.get_qa_answers(session_id))
                await _safe_send_json(
                    websocket,
                    {
                        "type": "session_complete",
                        "session_id": session_id,
                        "summary": closing_summary,
                        "questions_answered": qa_count,
                        "total_questions": total_questions,
                        "recording_status": store.get_metadata(session_id).recording_status
                        if store.get_metadata(session_id)
                        else "disabled",
                    },
                )
                response_payload = {
                    "status": "ok",
                    "retryable": False,
                    "message": "Interview session marked complete and archived.",
                }

            else:
                response_payload = {
                    "status": "error",
                    "retryable": False,
                    "message": f"Unknown tool '{name}'.",
                }

        except Exception as exc:
            logger.exception("Tool '%s' failed in session %s: %s", name, session_id, exc)
            response_payload = {
                "status": "error",
                "retryable": True,
                "message": f"Tool execution error: {exc}",
            }

        return types.FunctionResponse(
            id=call_id,
            name=name,
            response=response_payload,
        )

    try:
        async with client.aio.live.connect(
            model=settings.gemini_model,
            config=live_config,
        ) as live_session:
            logger.info("Session %s connected to Vertex AI %s", session_id, settings.gemini_model)

            await _safe_send_json(
                websocket,
                {
                    "type": "session_ready",
                    "session_id": session_id,
                    "language": active_language,
                    "recording_enabled": metadata.recording_enabled,
                    "recording_status": metadata.recording_status,
                },
            )

            # Kick off the avatar's opening greeting & Question 01 immediately.
            first_q = question_by_number.get(1)
            first_label = first_q.label if first_q else "Loan Amount"
            applicant_display = metadata.applicant_name or ctx.applicant_name
            active_salutation = (
                ctx.applicant_salutation_hi
                if active_language == "hi-in"
                else ctx.applicant_salutation_en
            )
            opening_trigger = (
                f"The applicant {applicant_display} has joined the Personal Discussion video room. "
                f"Greet {active_salutation} warmly in "
                f"{'Hindi (hi-in)' if active_language == 'hi-in' else 'formal Indian English (en-in)'} "
                f"and ask Question 01 ({first_label})."
            )
            await live_session.send_client_content(
                turns=types.Content(
                    role="user",
                    parts=[types.Part(text=opening_trigger)],
                ),
                turn_complete=True,
            )

            async def _browser_to_gemini() -> None:
                """Forward applicant microphone PCM, webcam JPEGs, and control events to Gemini."""
                nonlocal active_language
                audio_chunks_forwarded = 0
                try:
                    while not stop_event.is_set() and _is_ws_connected(websocket):
                        message = await websocket.receive()
                        if message.get("type") == "websocket.disconnect":
                            stop_event.set()
                            break

                        # Binary frame = 16 kHz 16-bit LE mono PCM audio from AudioWorklet.
                        raw_bytes = message.get("bytes")
                        if raw_bytes is not None:
                            if raw_bytes:
                                await live_session.send_realtime_input(
                                    audio=types.Blob(
                                        data=raw_bytes,
                                        mime_type="audio/pcm;rate=16000",
                                    )
                                )
                                audio_chunks_forwarded += 1
                                if audio_chunks_forwarded == 1:
                                    logger.info(
                                        "Session %s forwarding applicant 16kHz PCM mic audio to Gemini (first chunk=%d bytes)",
                                        session_id,
                                        len(raw_bytes),
                                    )
                            continue

                        # Text frame = JSON control or 1 FPS webcam JPEG.
                        raw_text = message.get("text")
                        if not raw_text:
                            continue
                        try:
                            data = json.loads(raw_text)
                        except json.JSONDecodeError:
                            continue

                        msg_type = data.get("type")
                        if msg_type == "ping":
                            await _safe_send_json(
                                websocket,
                                {"type": "pong", "ts": data.get("ts")},
                            )
                        elif msg_type == "video_frame":
                            b64_img = data.get("data", "")
                            if b64_img:
                                # Strip optional data-URI prefix if sent by canvas.toDataURL().
                                if "," in b64_img:
                                    b64_img = b64_img.split(",", 1)[1]
                                try:
                                    jpeg_bytes = base64.b64decode(b64_img)
                                    await live_session.send_realtime_input(
                                        video=types.Blob(
                                            data=jpeg_bytes,
                                            mime_type="image/jpeg",
                                        )
                                    )
                                except Exception as img_exc:
                                    logger.debug("Skipped malformed video_frame: %s", img_exc)
                        elif msg_type == "applicant_video_ready":
                            ready = bool(data.get("ready", False))
                            stream_buffer.mark_applicant_video_connected(ready)
                            await _try_activate_dual_stream_recording()
                        elif msg_type == "switch_language":
                            new_lang: LanguageCode = (
                                "hi-in" if data.get("language") == "hi-in" else "en-in"
                            )
                            active_language = new_lang
                            store.set_language(session_id, new_lang)
                            directive = (
                                "[SYSTEM INSTRUCTION] The applicant switched the interview language to "
                                f"{'Hindi (hi-in)' if new_lang == 'hi-in' else 'English (en-in)'}. "
                                "Immediately continue the current question in this language without restarting, "
                                "while keeping all tool call values in canonical English."
                            )
                            await live_session.send_client_content(
                                turns=types.Content(
                                    role="user",
                                    parts=[types.Part(text=directive)],
                                ),
                                turn_complete=True,
                            )
                            logger.info("Session %s switched language to %s", session_id, new_lang)
                        elif msg_type == "repeat_question":
                            directive = (
                                "[SYSTEM INSTRUCTION] The applicant clicked 'Repeat Question'. "
                                f"Politely repeat the current question in "
                                f"{'Hindi' if active_language == 'hi-in' else 'English'}."
                            )
                            await live_session.send_client_content(
                                turns=types.Content(
                                    role="user",
                                    parts=[types.Part(text=directive)],
                                ),
                                turn_complete=True,
                            )
                        elif msg_type == "resume_session":
                            resume_qnum = store.get_next_unanswered_question(
                                session_id, total_questions=total_questions
                            )
                            resume_meta = (
                                question_by_number.get(resume_qnum)
                                if resume_qnum is not None
                                else None
                            )
                            resume_label = resume_meta.label if resume_meta else None
                            if active_language == "hi-in":
                                if resume_qnum is not None:
                                    directive = (
                                        "[SYSTEM INSTRUCTION] The applicant paused briefly and decided to stay "
                                        "and continue the Personal Discussion. Speak warmly in Hindi starting with "
                                        f"'चलिए जारी रखते हैं, {ctx.applicant_salutation_hi}।' "
                                        f"(or 'आइए आगे बढ़ते हैं, {ctx.applicant_salutation_hi}।') "
                                        f"and immediately continue with Question {resume_qnum:02d} ({resume_label}) in Hindi."
                                    )
                                else:
                                    directive = (
                                        "[SYSTEM INSTRUCTION] The applicant decided to stay in the Personal Discussion. "
                                        f"Speak warmly in Hindi starting with 'चलिए जारी रखते हैं, {ctx.applicant_salutation_hi}।' "
                                        f"and ask if they would like to review or update any of their {total_questions} answers."
                                    )
                            else:
                                if resume_qnum is not None:
                                    directive = (
                                        "[SYSTEM INSTRUCTION] The applicant paused briefly and decided to stay "
                                        "and continue the Personal Discussion. Speak warmly in formal Indian English "
                                        f"starting with 'Let's continue, {ctx.applicant_salutation_en}.' "
                                        f"and immediately continue with Question {resume_qnum:02d} ({resume_label})."
                                    )
                                else:
                                    directive = (
                                        "[SYSTEM INSTRUCTION] The applicant decided to stay in the Personal Discussion. "
                                        "Speak warmly in formal Indian English starting with "
                                        f"'Let's continue, {ctx.applicant_salutation_en}.' "
                                        f"and ask if they would like to review or update any of their {total_questions} answers."
                                    )
                            await live_session.send_client_content(
                                turns=types.Content(
                                    role="user",
                                    parts=[types.Part(text=directive)],
                                ),
                                turn_complete=True,
                            )
                            logger.info(
                                "Session %s resumed by applicant (lang=%s, resume_qnum=%s)",
                                session_id,
                                active_language,
                                resume_qnum,
                            )
                        elif msg_type == "end_session":
                            logger.info("Session %s received end_session from browser", session_id)
                            stop_event.set()
                            break
                except (WebSocketDisconnect, WebSocketDisconnected):
                    logger.info("Interview WS disconnected by client for session %s", session_id)
                    stop_event.set()
                except Exception as exc:
                    logger.exception("Browser->Gemini loop error in session %s: %s", session_id, exc)
                    stop_event.set()

            async def _gemini_to_browser() -> None:
                """Stream Gemini Live Avatar video/audio, transcriptions, tool calls, and token usage.

                IMPORTANT: `google-genai`'s `live_session.receive()` async generator yields
                events for a single model turn and stops when `turn_complete=True` arrives.
                We MUST wrap it in `while not stop_event.is_set()` so the session remains
                open across all 18 interview questions and follow-up probes.
                """
                agent_transcript_parts: list[str] = []
                applicant_transcript_parts: list[str] = []

                try:
                    while not stop_event.is_set() and _is_ws_connected(websocket):
                        got_any_msg = False
                        async for server_msg in live_session.receive():
                            got_any_msg = True
                            if stop_event.is_set() or not _is_ws_connected(websocket):
                                break

                            # 1. Token usage telemetry
                            usage_meta = getattr(server_msg, "usage_metadata", None)
                            if usage_meta is not None:
                                snap = token_tracker.record_usage_metadata(usage_meta)
                                store.update_token_usage(session_id, snap)
                                await _safe_send_json(
                                    websocket,
                                    {
                                        "type": "token_usage",
                                        "usage": snap.model_dump(),
                                    },
                                )

                            # 2. Server content (media chunks, barge-in interruption, transcriptions)
                            server_content = getattr(server_msg, "server_content", None)
                            if server_content is not None:
                                if getattr(server_content, "interrupted", False):
                                    await _safe_send_json(websocket, {"type": "agent_interrupted"})
                                    if agent_transcript_parts:
                                        await _persist_and_emit_transcript(
                                            "agent", "".join(agent_transcript_parts)
                                        )
                                        agent_transcript_parts.clear()

                                # Input (applicant) speech transcription
                                in_tx = getattr(server_content, "input_transcription", None)
                                if in_tx and getattr(in_tx, "text", None):
                                    applicant_transcript_parts.append(in_tx.text)
                                    if getattr(in_tx, "finished", False):
                                        await _persist_and_emit_transcript(
                                            "applicant", "".join(applicant_transcript_parts)
                                        )
                                        applicant_transcript_parts.clear()

                                # Output (agent) speech transcription
                                out_tx = getattr(server_content, "output_transcription", None)
                                if out_tx and getattr(out_tx, "text", None):
                                    agent_transcript_parts.append(out_tx.text)
                                    if getattr(out_tx, "finished", False):
                                        await _persist_and_emit_transcript(
                                            "agent", "".join(agent_transcript_parts)
                                        )
                                        agent_transcript_parts.clear()

                                # Model turn media (video/mp4 avatar segments + audio/pcm 24kHz)
                                model_turn = getattr(server_content, "model_turn", None)
                                if model_turn and getattr(model_turn, "parts", None):
                                    # Flush any pending applicant speech once the agent starts replying.
                                    if applicant_transcript_parts:
                                        await _persist_and_emit_transcript(
                                            "applicant", "".join(applicant_transcript_parts)
                                        )
                                        applicant_transcript_parts.clear()

                                    for part in model_turn.parts:
                                        inline_data = getattr(part, "inline_data", None)
                                        if inline_data and getattr(inline_data, "data", None):
                                            mime_type = getattr(inline_data, "mime_type", "") or ""
                                            raw_media: bytes = inline_data.data

                                            # Feed @backend-video's stream buffer
                                            if mime_type.startswith("video/"):
                                                stream_buffer.mark_agent_video_connected()
                                                await _try_activate_dual_stream_recording()
                                                stream_buffer.append_agent_video(raw_media, mime_type)
                                            elif mime_type.startswith("audio/pcm"):
                                                stream_buffer.append_agent_audio_24k(raw_media)

                                            # Forward base64 media chunk to browser AgentVideoStage
                                            await _safe_send_json(
                                                websocket,
                                                {
                                                    "type": "agent_media",
                                                    "mime_type": mime_type,
                                                    "data": base64.b64encode(raw_media).decode("ascii"),
                                                },
                                            )

                                if getattr(server_content, "turn_complete", False):
                                    if applicant_transcript_parts:
                                        await _persist_and_emit_transcript(
                                            "applicant", "".join(applicant_transcript_parts)
                                        )
                                        applicant_transcript_parts.clear()
                                    if agent_transcript_parts:
                                        await _persist_and_emit_transcript(
                                            "agent", "".join(agent_transcript_parts)
                                        )
                                        agent_transcript_parts.clear()
                                    await _safe_send_json(websocket, {"type": "agent_turn_complete"})

                            # 3. Tool calls
                            tool_call = getattr(server_msg, "tool_call", None)
                            if tool_call and getattr(tool_call, "function_calls", None):
                                responses = []
                                for fc in tool_call.function_calls:
                                    fn_resp = await _execute_tool_call(fc)
                                    responses.append(fn_resp)
                                if responses:
                                    await live_session.send_tool_response(
                                        function_responses=responses
                                    )

                        if not got_any_msg:
                            # Upstream Gemini WebSocket closed cleanly with no more turns.
                            logger.info(
                                "Session %s upstream Gemini Live receive stream ended",
                                session_id,
                            )
                            break

                except (WebSocketDisconnect, WebSocketDisconnected):
                    logger.info("Gemini->Browser loop stopped on WS disconnect for %s", session_id)
                    stop_event.set()
                except Exception as exc:
                    logger.exception("Gemini->Browser loop error in session %s: %s", session_id, exc)
                    await _safe_send_json(
                        websocket,
                        {"type": "error", "message": f"Gemini Live stream error: {exc}"},
                    )
                    stop_event.set()

            browser_task = asyncio.create_task(_browser_to_gemini(), name=f"ws-in-{session_id}")
            gemini_task = asyncio.create_task(_gemini_to_browser(), name=f"ws-out-{session_id}")

            done, pending = await asyncio.wait(
                {browser_task, gemini_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            stop_event.set()
            for task in pending:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    except (WebSocketDisconnect, WebSocketDisconnected):
        logger.info("Session %s ended due to client WebSocket disconnect", session_id)
    except Exception as exc:
        logger.exception("Session %s Gemini Live connection error: %s", session_id, exc)
        await _safe_send_json(
            websocket,
            {"type": "error", "message": f"Vertex AI Live connection error: {exc}"},
        )
    finally:
        # Finalize session status if not already marked completed by Q18 tool call.
        if not session_completed_flag:
            store.set_status(session_id, "ended")

        # Detach buffer from active registry and schedule async post-call compositing.
        active_buf = _ACTIVE_STREAM_BUFFERS.pop(session_id, None)
        if active_buf is not None:
            _schedule_compositing(
                session_id,
                store,
                active_buf,
                brand_name=settings.brand_name,
            )

        if _is_ws_connected(websocket):
            try:
                await websocket.close()
            except Exception:
                pass
        logger.info("Session %s WebSocket lifecycle closed cleanly", session_id)
