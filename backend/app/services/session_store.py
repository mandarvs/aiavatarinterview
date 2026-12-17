"""File-backed session persistence for Personal Discussion packages.

Stores each session under `backend/data/sessions/{session_id}/`:
- `metadata.json`: Session lifecycle status, language, recording status, token usage
- `transcript.json`: Timestamped speaker utterances (for clickable video seeking)
- `qa_answers.json`: Canonical English Q&A records for Q01-Q18
- `credit_facts.json`: Underwriting JSON payload (facility, professional, financial, debt, flags)
- `recording.mp4`: Side-by-side composited recording (created asynchronously by @backend-video)

Writes use atomic temp-file replacement (`*.tmp` -> `os.replace`) to prevent
corrupted JSON files if the server restarts mid-write.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import get_settings
from app.models import (
    CreateSessionRequest,
    CreditFactsPackage,
    FinancialValidationResult,
    LanguageCode,
    QAAnswerRecord,
    RecordingStatus,
    RiskFlagRecord,
    SessionDetailResponse,
    SessionMetadata,
    SessionStatus,
    TokenUsageSnapshot,
    TranscriptEntry,
    utc_now_iso,
)

logger = logging.getLogger(__name__)


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON atomically using a unique sibling temporary file and `os.replace`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        for attempt in range(5):
            try:
                os.replace(tmp_path, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _read_json(path: Path, default: Any) -> Any:
    """Safely read JSON from disk, returning `default` if the file does not exist."""
    if not path.exists():
        return default
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


class SessionStore:
    """Thread-safe local disk repository for Personal Discussion sessions."""

    def __init__(self, sessions_root: Path) -> None:
        self.sessions_root = sessions_root
        self.sessions_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def session_dir(self, session_id: str) -> Path:
        """Return directory path for a given session ID (sanitized against traversal)."""
        safe_id = Path(session_id).name
        return self.sessions_root / safe_id

    def video_path(self, session_id: str) -> Path:
        """Return canonical MP4 path for a session's side-by-side recording."""
        return self.session_dir(session_id) / "recording.mp4"

    def exists(self, session_id: str) -> bool:
        """Check whether a session exists on disk."""
        return (self.session_dir(session_id) / "metadata.json").exists()

    def create_session(
        self,
        req: CreateSessionRequest,
        default_applicant_name: str = "",
        default_application_id: str = "",
        total_questions: int = 18,
    ) -> SessionMetadata:
        """Initialize a new Personal Discussion session directory and JSON files."""
        now_str = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        short_hex = uuid.uuid4().hex[:5].upper()
        session_id = f"MYF-PD-{now_str}-{short_hex}"

        applicant_name = (req.applicant_name or "").strip() or default_applicant_name
        application_id = (req.application_id or "").strip() or default_application_id

        # Enforce consent gate: recording is only active if enabled AND consented.
        effective_recording = bool(req.recording_enabled and req.recording_consent)
        initial_rec_status: RecordingStatus = (
            "waiting_for_streams" if effective_recording else "disabled"
        )

        metadata = SessionMetadata(
            session_id=session_id,
            application_id=application_id,
            applicant_name=applicant_name,
            status="created",
            initial_language=req.language,
            current_language=req.language,
            recording_enabled=effective_recording,
            recording_consent=req.recording_consent,
            recording_status=initial_rec_status,
            total_questions=int(total_questions),
        )

        credit_facts = CreditFactsPackage(
            session_id=session_id,
            application_id=application_id,
            applicant_name=applicant_name,
            selected_language=req.language,
        )

        with self._lock:
            sdir = self.session_dir(session_id)
            sdir.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(sdir / "metadata.json", metadata.model_dump())
            _atomic_write_json(sdir / "transcript.json", [])
            _atomic_write_json(sdir / "qa_answers.json", [])
            _atomic_write_json(sdir / "credit_facts.json", credit_facts.model_dump())

        logger.info(
            "Created session %s (lang=%s, recording_enabled=%s, consent=%s)",
            session_id,
            req.language,
            effective_recording,
            req.recording_consent,
        )
        return metadata

    def get_metadata(self, session_id: str) -> Optional[SessionMetadata]:
        """Load `metadata.json` for a session, refreshing `has_video` from disk."""
        with self._lock:
            path = self.session_dir(session_id) / "metadata.json"
            raw = _read_json(path, None)
            if raw is None:
                return None
            meta = SessionMetadata.model_validate(raw)
            vpath = self.video_path(session_id)
            meta.has_video = vpath.exists() and vpath.stat().st_size > 0
            # Always reconcile token cost against official Vertex AI Model Garden rates
            from app.services.token_tracker import recompute_token_usage_snapshot

            meta.token_usage = recompute_token_usage_snapshot(
                meta.token_usage,
                usd_to_inr_rate=get_settings().usd_to_inr_rate,
            )
            return meta

    def update_metadata(self, session_id: str, **updates: Any) -> Optional[SessionMetadata]:
        """Apply partial field updates to `metadata.json` atomically."""
        with self._lock:
            meta = self.get_metadata(session_id)
            if meta is None:
                return None
            data = meta.model_dump()
            data.update(updates)
            updated = SessionMetadata.model_validate(data)
            _atomic_write_json(self.session_dir(session_id) / "metadata.json", updated.model_dump())
            return updated

    def set_status(self, session_id: str, status: SessionStatus) -> Optional[SessionMetadata]:
        """Update session lifecycle status and timestamps (`started_at`/`ended_at`)."""
        updates: Dict[str, Any] = {"status": status}
        now_iso = utc_now_iso()
        meta = self.get_metadata(session_id)
        if meta is None:
            return None
        if status == "active" and not meta.started_at:
            updates["started_at"] = now_iso
        if status in ("completed", "ended"):
            updates["ended_at"] = now_iso
            if meta.started_at:
                try:
                    t0 = datetime.fromisoformat(meta.started_at)
                    t1 = datetime.fromisoformat(now_iso)
                    updates["duration_seconds"] = round(max(0.0, (t1 - t0).total_seconds()), 1)
                except ValueError:
                    pass
        return self.update_metadata(session_id, **updates)

    def set_recording_status(
        self,
        session_id: str,
        status: RecordingStatus,
        skip_reason: Optional[str] = None,
    ) -> Optional[SessionMetadata]:
        """Persist recording lifecycle transitions (`recording`, `compositing`, `ready`, `skipped`)."""
        vpath = self.video_path(session_id)
        has_video = vpath.exists() and vpath.stat().st_size > 0
        logger.info(
            "Session %s recording_status -> %s (has_video=%s, reason=%s)",
            session_id,
            status,
            has_video,
            skip_reason,
        )
        return self.update_metadata(
            session_id,
            recording_status=status,
            recording_skip_reason=skip_reason,
            has_video=has_video,
        )

    def set_language(self, session_id: str, language: LanguageCode) -> Optional[SessionMetadata]:
        """Persist dynamic mid-session language switch."""
        with self._lock:
            meta = self.update_metadata(session_id, current_language=language)
            facts = self.get_credit_facts(session_id)
            if facts is not None:
                facts.selected_language = language
                facts.updated_at = utc_now_iso()
                _atomic_write_json(
                    self.session_dir(session_id) / "credit_facts.json",
                    facts.model_dump(),
                )
            return meta

    def update_token_usage(self, session_id: str, snapshot: TokenUsageSnapshot) -> Optional[SessionMetadata]:
        """Persist latest cumulative token usage snapshot to `metadata.json`."""
        return self.update_metadata(session_id, token_usage=snapshot.model_dump())

    def append_transcript(self, session_id: str, entry: TranscriptEntry) -> TranscriptEntry:
        """Append a single timestamped utterance to `transcript.json`."""
        with self._lock:
            path = self.session_dir(session_id) / "transcript.json"
            entries = _read_json(path, [])
            entries.append(entry.model_dump())
            _atomic_write_json(path, entries)
            return entry

    def get_transcript(self, session_id: str) -> List[TranscriptEntry]:
        """Return all transcript entries for a session."""
        with self._lock:
            raw = _read_json(self.session_dir(session_id) / "transcript.json", [])
            return [TranscriptEntry.model_validate(item) for item in raw]

    def upsert_qa_answer(self, session_id: str, answer: QAAnswerRecord) -> QAAnswerRecord:
        """Insert or update a canonical English Q&A answer (keyed by `question_number`).

        When an existing question is re-answered / corrected, preserves the prior
        canonical English answers in `previous_answers`, increments `revision_count`,
        and marks `is_revised=True` for underwriting auditability.
        """
        with self._lock:
            path = self.session_dir(session_id) / "qa_answers.json"
            raw_list = _read_json(path, [])
            records = [QAAnswerRecord.model_validate(r) for r in raw_list]

            # Replace existing entry for the same question number (re-answer / probe update).
            replaced = False
            prior_text: Optional[str] = None
            saved_record = answer
            for idx, existing in enumerate(records):
                if existing.question_number == answer.question_number:
                    prior_text = existing.canonical_english_answer
                    history = list(existing.previous_answers)
                    if prior_text and (not history or history[-1] != prior_text):
                        history.append(prior_text)
                    saved_record = answer.model_copy(
                        update={
                            "revision_count": existing.revision_count + 1,
                            "is_revised": True,
                            "previous_answers": history,
                        }
                    )
                    records[idx] = saved_record
                    replaced = True
                    break
            if not replaced:
                records.append(saved_record)

            records.sort(key=lambda r: r.question_number)
            _atomic_write_json(path, [r.model_dump() for r in records])

            # Sync structured facts into `credit_facts.json` and question count into `metadata.json`.
            self._sync_answer_into_credit_facts(session_id, saved_record)
            self.update_metadata(session_id, questions_answered=len(records))
            if replaced:
                logger.info(
                    "Session %s REVISED Q%02d (%s, rev=%d): '%s' -> '%s'",
                    session_id,
                    saved_record.question_number,
                    saved_record.question_key,
                    saved_record.revision_count,
                    (prior_text or "")[:60],
                    saved_record.canonical_english_answer[:80],
                )
            else:
                logger.info(
                    "Session %s saved Q%02d (%s): %s",
                    session_id,
                    saved_record.question_number,
                    saved_record.question_key,
                    saved_record.canonical_english_answer[:80],
                )
            return saved_record

    def get_next_unanswered_question(self, session_id: str, total_questions: int = 18) -> Optional[int]:
        """Return the lowest unanswered question number (1..total_questions), or None if all answered.

        Used after an applicant re-answers an earlier question (e.g., revising Q02 while at Q09)
        so the avatar deterministically resumes from where it left off (Q09) instead of re-asking Q03.
        """
        answered = {r.question_number for r in self.get_qa_answers(session_id)}
        for qnum in range(1, total_questions + 1):
            if qnum not in answered:
                return qnum
        return None

    def get_qa_answers(self, session_id: str) -> List[QAAnswerRecord]:
        """Return all captured Q&A answers sorted by question number."""
        with self._lock:
            raw = _read_json(self.session_dir(session_id) / "qa_answers.json", [])
            return [QAAnswerRecord.model_validate(item) for item in raw]

    def get_credit_facts(self, session_id: str) -> Optional[CreditFactsPackage]:
        """Load `credit_facts.json` for a session."""
        with self._lock:
            raw = _read_json(self.session_dir(session_id) / "credit_facts.json", None)
            if raw is None:
                return None
            return CreditFactsPackage.model_validate(raw)

    def _sync_answer_into_credit_facts(self, session_id: str, answer: QAAnswerRecord) -> None:
        """Map canonical Q01-Q18 answers into grouped underwriting sections."""
        facts = self.get_credit_facts(session_id)
        if facts is None:
            return

        val = answer.normalized_value if answer.normalized_value is not None else answer.canonical_english_answer
        qnum = answer.question_number
        qkey = answer.question_key

        if qnum in (1, 2):
            facts.facility_parameters[qkey] = val
        elif qnum in (3, 4, 5, 6, 7, 8, 9, 10):
            facts.professional_parameters[qkey] = val
        elif qnum in (11, 12, 13):
            facts.operational_parameters[qkey] = val
        elif qnum in (14, 15):
            facts.financial_parameters[qkey] = val
        elif qnum in (16, 17):
            facts.debt_and_banking[qkey] = val
        elif qnum == 18:
            facts.family_parameters[qkey] = val

        facts.updated_at = utc_now_iso()
        _atomic_write_json(self.session_dir(session_id) / "credit_facts.json", facts.model_dump())

    def save_financial_validation(
        self,
        session_id: str,
        validation: FinancialValidationResult,
    ) -> None:
        """Persist Q11-Q15 mathematical validation output into `credit_facts.json`."""
        with self._lock:
            facts = self.get_credit_facts(session_id)
            if facts is None:
                return
            facts.financial_validation = validation
            facts.financial_parameters["computed_gross_monthly_inr"] = validation.computed_gross_monthly_inr
            facts.financial_parameters["total_calculated_overhead_inr"] = validation.total_calculated_overhead_inr
            facts.financial_parameters["derived_net_monthly_inr"] = validation.derived_net_monthly_inr
            facts.financial_parameters["operating_margin_pct"] = validation.operating_margin_pct
            facts.updated_at = utc_now_iso()
            _atomic_write_json(self.session_dir(session_id) / "credit_facts.json", facts.model_dump())

    def update_debt_facts(self, session_id: str, debt_payload: Dict[str, Any]) -> None:
        """Persist structured debt probe findings into `credit_facts.json`."""
        with self._lock:
            facts = self.get_credit_facts(session_id)
            if facts is None:
                return
            for key in (
                "declared_primary_emi_inr",
                "probed_unlisted_facility_emi_inr",
                "total_effective_monthly_debt_inr",
                "resolution",
            ):
                if key in debt_payload:
                    facts.debt_and_banking[key] = debt_payload[key]
            facts.updated_at = utc_now_iso()
            _atomic_write_json(self.session_dir(session_id) / "credit_facts.json", facts.model_dump())

    def add_risk_flags(
        self,
        session_id: str,
        flags: List[RiskFlagRecord],
        checklist_items: Optional[List[str]] = None,
    ) -> None:
        """Append risk flags and optional post-call checklist items to `credit_facts.json`."""
        if not flags and not checklist_items:
            return
        with self._lock:
            facts = self.get_credit_facts(session_id)
            if facts is None:
                return
            existing_codes = {f.code for f in facts.risk_flags}
            for flag in flags:
                # Deduplicate identical flag codes while preserving latest metadata.
                if flag.code in existing_codes:
                    facts.risk_flags = [f for f in facts.risk_flags if f.code != flag.code]
                facts.risk_flags.append(flag)
                existing_codes.add(flag.code)

            if checklist_items:
                for item in checklist_items:
                    if item not in facts.post_call_checklist:
                        facts.post_call_checklist.append(item)

            facts.updated_at = utc_now_iso()
            _atomic_write_json(self.session_dir(session_id) / "credit_facts.json", facts.model_dump())
            self.update_metadata(session_id, risk_flag_count=len(facts.risk_flags))

    def list_sessions(self) -> List[SessionMetadata]:
        """Return all stored sessions sorted newest-first."""
        with self._lock:
            results: List[SessionMetadata] = []
            if not self.sessions_root.exists():
                return results
            for child in self.sessions_root.iterdir():
                if not child.is_dir():
                    continue
                meta = self.get_metadata(child.name)
                if meta is not None:
                    results.append(meta)
            results.sort(key=lambda m: m.created_at, reverse=True)
            return results

    def get_session_detail(self, session_id: str) -> Optional[SessionDetailResponse]:
        """Return full discussion package (metadata, Q&As, transcript, credit facts, video URL)."""
        with self._lock:
            meta = self.get_metadata(session_id)
            if meta is None:
                return None
            qa = self.get_qa_answers(session_id)
            transcript = self.get_transcript(session_id)
            facts = self.get_credit_facts(session_id) or CreditFactsPackage(
                session_id=meta.session_id,
                application_id=meta.application_id,
                applicant_name=meta.applicant_name,
                selected_language=meta.current_language,
            )
            video_url = f"/api/sessions/{session_id}/video" if meta.has_video else None
            return SessionDetailResponse(
                metadata=meta,
                qa_answers=qa,
                transcript=transcript,
                credit_facts=facts,
                video_url=video_url,
            )


