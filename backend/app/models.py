"""Pydantic data models shared across REST APIs, WebSocket events, and session storage.

All persisted credit facts and Q&A records follow canonical English schemas
regardless of whether the live Personal Discussion is conducted in English
(`en-in`) or Hindi (`hi-in`).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

LanguageCode = Literal["en-in", "hi-in"]
RecordingStatus = Literal["disabled", "waiting_for_streams", "recording", "compositing", "ready", "skipped", "error"]
SessionStatus = Literal["created", "active", "completed", "ended"]


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# REST Request / Response Schemas
# ---------------------------------------------------------------------------


class CreateSessionRequest(BaseModel):
    """Payload sent by PreCallSetup to create a new Personal Discussion session."""

    language: LanguageCode = Field(default="en-in", description="Initial spoken language (`en-in` or `hi-in`).")
    recording_enabled: bool = Field(default=True, description="Whether side-by-side recording is enabled.")
    recording_consent: bool = Field(default=False, description="True only after applicant clicks 'I agree' on consent modal.")
    applicant_name: Optional[str] = Field(default=None, description="Applicant display name (defaults to active persona context).")
    application_id: Optional[str] = Field(default=None, description="Loan application reference ID (defaults to active persona context).")


class TokenModalityBreakdown(BaseModel):
    """Cumulative token counts broken down by input/output modality."""

    text: int = 0
    audio: int = 0
    video: int = 0
    other: int = 0


class TokenUsageSnapshot(BaseModel):
    """Cumulative Gemini Live token usage and estimated USD/INR cost."""

    input_tokens: TokenModalityBreakdown = Field(default_factory=TokenModalityBreakdown)
    cached_tokens: TokenModalityBreakdown = Field(default_factory=TokenModalityBreakdown)
    output_tokens: TokenModalityBreakdown = Field(default_factory=TokenModalityBreakdown)
    thought_tokens: int = 0
    tool_use_input_tokens: int = 0
    total_input_tokens: int = 0
    total_cached_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    estimated_cost_inr: float = 0.0
    usd_to_inr_rate: float = 95.0


class TranscriptEntry(BaseModel):
    """Single timestamped speaker utterance stored in `transcript.json`."""

    id: str
    speaker: Literal["agent", "applicant", "system"]
    text: str
    language: LanguageCode = "en-in"
    timestamp_iso: str = Field(default_factory=utc_now_iso)
    offset_seconds: float = 0.0
    question_number: Optional[int] = None


class QAAnswerRecord(BaseModel):
    """Canonical English Q&A fact captured for one Personal Discussion question."""

    question_number: int = Field(..., ge=1)
    question_key: str
    question_label: str
    category: str
    raw_answer: str
    canonical_english_answer: str
    normalized_value: Optional[Any] = None
    spoken_language: LanguageCode = "en-in"
    confidence: str = "high"
    timestamp_iso: str = Field(default_factory=utc_now_iso)
    offset_seconds: float = 0.0
    revision_count: int = 1
    is_revised: bool = False
    previous_answers: List[str] = Field(default_factory=list)


class RiskFlagRecord(BaseModel):
    """Underwriting risk flag raised by deterministic financial or bureau engines."""

    code: str
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    note: str
    question_number: Optional[int] = None
    timestamp_iso: str = Field(default_factory=utc_now_iso)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class FinancialValidationResult(BaseModel):
    """Output of the deterministic Q11-Q15 Financial Consistency Math Engine."""

    billing_multiplier: int = 1
    primary_volume: float = 0.0
    unit_fee_inr: float = 0.0
    primary_volume_label: str = ""
    unit_fee_label: str = ""
    staff_count: int = 0
    stated_gross_monthly_inr: float = 0.0
    stated_net_monthly_inr: float = 0.0
    derived_primary_revenue_inr: float = 0.0
    ancillary_receipts_inr: float = 0.0
    institutional_retainer_inr: float = 0.0
    computed_gross_monthly_inr: float = 0.0
    gross_variance_pct: float = 0.0
    gross_within_tolerance: bool = True
    estimated_staff_wages_inr: float = 0.0
    estimated_premises_and_ops_inr: float = 0.0
    total_calculated_overhead_inr: float = 0.0
    derived_net_monthly_inr: float = 0.0
    net_variance_pct: float = 0.0
    net_within_tolerance: bool = True
    operating_margin_pct: float = 0.0
    overall_consistent: bool = True
    summary: str = ""


class SessionMetadata(BaseModel):
    """Top-level session metadata persisted in `metadata.json`."""

    session_id: str
    application_id: str = ""
    applicant_name: str = ""
    status: SessionStatus = "created"
    initial_language: LanguageCode = "en-in"
    current_language: LanguageCode = "en-in"
    fact_persistence_language: str = "English"
    recording_enabled: bool = True
    recording_consent: bool = False
    recording_status: RecordingStatus = "disabled"
    recording_skip_reason: Optional[str] = None
    has_video: bool = False
    created_at: str = Field(default_factory=utc_now_iso)
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    duration_seconds: float = 0.0
    questions_answered: int = 0
    total_questions: int = 18
    risk_flag_count: int = 0
    token_usage: TokenUsageSnapshot = Field(default_factory=TokenUsageSnapshot)


class CreditFactsPackage(BaseModel):
    """Canonical English credit underwriting payload persisted in `credit_facts.json`."""

    session_id: str
    application_id: str
    applicant_name: str
    fact_persistence_language: str = "English"
    selected_language: LanguageCode = "en-in"
    facility_parameters: Dict[str, Any] = Field(default_factory=dict)
    professional_parameters: Dict[str, Any] = Field(default_factory=dict)
    operational_parameters: Dict[str, Any] = Field(default_factory=dict)
    financial_parameters: Dict[str, Any] = Field(default_factory=dict)
    debt_and_banking: Dict[str, Any] = Field(default_factory=dict)
    family_parameters: Dict[str, Any] = Field(default_factory=dict)
    financial_validation: Optional[FinancialValidationResult] = None
    risk_flags: List[RiskFlagRecord] = Field(default_factory=list)
    post_call_checklist: List[str] = Field(default_factory=list)
    updated_at: str = Field(default_factory=utc_now_iso)


class SessionDetailResponse(BaseModel):
    """Full discussion package returned by `GET /api/sessions/{session_id}`."""

    metadata: SessionMetadata
    qa_answers: List[QAAnswerRecord]
    transcript: List[TranscriptEntry]
    credit_facts: CreditFactsPackage
    video_url: Optional[str] = None
