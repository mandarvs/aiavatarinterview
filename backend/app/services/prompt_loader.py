"""Startup prompt file loader & runtime persona parser for My Finance PD Platform.

Reads all prompt text files from the configured persona folder (for example
`backend/prompts/<persona>/`) and deterministically parses:
- Applicant profile, salutations, loan product title, and custom speech vocabulary
- Financial validation baseline parameters (Q11-Q15 deterministic math engine)
- Credit bureau pre-load hooks and bilingual probe prompts (Q16 discrepancy engine)
- Master question definitions and UI category buckets from `interview_script_18q.txt`

This guarantees a single source of truth inside the `.txt` prompt files with zero
hardcoded persona assumptions in Python source code.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.models import LanguageCode

logger = logging.getLogger(__name__)

# Ordered list of prompt files that compose the full Gemini Live system instruction.
REQUIRED_PROMPT_FILES = (
    "system_persona.txt",
    "interview_script_18q.txt",
    "guardrails.txt",
    "borrower_context.txt",
)

# Matches `- **Key**: Value` or `- **Key:** Value` bullet lines in borrower_context.txt.
_BULLET_KV_RE = re.compile(
    r"^\s*[-*]\s+\*\*(?P<key>[^*:]+?):?\*\*\s*:?\s*(?P<value>.+?)\s*$"
)

# Matches `#### Category 1: Full Name [Short] (Q01 - Q05)` headings in interview_script_18q.txt.
_CATEGORY_HEADER_RE = re.compile(
    r"^#{2,6}\s+Category\s+\d+\s*:\s*(?P<full>.+?)(?:\s*\[(?P<short>[^\]]+)\])?(?:\s*\([^)]*\))?\s*$"
)

# Matches `- **Q01 | Label (`key`)**` items in interview_script_18q.txt.
_QUESTION_ITEM_RE = re.compile(
    r"^\s*[-*]\s+\*\*Q(?P<num>\d+)\s*\|\s*(?P<label>.+?)\s*\(`?(?P<key>[a-zA-Z0-9_]+)`?\)\s*\*\*"
)


# ---------------------------------------------------------------------------
# Typed Runtime Persona Models
# ---------------------------------------------------------------------------


class QuestionDefinition(BaseModel):
    """Single Personal Discussion question parsed from `interview_script_18q.txt`."""

    id: str
    number: int
    key: str
    label: str
    category: str
    category_full: str


class CategoryDefinition(BaseModel):
    """Question category bucket parsed from `interview_script_18q.txt`."""

    key: str
    label: str
    full_label: str
    count: int


class FinancialBaselineConfig(BaseModel):
    """Deterministic Q11-Q15 underwriting math baseline parsed from `borrower_context.txt`."""

    primary_volume_label: str
    unit_fee_label: str
    billing_multiplier: int
    ancillary_receipts_inr: float
    institutional_retainer_inr: float
    avg_staff_wage_inr: float
    fixed_premises_ops_inr: float
    gross_tolerance_pct: float
    net_tolerance_pct: float


class BureauHookConfig(BaseModel):
    """Pre-loaded Q16 credit bureau hook parsed from `borrower_context.txt`."""

    declared_primary_description: str
    declared_primary_emi_inr: float
    unlisted_facility_description: str
    unlisted_facility_emi_inr: float
    probe_prompt_en: str
    probe_prompt_hi: str


class PersonaContext(BaseModel):
    """Complete active persona configuration parsed purely from `.txt` prompt files."""

    context_name: str
    application_id: str
    loan_product_title: str
    applicant_name: str
    applicant_salutation_en: str
    applicant_salutation_hi: str
    speech_vocabulary: List[str] = Field(default_factory=list)
    financial_baseline: FinancialBaselineConfig
    bureau_hook: BureauHookConfig
    questions: List[QuestionDefinition]
    categories: List[CategoryDefinition]

    @property
    def question_by_number(self) -> Dict[int, QuestionDefinition]:
        """Lookup map from 1-based question number to `QuestionDefinition`."""
        return {q.number: q for q in self.questions}


# ---------------------------------------------------------------------------
# Deterministic `.txt` Parsing Helpers
# ---------------------------------------------------------------------------


def _extract_bullet_kv(text: str) -> Dict[str, str]:
    """Extract normalized lowercase key -> stripped value pairs from Markdown bullets."""
    kv: Dict[str, str] = {}
    for line in text.splitlines():
        match = _BULLET_KV_RE.match(line)
        if not match:
            continue
        raw_key = match.group("key").strip().lower()
        raw_val = match.group("value").strip()
        if raw_key and raw_val:
            kv[raw_key] = raw_val
    return kv


def _require_str(kv: Dict[str, str], field_label: str, source_file: Path) -> str:
    """Fetch a required non-empty string field or fail fast with a clear ValueError."""
    val = kv.get(field_label.lower(), "").strip()
    if not val:
        raise ValueError(
            f"Missing required field '- **{field_label}**: ...' in {source_file}"
        )
    # Strip optional matching surrounding quotes.
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        val = val[1:-1].strip()
    return val


def _require_float(kv: Dict[str, str], field_label: str, source_file: Path) -> float:
    """Fetch and parse a required numeric field (handling commas, INR/Rs, and %)."""
    raw = _require_str(kv, field_label, source_file)
    cleaned = re.sub(r"(?i)\b(?:rs\.?|inr)\b|[₹,%_\s]", "", raw)
    try:
        return float(cleaned)
    except ValueError as exc:
        raise ValueError(
            f"Invalid numeric value {raw!r} for field '{field_label}' in {source_file}"
        ) from exc


def _require_int(kv: Dict[str, str], field_label: str, source_file: Path) -> int:
    """Fetch and parse a required integer field."""
    val = _require_float(kv, field_label, source_file)
    if not val.is_integer():
        raise ValueError(
            f"Expected integer value for field '{field_label}' in {source_file}, got {val}"
        )
    return int(val)


def _parse_interview_script(
    script_text: str, source_file: Path
) -> Tuple[List[QuestionDefinition], List[CategoryDefinition]]:
    """Parse ordered categories and question definitions from `interview_script_18q.txt`."""
    questions: List[QuestionDefinition] = []
    category_order: List[str] = []
    category_full_map: Dict[str, str] = {}
    category_counts: Dict[str, int] = {}

    current_short: Optional[str] = None
    current_full: Optional[str] = None
    seen_numbers: set[int] = set()

    for line in script_text.splitlines():
        cat_match = _CATEGORY_HEADER_RE.match(line.strip())
        if cat_match:
            full_label = cat_match.group("full").strip()
            short_label = (cat_match.group("short") or full_label).strip()
            current_short = short_label
            current_full = full_label
            if short_label not in category_counts:
                category_order.append(short_label)
                category_full_map[short_label] = full_label
                category_counts[short_label] = 0
            continue

        q_match = _QUESTION_ITEM_RE.match(line)
        if q_match:
            if not current_short or not current_full:
                raise ValueError(
                    f"Question line appeared before any Category header in {source_file}: {line!r}"
                )
            num = int(q_match.group("num"))
            if num in seen_numbers:
                raise ValueError(
                    f"Duplicate question number Q{num:02d} found in {source_file}"
                )
            seen_numbers.add(num)
            label = q_match.group("label").strip()
            key = q_match.group("key").strip()
            questions.append(
                QuestionDefinition(
                    id=f"Q{num:02d}",
                    number=num,
                    key=key,
                    label=label,
                    category=current_short,
                    category_full=current_full,
                )
            )
            category_counts[current_short] = category_counts.get(current_short, 0) + 1

    if not questions:
        raise ValueError(
            f"No structured questions ('- **Q01 | Label (`key`)**') found in {source_file}"
        )

    questions.sort(key=lambda q: q.number)
    categories = [
        CategoryDefinition(
            key=short,
            label=short,
            full_label=category_full_map[short],
            count=category_counts[short],
        )
        for short in category_order
        if category_counts.get(short, 0) > 0
    ]

    if not categories:
        raise ValueError(f"No structured categories found in {source_file}")

    return questions, categories


def _parse_persona_context(
    prompts_dir: Path,
    borrower_text: str,
    script_text: str,
) -> PersonaContext:
    """Build and validate a complete `PersonaContext` from `.txt` prompt files."""
    borrower_file = prompts_dir / "borrower_context.txt"
    script_file = prompts_dir / "interview_script_18q.txt"

    kv = _extract_bullet_kv(borrower_text)

    application_id = _require_str(kv, "Application ID", borrower_file)
    loan_product_title = _require_str(kv, "Loan Product Title", borrower_file)
    applicant_name = _require_str(kv, "Applicant Name", borrower_file)
    salutation_en = _require_str(kv, "Applicant Salutation EN", borrower_file)
    salutation_hi = _require_str(kv, "Applicant Salutation HI", borrower_file)

    vocab_raw = kv.get("speech vocabulary", "")
    speech_vocabulary = [tok.strip() for tok in vocab_raw.split(",") if tok.strip()]

    financial_baseline = FinancialBaselineConfig(
        primary_volume_label=_require_str(kv, "Primary Volume Label", borrower_file),
        unit_fee_label=_require_str(kv, "Unit Fee Label", borrower_file),
        billing_multiplier=_require_int(kv, "Billing Multiplier", borrower_file),
        ancillary_receipts_inr=_require_float(kv, "Ancillary Monthly Receipts INR", borrower_file),
        institutional_retainer_inr=_require_float(kv, "Institutional Retainer INR", borrower_file),
        avg_staff_wage_inr=_require_float(kv, "Average Staff Monthly Wage INR", borrower_file),
        fixed_premises_ops_inr=_require_float(
            kv, "Fixed Premises and Ops Overhead INR", borrower_file
        ),
        gross_tolerance_pct=_require_float(kv, "Gross Variance Tolerance Pct", borrower_file),
        net_tolerance_pct=_require_float(kv, "Net Variance Tolerance Pct", borrower_file),
    )

    bureau_hook = BureauHookConfig(
        declared_primary_description=_require_str(
            kv, "Declared Primary EMI Description", borrower_file
        ),
        declared_primary_emi_inr=_require_float(kv, "Declared Primary EMI INR", borrower_file),
        unlisted_facility_description=_require_str(
            kv, "Unlisted Facility Description", borrower_file
        ),
        unlisted_facility_emi_inr=_require_float(
            kv, "Unlisted Facility EMI INR", borrower_file
        ),
        probe_prompt_en=_require_str(kv, "Bureau Probe Prompt EN", borrower_file),
        probe_prompt_hi=_require_str(kv, "Bureau Probe Prompt HI", borrower_file),
    )

    questions, categories = _parse_interview_script(script_text, script_file)

    return PersonaContext(
        context_name=prompts_dir.name,
        application_id=application_id,
        loan_product_title=loan_product_title,
        applicant_name=applicant_name,
        applicant_salutation_en=salutation_en,
        applicant_salutation_hi=salutation_hi,
        speech_vocabulary=speech_vocabulary,
        financial_baseline=financial_baseline,
        bureau_hook=bureau_hook,
        questions=questions,
        categories=categories,
    )


class PromptLoader:
    """Loads, validates, and parses persona prompt text files from the active context folder."""

    def __init__(self, prompts_dir: Path) -> None:
        self.prompts_dir = Path(prompts_dir)
        self._sections: Dict[str, str] = {}
        self._persona_context: Optional[PersonaContext] = None

    def load_all(self) -> Dict[str, str]:
        """Read all required `.txt` prompt files from disk and parse `PersonaContext`.

        Raises:
            FileNotFoundError: If the prompt directory or any required prompt file is missing.
            ValueError: If required structured metadata fields or questions are missing/malformed.
        """
        if not self.prompts_dir.exists() or not self.prompts_dir.is_dir():
            logger.error("Prompt context directory not found: %s", self.prompts_dir)
            raise FileNotFoundError(
                f"Prompt context directory not found: {self.prompts_dir}"
            )

        loaded: Dict[str, str] = {}
        for filename in REQUIRED_PROMPT_FILES:
            file_path = self.prompts_dir / filename
            if not file_path.exists():
                logger.error("Required prompt file missing: %s", file_path)
                raise FileNotFoundError(f"Required prompt file not found: {file_path}")

            content = file_path.read_text(encoding="utf-8").strip()
            loaded[filename] = content
            logger.info("Loaded prompt file %s/%s (%d chars)", self.prompts_dir.name, filename, len(content))

        persona_ctx = _parse_persona_context(
            prompts_dir=self.prompts_dir,
            borrower_text=loaded["borrower_context.txt"],
            script_text=loaded["interview_script_18q.txt"],
        )

        self._sections = loaded
        self._persona_context = persona_ctx
        logger.info(
            "Parsed PersonaContext '%s': applicant=%s, product=%s, questions=%d, categories=%d",
            persona_ctx.context_name,
            persona_ctx.applicant_name,
            persona_ctx.loan_product_title,
            len(persona_ctx.questions),
            len(persona_ctx.categories),
        )
        return self._sections

    @property
    def persona_context(self) -> PersonaContext:
        """Return the parsed `PersonaContext`, loading from disk if not yet loaded."""
        if self._persona_context is None:
            self.load_all()
        assert self._persona_context is not None
        return self._persona_context

    def build_system_instruction(self, initial_language: LanguageCode = "en-in") -> str:
        """Assemble the complete system instruction for a Gemini Live session.

        Args:
            initial_language: Active language chosen during pre-call setup
                (`en-in` for English or `hi-in` for Hindi).

        Returns:
            Full system instruction string ready for `types.LiveConnectConfig`.
        """
        if not self._sections or self._persona_context is None:
            self.load_all()

        ctx = self.persona_context
        total_q = len(ctx.questions)

        language_directive = (
            f"ACTIVE SESSION LANGUAGE: Hindi (`hi-in`). "
            f"Greet {ctx.applicant_salutation_hi} and ask Questions 01-{total_q:02d} in polite, "
            f"natural formal Hindi (Devanagari script), while STILL passing canonical English "
            f"values to every tool call."
            if initial_language == "hi-in"
            else (
                f"ACTIVE SESSION LANGUAGE: Indian English (`en-in`). "
                f"Greet {ctx.applicant_salutation_en} and ask Questions 01-{total_q:02d} in formal, "
                f"courteous Indian English, passing canonical English values to every tool call."
            )
        )

        ordered_blocks = [
            self._sections["system_persona.txt"],
            language_directive,
            self._sections["interview_script_18q.txt"],
            self._sections["guardrails.txt"],
            self._sections["borrower_context.txt"],
        ]
        full_prompt = "\n\n---\n\n".join(ordered_blocks)
        logger.debug(
            "Built system instruction for context=%s language=%s (total %d chars)",
            ctx.context_name,
            initial_language,
            len(full_prompt),
        )
        return full_prompt
