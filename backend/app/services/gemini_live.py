"""Vertex AI Gemini 3.8 Live Avatar session builder & tool declaration registry.

Directly uses the official `google-genai` Python SDK (`genai.Client(vertexai=True, ...)`)
with zero Google ADK dependencies.

CRITICAL GUARDRAILS (`GEMINI.md`):
- NEVER set `behavior` (e.g., `types.Behavior.NON_BLOCKING`) on `types.FunctionDeclaration`
  when targeting Vertex AI (`vertexai=True`). `google-genai`'s `_FunctionDeclaration_to_vertex`
  raises `ValueError` if `behavior` is not `None`.
- NEVER set legacy/unsupported parameters like `enable_affective_dialog` or `proactivity`.
- Always verify constructed `types.LiveConnectConfig` against
  `google.genai._live_converters._LiveConnectParameters_to_vertex` in unit tests.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

from app.config import Settings
from app.services.prompt_loader import PersonaContext

logger = logging.getLogger(__name__)

# Baseline Indian banking & lending vocabulary merged with the active persona's
# domain-specific `speech_vocabulary` from `borrower_context.txt`.
BASE_FINANCIAL_VOCABULARY: List[str] = [
    "My Finance",
    "EMI",
    "Crore",
    "Lakh",
    "NOC",
    "CIBIL",
    "Current Account",
    "INR",
]


def _merge_speech_vocabulary(persona_context: Optional[PersonaContext]) -> List[str]:
    """Combine base financial terms with persona-specific vocabulary, preserving order."""
    merged: List[str] = []
    seen: set[str] = set()
    extras = persona_context.speech_vocabulary if persona_context is not None else []
    for term in (*BASE_FINANCIAL_VOCABULARY, *extras):
        cleaned = term.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            merged.append(cleaned)
    return merged


def build_tool_declarations(
    vertexai: bool = True,
    persona_context: Optional[PersonaContext] = None,
) -> List[types.Tool]:
    """Construct the 4 deterministic underwriting tool declarations for Gemini Live.

    Args:
        vertexai: When True (production Vertex AI), `behavior` MUST remain unset
            (`None`) per `GEMINI.md` Guardrail #1. Only AI Studio (`vertexai=False`)
            accepts `behavior=types.Behavior.NON_BLOCKING`.
        persona_context: Optional active `PersonaContext` used to enrich tool
            parameter descriptions with the active persona's terminology.

    Returns:
        A single-element list containing `types.Tool(function_declarations=[...])`.
    """
    extra_kwargs: Dict[str, Any] = {}
    if not vertexai:
        # Only attach NON_BLOCKING when explicitly targeting AI Studio (`vertexai=False`).
        extra_kwargs["behavior"] = types.Behavior.NON_BLOCKING

    total_q = len(persona_context.questions) if persona_context and persona_context.questions else 18
    vol_label = (
        persona_context.financial_baseline.primary_volume_label
        if persona_context is not None
        else "Primary Business Volume"
    )
    fee_label = (
        persona_context.financial_baseline.unit_fee_label
        if persona_context is not None
        else "Average Unit Fee"
    )
    gross_tol = (
        persona_context.financial_baseline.gross_tolerance_pct
        if persona_context is not None
        else 15.0
    )
    net_tol = (
        persona_context.financial_baseline.net_tolerance_pct
        if persona_context is not None
        else 10.0
    )
    unlisted_desc = (
        persona_context.bureau_hook.unlisted_facility_description
        if persona_context is not None
        else "any unlisted credit bureau facility"
    )
    unlisted_emi = (
        persona_context.bureau_hook.unlisted_facility_emi_inr
        if persona_context is not None
        else 0.0
    )
    unlisted_emi_hint = (
        f" (approx. Rs {unlisted_emi:,.0f}/month {unlisted_desc})"
        if unlisted_emi > 0
        else f" ({unlisted_desc})"
    )

    declarations = [
        types.FunctionDeclaration(
            name="record_interview_answer",
            description=(
                f"Persist or update the applicant's verified answer for one of the {total_q} Personal Discussion "
                f"questions (Q01-Q{total_q:02d}). Supports both initial answers and applicant corrections/re-answers "
                "to earlier questions (set is_correction=true when revising an earlier answer). "
                "Returns `resume_question_number` indicating which unanswered question to continue from next. "
                "ALWAYS pass canonical English values regardless of whether the applicant spoke in Hindi, "
                "Hinglish, or English."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "question_number": types.Schema(
                        type=types.Type.INTEGER,
                        description=f"Question number from 1 to {total_q}.",
                    ),
                    "raw_answer": types.Schema(
                        type=types.Type.STRING,
                        description="Applicant's answer as spoken (verbatim or concise paraphrase).",
                    ),
                    "canonical_english_answer": types.Schema(
                        type=types.Type.STRING,
                        description="Clean canonical English representation of the verified answer.",
                    ),
                    "normalized_numeric_value": types.Schema(
                        type=types.Type.NUMBER,
                        description=(
                            "Optional numeric value in INR or count/year (e.g., 20000000 for Rs 2 Cr, "
                            "850000 for Rs 8.5 Lakh, 2008 for registration year)."
                        ),
                    ),
                    "spoken_language": types.Schema(
                        type=types.Type.STRING,
                        description="Language spoken by the applicant for this answer: 'en-in' or 'hi-in'.",
                    ),
                    "confidence": types.Schema(
                        type=types.Type.STRING,
                        description="Extraction confidence: 'high', 'medium', or 'low'.",
                    ),
                    "is_correction": types.Schema(
                        type=types.Type.BOOLEAN,
                        description=(
                            "Set to true when the applicant requested to correct or re-answer "
                            "a previously answered question."
                        ),
                    ),
                },
                required=["question_number", "raw_answer", "canonical_english_answer"],
            ),
            **extra_kwargs,
        ),
        types.FunctionDeclaration(
            name="validate_financial_consistency",
            description=(
                "Run the deterministic Q11-Q15 cash-flow math engine after Q15 (Net Monthly Income) "
                f"is answered. Checks {vol_label} revenue + ancillary receipts + institutional retainer "
                f"against stated Gross (Q14) within +/-{gross_tol:.0f}%, and Gross minus operating overheads "
                f"against stated Net (Q15) within +/-{net_tol:.0f}%."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "primary_volume": types.Schema(
                        type=types.Type.NUMBER,
                        description=f"{vol_label} numeric count from Q11.",
                    ),
                    "unit_fee_inr": types.Schema(
                        type=types.Type.NUMBER,
                        description=f"{fee_label} in INR from Q12.",
                    ),
                    "staff_count": types.Schema(
                        type=types.Type.INTEGER,
                        description="Total professional and administrative staff headcount from Q13.",
                    ),
                    "stated_gross_monthly_inr": types.Schema(
                        type=types.Type.NUMBER,
                        description="Stated gross monthly practice/business income in INR (Q14).",
                    ),
                    "stated_net_monthly_inr": types.Schema(
                        type=types.Type.NUMBER,
                        description="Stated net monthly income after operating overheads in INR (Q15).",
                    ),
                },
                required=[
                    "primary_volume",
                    "unit_fee_inr",
                    "staff_count",
                    "stated_gross_monthly_inr",
                    "stated_net_monthly_inr",
                ],
            ),
            **extra_kwargs,
        ),
        types.FunctionDeclaration(
            name="check_bureau_debt_obligations",
            description=(
                "Compare the applicant's Q16 spoken monthly EMI declaration against pre-loaded "
                f"credit bureau hooks (including {unlisted_desc}). "
                "Call immediately after Q16 is answered, and call a second time with "
                "`probe_resolution` after probing if `action == 'PROBE_REQUIRED'`."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "declared_monthly_emi_inr": types.Schema(
                        type=types.Type.NUMBER,
                        description="Monthly EMI obligations declared by the applicant in INR.",
                    ),
                    "unlisted_facility_mentioned": types.Schema(
                        type=types.Type.BOOLEAN,
                        description=(
                            f"True if the applicant proactively mentioned the unlisted facility{unlisted_emi_hint}."
                        ),
                    ),
                    "probe_resolution": types.Schema(
                        type=types.Type.STRING,
                        description=(
                            "Set ONLY on the follow-up call after probing: "
                            "'acknowledged' if the applicant confirmed the active unlisted facility, or "
                            "'disputed_settled' if the applicant stated the facility is closed/settled/disputed."
                        ),
                    ),
                    "applicant_explanation": types.Schema(
                        type=types.Type.STRING,
                        description="Canonical English summary of the applicant's explanation.",
                    ),
                },
                required=["declared_monthly_emi_inr"],
            ),
            **extra_kwargs,
        ),
        types.FunctionDeclaration(
            name="complete_interview_session",
            description=(
                f"Mark the {total_q}-question Personal Discussion interview as complete after Q{total_q:02d} has been "
                "answered, recorded, and the closing remark has been delivered."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "closing_summary": types.Schema(
                        type=types.Type.STRING,
                        description="Brief canonical English underwriting summary of the completed discussion.",
                    ),
                },
                required=["closing_summary"],
            ),
            **extra_kwargs,
        ),
    ]

    return [types.Tool(function_declarations=declarations)]


def _build_input_transcription_config(
    persona_context: Optional[PersonaContext] = None,
) -> types.AudioTranscriptionConfig:
    """Build `AudioTranscriptionConfig` with custom vocabulary if supported by installed SDK."""
    fields = getattr(types.AudioTranscriptionConfig, "model_fields", {})
    if "custom_vocabulary" in fields:
        return types.AudioTranscriptionConfig(
            custom_vocabulary=_merge_speech_vocabulary(persona_context)
        )
    logger.debug(
        "Installed google-genai AudioTranscriptionConfig does not expose custom_vocabulary; "
        "falling back to default AudioTranscriptionConfig()."
    )
    return types.AudioTranscriptionConfig()


# Supported UI language codes mapped to canonical BCP-47 locale tags expected by SpeechConfig.
LANGUAGE_TO_BCP47: Dict[str, str] = {
    "en-in": "en-IN",
    "en_in": "en-IN",
    "en": "en-IN",
    "hi-in": "hi-IN",
    "hi_in": "hi-IN",
    "hi": "hi-IN",
}


def normalize_bcp47_language(language: str | None) -> str:
    """Map internal language code (`en-in` / `hi-in`) to BCP-47 (`en-IN` / `hi-IN`)."""
    key = (language or "en-in").strip().lower()
    return LANGUAGE_TO_BCP47.get(key, "en-IN")


def build_live_connect_config(
    settings: Settings,
    system_instruction: str,
    language: str = "en-in",
    vertexai: bool = True,
    persona_context: Optional[PersonaContext] = None,
) -> types.LiveConnectConfig:
    """Build the production `types.LiveConnectConfig` for Gemini 3.8 Live Avatar.

    Configures:
    - `response_modalities=["VIDEO"]` (Gemini 3.8 Live Avatar delivers lip-synced video + audio)
    - `avatar_config=types.AvatarConfig(avatar_name=settings.avatar_name)` (when exposed by SDK)
    - `speech_config` with prebuilt voice (`settings.voice_name`) AND `language_code`
      (`en-IN` or `hi-IN`) so the avatar speaks with an Indian accent instead of US English
    - `context_window_compression` (sliding window) + `session_resumption` for uninterrupted
      audio+video sessions beyond the 2-minute uncompressed window
    - `input_audio_transcription` and `output_audio_transcription` for live captions & archival
    - 4 deterministic underwriting tools (strictly without `behavior` on Vertex AI)
    """
    bcp47_lang = normalize_bcp47_language(language)

    config_kwargs: Dict[str, Any] = {
        "response_modalities": ["VIDEO"],
        "system_instruction": types.Content(
            role="system",
            parts=[types.Part(text=system_instruction)],
        ),
        "speech_config": types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.voice_name
                )
            ),
            language_code=bcp47_lang,
        ),
        "input_audio_transcription": _build_input_transcription_config(persona_context),
        "output_audio_transcription": types.AudioTranscriptionConfig(),
        "context_window_compression": types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow(),
        ),
        "session_resumption": types.SessionResumptionConfig(),
        "tools": build_tool_declarations(
            vertexai=vertexai,
            persona_context=persona_context,
        ),
    }

    # Attach AvatarConfig if supported by the installed google-genai SDK version.
    live_fields = getattr(types.LiveConnectConfig, "model_fields", {})
    if hasattr(types, "AvatarConfig") and "avatar_config" in live_fields:
        config_kwargs["avatar_config"] = types.AvatarConfig(
            avatar_name=settings.avatar_name
        )
    else:
        logger.warning(
            "types.AvatarConfig is not present in installed google-genai SDK; "
            "avatar_config omitted from LiveConnectConfig."
        )

    config = types.LiveConnectConfig(**config_kwargs)
    logger.info(
        "Constructed LiveConnectConfig (model=%s, avatar=%s, voice=%s, lang=%s, context=%s, vertexai=%s)",
        settings.gemini_model,
        settings.avatar_name,
        settings.voice_name,
        bcp47_lang,
        persona_context.context_name if persona_context is not None else "default",
        vertexai,
    )
    return config


def create_vertex_genai_client(settings: Settings) -> genai.Client:
    """Create a Vertex AI `google-genai` client targeting `v1beta1` in `asia-south1`.

    IMPORTANT: Vertex AI's BidiGenerateContent WebSocket endpoint uses `v1beta1`
    (or `v1`), NEVER `v1beta` (which is AI Studio only and causes HTTP 404 on
    `{location}-aiplatform.googleapis.com`).

    Raises:
        RuntimeError: If `GCP_PROJECT_ID` could not be resolved from env, ADC, or gcloud.
    """
    project_id = settings.resolve_project_id()
    if not project_id:
        raise RuntimeError(
            "GCP_PROJECT_ID is not configured and could not be auto-detected from ADC or gcloud. "
            "Set GCP_PROJECT_ID in backend/.env."
        )

    logger.info(
        "Creating google-genai Vertex AI client (project=%s, location=%s, api_version=v1beta1)",
        project_id,
        settings.gcp_location,
    )
    return genai.Client(
        vertexai=True,
        project=project_id,
        location=settings.gcp_location,
        http_options={"api_version": "v1beta1"},
    )