def build_qa_record(
    question_number: int,
    raw_answer: str,
    canonical_english_answer: str,
    normalized_value: Optional[Any],
    spoken_language: LanguageCode,
    offset_seconds: float,
    confidence: str = "high",
    question_by_number: Optional[Dict[int, Any]] = None,
) -> QAAnswerRecord:
    """Helper to construct a validated `QAAnswerRecord` using active persona metadata."""
    qnum = int(question_number)
    qmeta = (question_by_number or {}).get(qnum)
    if qmeta is None:
        qkey = f"question_{qnum}"
        qlabel = f"Question {qnum}"
        qcategory = "General"
    elif isinstance(qmeta, dict):
        qkey = str(qmeta.get("key") or f"question_{qnum}")
        qlabel = str(qmeta.get("label") or f"Question {qnum}")
        qcategory = str(qmeta.get("category") or "General")
    else:
        qkey = str(getattr(qmeta, "key", None) or f"question_{qnum}")
        qlabel = str(getattr(qmeta, "label", None) or f"Question {qnum}")
        qcategory = str(getattr(qmeta, "category", None) or "General")

    return QAAnswerRecord(
        question_number=qnum,
        question_key=qkey,
        question_label=qlabel,
        category=qcategory,
        raw_answer=raw_answer,
        canonical_english_answer=canonical_english_answer,
        normalized_value=normalized_value,
        spoken_language=spoken_language,
        confidence=confidence,
        offset_seconds=round(max(0.0, offset_seconds), 2),
    )
