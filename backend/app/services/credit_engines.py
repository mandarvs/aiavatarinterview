"""Deterministic Credit Validation & Bureau Debt Discrepancy Engines.

Implements persona-agnostic underwriting checks driven entirely by parameters
parsed from the active prompt context (`FinancialBaselineConfig` and
`BureauHookConfig`):

1. `run_financial_consistency_engine`:
   Validates Q11 (Primary Volume), Q12 (Unit Fee), Q13 (Team Staffing),
   Q14 (Gross Monthly Income), and Q15 (Net Monthly Income) using deterministic
   formulas and configured tolerance windows.
2. `run_bureau_debt_engine`:
   Compares the applicant's Q16 spoken EMI declaration against pre-loaded
   credit bureau hooks and drives the dynamic probing branch.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from app.models import FinancialValidationResult, RiskFlagRecord
from app.services.prompt_loader import BureauHookConfig, FinancialBaselineConfig

logger = logging.getLogger(__name__)


def run_financial_consistency_engine(
    primary_volume: float,
    unit_fee_inr: float,
    staff_count: int,
    stated_gross_monthly_inr: float,
    stated_net_monthly_inr: float,
    baseline: FinancialBaselineConfig,
) -> Tuple[FinancialValidationResult, List[RiskFlagRecord]]:
    """Execute deterministic Q11-Q15 cash-flow validation against `baseline`.

    Formulas:
    - Derived Primary Revenue = primary_volume * unit_fee_inr * baseline.billing_multiplier
    - Computed Gross = Derived Primary Revenue + ancillary_receipts_inr + institutional_retainer_inr
    - Staff Wages = staff_count * baseline.avg_staff_wage_inr
    - Total Overhead = Staff Wages + baseline.fixed_premises_ops_inr
    - Derived Net = stated_gross_monthly_inr - Total Overhead

    Returns:
        A tuple of `(FinancialValidationResult, list_of_risk_flags)`.
    """
    multiplier = int(baseline.billing_multiplier)
    derived_primary_revenue = round(
        float(primary_volume) * float(unit_fee_inr) * multiplier,
        2,
    )
    computed_gross = round(
        derived_primary_revenue
        + float(baseline.ancillary_receipts_inr)
        + float(baseline.institutional_retainer_inr),
        2,
    )

    if computed_gross > 0:
        gross_variance_pct = round(
            ((float(stated_gross_monthly_inr) - computed_gross) / computed_gross) * 100.0,
            2,
        )
    else:
        gross_variance_pct = 0.0
    gross_within_tolerance = abs(gross_variance_pct) <= float(baseline.gross_tolerance_pct)

    estimated_staff_wages = round(
        max(0, int(staff_count)) * float(baseline.avg_staff_wage_inr),
        2,
    )
    total_overhead = round(
        estimated_staff_wages + float(baseline.fixed_premises_ops_inr),
        2,
    )

    derived_net = round(float(stated_gross_monthly_inr) - total_overhead, 2)
    if derived_net > 0:
        net_variance_pct = round(
            ((float(stated_net_monthly_inr) - derived_net) / derived_net) * 100.0,
            2,
        )
    else:
        net_variance_pct = 100.0 if float(stated_net_monthly_inr) != derived_net else 0.0
    net_within_tolerance = abs(net_variance_pct) <= float(baseline.net_tolerance_pct)

    operating_margin_pct = (
        round((float(stated_net_monthly_inr) / float(stated_gross_monthly_inr)) * 100.0, 2)
        if float(stated_gross_monthly_inr) > 0
        else 0.0
    )

    overall_consistent = gross_within_tolerance and net_within_tolerance

    flags: List[RiskFlagRecord] = []
    if not gross_within_tolerance:
        flags.append(
            RiskFlagRecord(
                code="GROSS_INCOME_VARIANCE",
                severity="MEDIUM" if abs(gross_variance_pct) <= 30.0 else "HIGH",
                note=(
                    f"Stated gross monthly income (Rs {stated_gross_monthly_inr:,.0f}) deviates by "
                    f"{gross_variance_pct:+.1f}% from {baseline.primary_volume_label}-derived gross "
                    f"(Rs {computed_gross:,.0f}); allowed tolerance is +/-{baseline.gross_tolerance_pct:.0f}%."
                ),
                question_number=14,
                metadata={
                    "stated_gross": float(stated_gross_monthly_inr),
                    "computed_gross": computed_gross,
                    "variance_pct": gross_variance_pct,
                    "primary_volume_label": baseline.primary_volume_label,
                },
            )
        )

    if not net_within_tolerance:
        flags.append(
            RiskFlagRecord(
                code="NET_INCOME_VARIANCE",
                severity="MEDIUM" if abs(net_variance_pct) <= 25.0 else "HIGH",
                note=(
                    f"Stated net monthly income (Rs {stated_net_monthly_inr:,.0f}) deviates by "
                    f"{net_variance_pct:+.1f}% from overhead-adjusted net (Rs {derived_net:,.0f}); "
                    f"allowed tolerance is +/-{baseline.net_tolerance_pct:.0f}%."
                ),
                question_number=15,
                metadata={
                    "stated_net": float(stated_net_monthly_inr),
                    "derived_net": derived_net,
                    "total_overhead": total_overhead,
                    "variance_pct": net_variance_pct,
                },
            )
        )

    if overall_consistent:
        summary = (
            f"Financials are consistent. {baseline.primary_volume_label}-derived gross "
            f"Rs {computed_gross:,.0f} matches stated Rs {stated_gross_monthly_inr:,.0f} "
            f"({gross_variance_pct:+.1f}%); overhead-adjusted net Rs {derived_net:,.0f} "
            f"matches stated Rs {stated_net_monthly_inr:,.0f} ({net_variance_pct:+.1f}%)."
        )
    else:
        summary = (
            f"Financial variance detected: gross variance {gross_variance_pct:+.1f}% "
            f"(tolerance +/-{baseline.gross_tolerance_pct:.0f}%), net variance {net_variance_pct:+.1f}% "
            f"(tolerance +/-{baseline.net_tolerance_pct:.0f}%)."
        )

    result = FinancialValidationResult(
        billing_multiplier=multiplier,
        primary_volume=float(primary_volume),
        unit_fee_inr=float(unit_fee_inr),
        primary_volume_label=baseline.primary_volume_label,
        unit_fee_label=baseline.unit_fee_label,
        staff_count=int(staff_count),
        stated_gross_monthly_inr=float(stated_gross_monthly_inr),
        stated_net_monthly_inr=float(stated_net_monthly_inr),
        derived_primary_revenue_inr=derived_primary_revenue,
        ancillary_receipts_inr=float(baseline.ancillary_receipts_inr),
        institutional_retainer_inr=float(baseline.institutional_retainer_inr),
        computed_gross_monthly_inr=computed_gross,
        gross_variance_pct=gross_variance_pct,
        gross_within_tolerance=gross_within_tolerance,
        estimated_staff_wages_inr=estimated_staff_wages,
        estimated_premises_and_ops_inr=float(baseline.fixed_premises_ops_inr),
        total_calculated_overhead_inr=total_overhead,
        derived_net_monthly_inr=derived_net,
        net_variance_pct=net_variance_pct,
        net_within_tolerance=net_within_tolerance,
        operating_margin_pct=operating_margin_pct,
        overall_consistent=overall_consistent,
        summary=summary,
    )

    logger.info(
        "Financial consistency evaluated: consistent=%s gross_var=%.2f%% net_var=%.2f%% flags=%d",
        overall_consistent,
        gross_variance_pct,
        net_variance_pct,
        len(flags),
    )
    return result, flags


def run_bureau_debt_engine(
    declared_monthly_emi_inr: float,
    bureau_hook: BureauHookConfig,
    unlisted_facility_mentioned: bool = False,
    probe_resolution: Optional[str] = None,
    applicant_explanation: str = "",
) -> Tuple[Dict[str, Any], List[RiskFlagRecord], List[str]]:
    """Evaluate Q16 spoken debt declaration against active persona's `bureau_hook`.

    Supports four deterministic branches:
    0. Voluntary upfront disclosure (`unlisted_facility_mentioned` or combined EMI declared):
       - Proceeds directly to Q17 with zero risk flags.
    1. Initial omission (`probe_resolution is None` and unlisted facility not mentioned):
       - Flags `DEBT_UNDER_REPORTING_DETECTED` (HIGH)
       - Returns `action = "PROBE_REQUIRED"` with configured EN/HI probe prompts.
    2. Resolution Path A (`probe_resolution == "acknowledged"`):
       - Updates total effective monthly debt to include the unlisted facility EMI.
       - Flags `PROBED_DEBT_CONFIRMED` (MEDIUM).
    3. Resolution Path B (`probe_resolution == "disputed_settled"`):
       - Flags `DISPUTED_BUREAU_ENTRY` (MEDIUM)
       - Adds mandatory NOC / Closure Certificate upload item to post-call checklist.

    Returns:
        A tuple of `(tool_payload_dict, risk_flags, post_call_checklist_items)`.
    """
    declared = float(declared_monthly_emi_inr)
    resolution = (probe_resolution or "").strip().lower()
    flags: List[RiskFlagRecord] = []
    checklist: List[str] = []

    primary_emi = float(bureau_hook.declared_primary_emi_inr)
    unlisted_emi = float(bureau_hook.unlisted_facility_emi_inr)
    unlisted_desc = bureau_hook.unlisted_facility_description
    expected_combined = primary_emi + unlisted_emi

    # Branch 2: Post-probe Resolution Path A (Applicant acknowledged the unlisted facility)
    if resolution in ("acknowledged", "confirmed", "yes"):
        effective_total = (
            declared
            if declared >= expected_combined - 1_000
            else round(declared + unlisted_emi, 2)
        )
        flags.append(
            RiskFlagRecord(
                code="PROBED_DEBT_CONFIRMED",
                severity="MEDIUM",
                note=(
                    f"Applicant confirmed unlisted Rs {unlisted_emi:,.0f}/mo "
                    f"{unlisted_desc} following dynamic probe. "
                    f"Total effective monthly debt updated to Rs {effective_total:,.0f}."
                ),
                question_number=16,
                metadata={
                    "declared_emi_inr": declared,
                    "probed_unlisted_facility_emi_inr": unlisted_emi,
                    "unlisted_facility_description": unlisted_desc,
                    "effective_total_debt_inr": effective_total,
                    "applicant_explanation": applicant_explanation,
                },
            )
        )
        payload = {
            "status": "ok",
            "retryable": False,
            "action": "PROCEED_TO_Q17",
            "discrepancy_detected": True,
            "resolution": "acknowledged",
            "declared_primary_emi_inr": min(declared, primary_emi)
            if declared >= expected_combined - 1_000
            else declared,
            "probed_unlisted_facility_emi_inr": unlisted_emi,
            "total_effective_monthly_debt_inr": effective_total,
            "message": (
                f"Acknowledgment recorded. Total effective monthly debt updated to "
                f"Rs {effective_total:,.0f}/month. You may now record Q16 and proceed to Q17."
            ),
        }
        logger.info("Bureau debt probe resolved (ACKNOWLEDGED): effective_total=%.0f", effective_total)
        return payload, flags, checklist

    # Branch 3: Post-probe Resolution Path B (Applicant disputes or states facility is settled)
    if resolution in ("disputed", "settled", "disputed_settled", "closed"):
        flags.append(
            RiskFlagRecord(
                code="DISPUTED_BUREAU_ENTRY",
                severity="MEDIUM",
                note=(
                    f"Applicant stated Rs {unlisted_emi:,.0f}/mo "
                    f"{unlisted_desc} is closed/disputed. "
                    "Mandatory NOC / closure certificate scheduled in post-call checklist."
                ),
                question_number=16,
                metadata={
                    "declared_emi_inr": declared,
                    "disputed_facility_emi_inr": unlisted_emi,
                    "unlisted_facility_description": unlisted_desc,
                    "applicant_explanation": applicant_explanation,
                },
            )
        )
        checklist.append(
            "Mandatory Document Upload: No Objection Certificate (NOC) / Closure Letter for "
            f"Rs {unlisted_emi:,.0f}/mo {unlisted_desc}"
        )
        payload = {
            "status": "ok",
            "retryable": False,
            "action": "PROCEED_TO_Q17",
            "discrepancy_detected": True,
            "resolution": "disputed_settled",
            "declared_primary_emi_inr": declared,
            "probed_unlisted_facility_emi_inr": 0.0,
            "total_effective_monthly_debt_inr": declared,
            "checklist_added": checklist,
            "message": (
                "Dispute/closure noted and mandatory NOC upload scheduled in post-call checklist. "
                "You may now record Q16 and proceed to Q17."
            ),
        }
        logger.info("Bureau debt probe resolved (DISPUTED_SETTLED): checklist_items=%d", len(checklist))
        return payload, flags, checklist

    # Branch 0: Applicant proactively disclosed BOTH obligations upfront (no discrepancy)
    if unlisted_facility_mentioned or declared >= expected_combined - 2_000:
        effective_total = max(declared, expected_combined) if unlisted_facility_mentioned else declared
        payload = {
            "status": "ok",
            "retryable": False,
            "action": "PROCEED_TO_Q17",
            "discrepancy_detected": False,
            "resolution": "voluntarily_disclosed",
            "declared_primary_emi_inr": primary_emi,
            "probed_unlisted_facility_emi_inr": unlisted_emi if unlisted_facility_mentioned else 0.0,
            "total_effective_monthly_debt_inr": effective_total,
            "message": (
                f"Declared debt of Rs {effective_total:,.0f}/month aligns with credit bureau records. "
                "Proceed to Q17."
            ),
        }
        logger.info("Bureau debt check matched voluntarily: effective_total=%.0f", effective_total)
        return payload, flags, checklist

    # Branch 1: Initial Omission Detected -> Trigger Dynamic Probe!
    flags.append(
        RiskFlagRecord(
            code="DEBT_UNDER_REPORTING_DETECTED",
            severity="HIGH",
            note=(
                f"Applicant declared Rs {declared:,.0f}/mo EMI, omitting active bureau record of "
                f"Rs {unlisted_emi:,.0f}/mo {unlisted_desc}."
            ),
            question_number=16,
            metadata={
                "declared_emi_inr": declared,
                "omitted_facility_emi_inr": unlisted_emi,
                "omitted_facility_description": unlisted_desc,
                "bureau_total_expected_inr": expected_combined,
            },
        )
    )
    payload = {
        "status": "ok",
        "retryable": False,
        "action": "PROBE_REQUIRED",
        "discrepancy_detected": True,
        "omitted_facility": unlisted_desc,
        "omitted_monthly_emi_inr": unlisted_emi,
        "declared_emi_inr": declared,
        "probe_prompt_en": bureau_hook.probe_prompt_en,
        "probe_prompt_hi": bureau_hook.probe_prompt_hi,
        "message": (
            "Discrepancy detected: Halt advancement to Q17. Politely ask the applicant to clarify "
            f"the active Rs {unlisted_emi:,.0f}/month {unlisted_desc}, then call "
            "`check_bureau_debt_obligations` again with `probe_resolution` set to "
            "`acknowledged` or `disputed_settled`."
        ),
    }
    logger.warning(
        "Bureau debt discrepancy detected! Declared=Rs %.0f; missing Rs %.0f (%s)",
        declared,
        unlisted_emi,
        unlisted_desc,
    )
    return payload, flags, checklist
