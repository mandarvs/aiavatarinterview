"""Live Gemini 3.8 Live token usage & USD/INR cost tracker.

Parses `usage_metadata` from Vertex AI Gemini Live server messages and tracks
cumulative input and output tokens broken down by modality (text, audio,
video/image).

Official Google Cloud Vertex AI Model Garden Pricing Schedule (Non-global / asia-south1,
https://cloud.google.com/model-garden/pricing — per 1,000,000 tokens):
- Input:
  - Text:               $0.75 / 1M tokens
  - Video / Image:      $1.00 / 1M tokens
  - Audio:              $3.00 / 1M tokens
- Output:
  - Text & Reasoning:   $4.50 / 1M tokens
  - Audio:              $12.00 / 1M tokens
  - Video (Live Avatar): $1.00 / 1M tokens
"""

from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

from app.models import TokenModalityBreakdown, TokenUsageSnapshot

logger = logging.getLogger(__name__)

# Official Vertex AI Model Garden Gemini 3.8 Live (Non-global) per-1M-token USD rates
INPUT_RATE_PER_1M = {
    "text": 0.75,
    "audio": 3.00,
    "video": 1.00,
    "other": 0.75,
}

# Standard Gemini cached-input rate multiplier (90% discount = 0.10x input rate).
# Note: Model Garden lists cached input as N/A for gemini-3.8-live (0 cached tokens),
# but if implicit prefix cache hits are reported in `cache_tokens_details` /
# `cached_content_token_count`, they are already included inside `prompt_tokens`
# and receive the 0.10x cached rate instead of being double-charged at full input price.
CACHED_INPUT_RATE_MULTIPLIER = 0.10

OUTPUT_RATE_PER_1M = {
    "text": 4.50,    # Output: text (response and reasoning / thoughts)
    "audio": 12.00,  # Output: audio
    "video": 1.00,   # Output: video (Live Avatar) is $1.00 / 1M on Vertex AI Model Garden
    "other": 4.50,
}


def compute_snapshot_cost_usd(
    inp: TokenModalityBreakdown,
    out: TokenModalityBreakdown,
    cached: Optional[TokenModalityBreakdown] = None,
) -> float:
    """Compute exact Vertex AI Model Garden USD cost across input, cached, and output tokens.

    `inp` contains total prompt + tool-use input tokens (which in Gemini `UsageMetadata`
    is inclusive of `cached` tokens). Cached subsets are billed at `0.10x` of the
    corresponding input modality rate rather than full non-cached input price.
    """
    c = cached or TokenModalityBreakdown()
    uncached_text = max(0, inp.text - c.text)
    uncached_audio = max(0, inp.audio - c.audio)
    uncached_video = max(0, inp.video - c.video)
    uncached_other = max(0, inp.other - c.other)

    input_cost = (
        (uncached_text / 1_000_000.0) * INPUT_RATE_PER_1M["text"]
        + (uncached_audio / 1_000_000.0) * INPUT_RATE_PER_1M["audio"]
        + (uncached_video / 1_000_000.0) * INPUT_RATE_PER_1M["video"]
        + (uncached_other / 1_000_000.0) * INPUT_RATE_PER_1M["other"]
    )
    cached_cost = CACHED_INPUT_RATE_MULTIPLIER * (
        (min(inp.text, c.text) / 1_000_000.0) * INPUT_RATE_PER_1M["text"]
        + (min(inp.audio, c.audio) / 1_000_000.0) * INPUT_RATE_PER_1M["audio"]
        + (min(inp.video, c.video) / 1_000_000.0) * INPUT_RATE_PER_1M["video"]
        + (min(inp.other, c.other) / 1_000_000.0) * INPUT_RATE_PER_1M["other"]
    )
    output_cost = (
        (out.text / 1_000_000.0) * OUTPUT_RATE_PER_1M["text"]
        + (out.audio / 1_000_000.0) * OUTPUT_RATE_PER_1M["audio"]
        + (out.video / 1_000_000.0) * OUTPUT_RATE_PER_1M["video"]
        + (out.other / 1_000_000.0) * OUTPUT_RATE_PER_1M["other"]
    )
    return input_cost + cached_cost + output_cost


def recompute_token_usage_snapshot(
    snapshot: TokenUsageSnapshot,
    usd_to_inr_rate: Optional[float] = None,
) -> TokenUsageSnapshot:
    """Reconcile a persisted `TokenUsageSnapshot` against the authoritative rate card."""
    rate = float(usd_to_inr_rate if usd_to_inr_rate is not None else snapshot.usd_to_inr_rate)
    inp = snapshot.input_tokens
    cached = snapshot.cached_tokens
    out = snapshot.output_tokens
    total_in = inp.text + inp.audio + inp.video + inp.other
    total_cached = cached.text + cached.audio + cached.video + cached.other
    total_out = out.text + out.audio + out.video + out.other
    cost_usd = compute_snapshot_cost_usd(inp, out, cached)
    return snapshot.model_copy(
        update={
            "total_input_tokens": total_in,
            "total_cached_tokens": total_cached,
            "total_output_tokens": total_out,
            "total_tokens": total_in + total_out,
            "estimated_cost_usd": round(cost_usd, 6),
            "estimated_cost_inr": round(cost_usd * rate, 4),
            "usd_to_inr_rate": rate,
        }
    )


def _classify_modality(raw_modality: Any) -> str:
    """Map SDK `MediaModality` enum or string to one of text|audio|video|other."""
    text = str(raw_modality or "").upper()
    if "AUDIO" in text:
        return "audio"
    if "VIDEO" in text or "IMAGE" in text:
        return "video"
    if "TEXT" in text:
        return "text"
    return "other"


class TokenUsageTracker:
    """Accumulates per-session Gemini Live token usage and computes USD/INR cost."""

    def __init__(self, usd_to_inr_rate: float = 95.0) -> None:
        self.usd_to_inr_rate = float(usd_to_inr_rate)
        self._input = TokenModalityBreakdown()
        self._cached = TokenModalityBreakdown()
        self._output = TokenModalityBreakdown()
        self._thought_tokens = 0
        self._tool_use_input_tokens = 0
        self._last_prompt_total = 0
        self._last_response_total = 0

    def _accumulate_details(
        self,
        details: Optional[Iterable[Any]],
        target: TokenModalityBreakdown,
        fallback_total: int,
        fallback_modality: str,
    ) -> int:
        """Add modality-specific token counts into `target` and return total added."""
        added = 0
        if details:
            for item in details:
                count = int(getattr(item, "token_count", 0) or 0)
                if count <= 0:
                    continue
                bucket = _classify_modality(getattr(item, "modality", None))
                setattr(target, bucket, getattr(target, bucket) + count)
                added += count

        # If SDK provided aggregate counts (or uncategorized reasoning/thought tokens)
        # exceeding per-modality details, attribute the remainder to fallback_modality.
        if fallback_total > added:
            remainder = fallback_total - added
            setattr(target, fallback_modality, getattr(target, fallback_modality) + remainder)
            added += remainder

        return added

    def record_usage_metadata(self, usage_metadata: Any) -> TokenUsageSnapshot:
        """Ingest a `google.genai.types.UsageMetadata` object and return updated snapshot."""
        if usage_metadata is None:
            return self.snapshot()

        prompt_total = int(getattr(usage_metadata, "prompt_token_count", 0) or 0)
        cached_total = int(getattr(usage_metadata, "cached_content_token_count", 0) or 0)
        tool_prompt_total = int(getattr(usage_metadata, "tool_use_prompt_token_count", 0) or 0)
        response_total = int(
            getattr(usage_metadata, "response_token_count", 0)
            or getattr(usage_metadata, "candidates_token_count", 0)
            or 0
        )
        prompt_details = getattr(usage_metadata, "prompt_tokens_details", None)
        cache_details = getattr(usage_metadata, "cache_tokens_details", None)
        tool_prompt_details = getattr(usage_metadata, "tool_use_prompt_tokens_details", None)
        response_details = getattr(usage_metadata, "response_tokens_details", None) or getattr(
            usage_metadata, "candidates_tokens_details", None
        )
        thoughts_count = int(getattr(usage_metadata, "thoughts_token_count", 0) or 0)

        # 1. Input prompt tokens (text, audio, video/image)
        if prompt_total > 0 or prompt_details:
            self._accumulate_details(
                prompt_details,
                self._input,
                fallback_total=prompt_total,
                fallback_modality="text",
            )
            self._last_prompt_total += prompt_total

        # 2. Tool-use prompt tokens (FunctionResponse turns billed as input tokens)
        if tool_prompt_total > 0 or tool_prompt_details:
            added_tool = self._accumulate_details(
                tool_prompt_details,
                self._input,
                fallback_total=tool_prompt_total,
                fallback_modality="text",
            )
            self._tool_use_input_tokens += added_tool

        # 3. Cached input tokens (subset of prompt_tokens when implicit/context cache hits occur)
        if cached_total > 0 or cache_details:
            self._accumulate_details(
                cache_details,
                self._cached,
                fallback_total=cached_total,
                fallback_modality="text",
            )

        # 4. Output response tokens + reasoning/thought tokens ($4.50/1M output text rate)
        if response_total > 0 or response_details or thoughts_count > 0:
            added_out = self._accumulate_details(
                response_details,
                self._output,
                fallback_total=response_total,
                fallback_modality="text",
            )
            if thoughts_count > 0:
                self._thought_tokens += thoughts_count
                # In UsageMetadata, `response_token_count` excludes `thoughts_token_count`
                # (`total_token_count = prompt + tool_use_prompt + response + thoughts`).
                if added_out <= response_total:
                    self._output.text += thoughts_count
            self._last_response_total += response_total

        snap = self.snapshot()
        logger.debug(
            "Token usage updated: in=%d (cached=%d, tool=%d) out=%d (thoughts=%d) total=%d cost=$%.5f (Rs %.3f)",
            snap.total_input_tokens,
            snap.total_cached_tokens,
            snap.tool_use_input_tokens,
            snap.total_output_tokens,
            snap.thought_tokens,
            snap.total_tokens,
            snap.estimated_cost_usd,
            snap.estimated_cost_inr,
        )
        return snap

    def snapshot(self) -> TokenUsageSnapshot:
        """Compute and return the current `TokenUsageSnapshot` with USD & INR cost."""
        total_in = self._input.text + self._input.audio + self._input.video + self._input.other
        total_cached = (
            self._cached.text + self._cached.audio + self._cached.video + self._cached.other
        )
        total_out = self._output.text + self._output.audio + self._output.video + self._output.other

        cost_usd = compute_snapshot_cost_usd(self._input, self._output, self._cached)
        cost_inr = cost_usd * self.usd_to_inr_rate

        return TokenUsageSnapshot(
            input_tokens=self._input.model_copy(),
            cached_tokens=self._cached.model_copy(),
            output_tokens=self._output.model_copy(),
            thought_tokens=self._thought_tokens,
            tool_use_input_tokens=self._tool_use_input_tokens,
            total_input_tokens=total_in,
            total_cached_tokens=total_cached,
            total_output_tokens=total_out,
            total_tokens=total_in + total_out,
            estimated_cost_usd=round(cost_usd, 6),
            estimated_cost_inr=round(cost_inr, 4),
            usd_to_inr_rate=self.usd_to_inr_rate,
        )
