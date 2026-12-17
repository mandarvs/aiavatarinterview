"""
High-Efficiency Side-by-Side Video & Audio Compositor for Personal Discussions.

Consumes a `BufferManifest` produced by `SessionStreamBuffer.close()` and
renders a single browser-ready H.264/AAC MP4 recording asynchronously off the
FastAPI event loop (`asyncio.to_thread`).

Performance Architecture
------------------------
1. **16:9 Canvas & Lower FPS**:
   - Output resolution: `768 x 432` (both dimensions divisible by 16 for optimal
     H.264 macroblock alignment) at `15 FPS`.
   - Aspect-ratio-preserving letterboxing (`object-contain`) inside both panes
     so portrait/square avatar frames and landscape webcam frames are never
     cropped or distorted.
2. **Zero Per-Frame Buffer Copies**:
   - All static institutional bright-theme chrome (header bar, brand title,
     gold accent rule, pane borders, letterbox fills, footer labels, and
     placeholders) is pre-rendered ONCE into a single reusable mutable NumPy
     buffer `canvas` of shape `(432, 768, 3)` `uint8` (RGB).
   - Each frame updates ONLY the left/right video pane slices in-place, and
     redraws the `REC MM:SS` clock badge ONLY once per second (every 15 frames).
3. **Native 24 kHz Audio Pipeline**:
   - Agent 24 kHz 16-bit mono PCM (or extracted agent track at 24 kHz) and
     applicant audio (decoded/resampled once directly to 24 kHz mono via FFmpeg)
     are mixed natively at `24000 Hz` without upsampling to 44.1/48 kHz.
4. **Fast Multi-Threaded H.264/AAC Encoding**:
   - MoviePy `libx264` with `preset="ultrafast"`, multi-threaded worker pool,
     `CRF 28`, `yuv420p`, `+faststart`, and `96k` AAC at `24000 Hz`.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from app.services.stream_buffer import BufferManifest

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Output geometry, timing, and institutional bright-theme palette (RGB order)
# ---------------------------------------------------------------------------
CANVAS_WIDTH: int = 768   # 48 * 16 (H.264 macroblock aligned)
CANVAS_HEIGHT: int = 432  # 27 * 16 (H.264 macroblock aligned)
OUTPUT_FPS: int = 15
AUDIO_SAMPLE_RATE: int = 24000

# Layout measurements (all scaled proportionally for 768 x 432)
HEADER_HEIGHT: int = 44
FOOTER_HEIGHT: int = 36
OUTER_PAD_X: int = 12
CENTER_GAP_X: int = 12
PANE_PAD_Y: int = 10

PANE_WIDTH: int = (CANVAS_WIDTH - (2 * OUTER_PAD_X) - CENTER_GAP_X) // 2  # 366
PANE_HEIGHT: int = CANVAS_HEIGHT - HEADER_HEIGHT - FOOTER_HEIGHT - (2 * PANE_PAD_Y)  # 332
PANE_TOP: int = HEADER_HEIGHT + PANE_PAD_Y  # 54
LEFT_PANE_X: int = OUTER_PAD_X  # 12
RIGHT_PANE_X: int = OUTER_PAD_X + PANE_WIDTH + CENTER_GAP_X  # 390

# Header REC MM:SS clock region (only this tiny patch is redrawn once per second)
CLOCK_X: int = CANVAS_WIDTH - 134
CLOCK_Y: int = 6
CLOCK_W: int = 124
CLOCK_H: int = 30

# Institutional bright-theme colors (RGB tuples because MoviePy expects RGB)
DEFAULT_BRAND_NAME: str = "My Finance"
COLOR_BG_SURFACE = (248, 250, 252)      # Slate-50 crisp page background
COLOR_NAVY = (0, 51, 102)               # Institutional Brand Navy (#003366)
COLOR_GOLD = (245, 166, 35)             # Institutional Brand Gold (#F5A623)
COLOR_WHITE = (255, 255, 255)
COLOR_BORDER = (203, 213, 225)          # Slate-300 border
COLOR_FOOTER_RULE = (226, 232, 240)     # Slate-200 divider
COLOR_LETTERBOX = (15, 23, 42)          # Slate-900 neutral letterbox fill
COLOR_PLACEHOLDER_TEXT = (148, 163, 184)
COLOR_REC_RED = (239, 68, 68)           # Red-500 recording indicator dot


# ---------------------------------------------------------------------------
# MoviePy 2.x / 1.x compatibility helpers
# ---------------------------------------------------------------------------

def _import_moviepy():
    """
    Import `VideoClip` and `AudioArrayClip` across MoviePy 2.x and 1.x.

    MoviePy 2.x exposes top-level `from moviepy import VideoClip, AudioArrayClip`
    and uses `.with_audio(...)`. MoviePy 1.x uses `moviepy.editor` and
    `.set_audio(...)`.
    """
    try:
        from moviepy import AudioArrayClip, VideoClip  # type: ignore

        return VideoClip, AudioArrayClip, True
    except ImportError:
        from moviepy.audio.AudioClip import AudioArrayClip  # type: ignore
        from moviepy.editor import VideoClip  # type: ignore

        return VideoClip, AudioArrayClip, False


def _get_ffmpeg_executable() -> Optional[str]:
    """Locate the bundled FFmpeg binary (via imageio_ffmpeg) or system PATH."""
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


# ---------------------------------------------------------------------------
# Static canvas builder & in-place drawing helpers
# ---------------------------------------------------------------------------

@dataclass
class _PaneRect:
    """Pixel bounding box for one side-by-side video pane on the 768x432 canvas."""

    x: int
    y: int
    w: int
    h: int


LEFT_PANE = _PaneRect(LEFT_PANE_X, PANE_TOP, PANE_WIDTH, PANE_HEIGHT)
RIGHT_PANE = _PaneRect(RIGHT_PANE_X, PANE_TOP, PANE_WIDTH, PANE_HEIGHT)


def _put_centered_text(
    img: np.ndarray,
    text: str,
    center_x: int,
    baseline_y: int,
    font_scale: float,
    color: tuple[int, int, int],
    thickness: int = 1,
) -> None:
    """Draw anti-aliased centered text directly into an RGB NumPy buffer."""
    font = cv2.FONT_HERSHEY_SIMPLEX
    (tw, _th), _ = cv2.getTextSize(text, font, font_scale, thickness)
    org_x = max(0, center_x - tw // 2)
    cv2.putText(
        img,
        text,
        (org_x, baseline_y),
        font,
        font_scale,
        color,
        thickness,
        cv2.LINE_AA,
    )


def build_header_title(brand_name: str = DEFAULT_BRAND_NAME) -> str:
    """Build the top-left header overlay title rendered onto the recording canvas."""
    cleaned = (brand_name or DEFAULT_BRAND_NAME).strip() or DEFAULT_BRAND_NAME
    return f"{cleaned} | Personal Discussion Recording"


def _build_static_canvas(
    brand_name: str = DEFAULT_BRAND_NAME,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Pre-render ALL static bright-theme UI chrome ONCE into a single reusable
    mutable RGB buffer `(432, 768, 3)` `uint8`.

    Returns:
      - `canvas`: mutable master frame buffer returned directly by `make_frame`
      - `clock_bg_patch`: tiny `(CLOCK_H, CLOCK_W, 3)` clean navy header slice
        used to reset the `REC MM:SS` badge once per second
      - `left_placeholder`: clean placeholder slice for the left pane
      - `right_placeholder`: clean placeholder slice for the right pane
    """
    canvas = np.empty((CANVAS_HEIGHT, CANVAS_WIDTH, 3), dtype=np.uint8)
    canvas[:, :] = COLOR_BG_SURFACE

    # 1. Header bar (institutional navy + gold bottom accent rule)
    canvas[0:HEADER_HEIGHT, :] = COLOR_NAVY
    canvas[HEADER_HEIGHT - 2 : HEADER_HEIGHT, :] = COLOR_GOLD

    cv2.putText(
        canvas,
        build_header_title(brand_name),
        (14, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.54,
        COLOR_WHITE,
        1,
        cv2.LINE_AA,
    )

    # Snapshot clean header patch behind the REC MM:SS clock before drawing.
    clock_bg_patch = canvas[
        CLOCK_Y : CLOCK_Y + CLOCK_H, CLOCK_X : CLOCK_X + CLOCK_W
    ].copy()

    # 2. Pane outer borders and neutral dark letterbox interiors
    for pane, placeholder_label in (
        (LEFT_PANE, "AI Credit Manager"),
        (RIGHT_PANE, "Applicant"),
    ):
        # 1px slate border around the pane
        canvas[
            pane.y - 1 : pane.y + pane.h + 1,
            pane.x - 1 : pane.x + pane.w + 1,
        ] = COLOR_BORDER
        # Letterbox fill inside the pane
        canvas[pane.y : pane.y + pane.h, pane.x : pane.x + pane.w] = COLOR_LETTERBOX

    # Build reusable placeholder slices (shown only if a stream has no frame yet)
    left_placeholder = np.full(
        (LEFT_PANE.h, LEFT_PANE.w, 3), COLOR_LETTERBOX, dtype=np.uint8
    )
    _put_centered_text(
        left_placeholder,
        "AI Credit Manager",
        LEFT_PANE.w // 2,
        LEFT_PANE.h // 2,
        0.52,
        COLOR_PLACEHOLDER_TEXT,
        1,
    )
    right_placeholder = np.full(
        (RIGHT_PANE.h, RIGHT_PANE.w, 3), COLOR_LETTERBOX, dtype=np.uint8
    )
    _put_centered_text(
        right_placeholder,
        "Applicant",
        RIGHT_PANE.w // 2,
        RIGHT_PANE.h // 2,
        0.52,
        COLOR_PLACEHOLDER_TEXT,
        1,
    )

    # Seed initial panes with placeholders.
    canvas[
        LEFT_PANE.y : LEFT_PANE.y + LEFT_PANE.h,
        LEFT_PANE.x : LEFT_PANE.x + LEFT_PANE.w,
    ] = left_placeholder
    canvas[
        RIGHT_PANE.y : RIGHT_PANE.y + RIGHT_PANE.h,
        RIGHT_PANE.x : RIGHT_PANE.x + RIGHT_PANE.w,
    ] = right_placeholder

    # 3. Footer bar with role labels centered beneath each pane
    footer_top = CANVAS_HEIGHT - FOOTER_HEIGHT
    canvas[footer_top:CANVAS_HEIGHT, :] = COLOR_WHITE
    canvas[footer_top : footer_top + 1, :] = COLOR_FOOTER_RULE

    label_baseline = footer_top + 23
    _put_centered_text(
        canvas,
        "AI Credit Manager",
        LEFT_PANE.x + LEFT_PANE.w // 2,
        label_baseline,
        0.50,
        COLOR_NAVY,
        1,
    )
    _put_centered_text(
        canvas,
        "Applicant",
        RIGHT_PANE.x + RIGHT_PANE.w // 2,
        label_baseline,
        0.50,
        COLOR_NAVY,
        1,
    )

    return canvas, clock_bg_patch, left_placeholder, right_placeholder


def _draw_clock_in_place(
    canvas: np.ndarray,
    clock_bg_patch: np.ndarray,
    elapsed_sec: int,
) -> None:
    """
    Redraw ONLY the `REC MM:SS` clock badge in the top-right header bar.
    Invoked once per second (every 15 frames) rather than every frame.
    """
    # Restore clean navy background over the tiny clock patch.
    canvas[CLOCK_Y : CLOCK_Y + CLOCK_H, CLOCK_X : CLOCK_X + CLOCK_W] = clock_bg_patch

    mins = max(0, elapsed_sec) // 60
    secs = max(0, elapsed_sec) % 60
    label = f"REC {mins:02d}:{secs:02d}"

    # Red recording indicator dot + crisp white monospace-style timestamp.
    dot_center = (CLOCK_X + 12, CLOCK_Y + 15)
    cv2.circle(canvas, dot_center, 5, COLOR_REC_RED, -1, cv2.LINE_AA)
    cv2.putText(
        canvas,
        label,
        (CLOCK_X + 24, CLOCK_Y + 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.50,
        COLOR_WHITE,
        1,
        cv2.LINE_AA,
    )


def _blit_letterboxed(
    canvas: np.ndarray,
    pane: _PaneRect,
    frame_rgb: np.ndarray,
    last_dims: list[Optional[tuple[int, int]]],
) -> None:
    """
    Resize `frame_rgb` with aspect-ratio-preserving letterboxing (`object-contain`)
    and write it directly into the target pane slice of `canvas` in-place.

    `last_dims` is a 1-element mutable list `[ (src_h, src_w) ]` used to avoid
    re-filling the letterbox background bars when consecutive frames share the
    exact same source aspect ratio.
    """
    src_h, src_w = frame_rgb.shape[:2]
    if src_h <= 0 or src_w <= 0:
        return

    # Clear the pane letterbox bars only on the first frame or if source dims change.
    if last_dims[0] != (src_h, src_w):
        canvas[pane.y : pane.y + pane.h, pane.x : pane.x + pane.w] = COLOR_LETTERBOX
        last_dims[0] = (src_h, src_w)

    scale = min(pane.w / src_w, pane.h / src_h)
    new_w = max(1, min(pane.w, int(round(src_w * scale))))
    new_h = max(1, min(pane.h, int(round(src_h * scale))))

    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(frame_rgb, (new_w, new_h), interpolation=interp)

    dx = (pane.w - new_w) // 2
    dy = (pane.h - new_h) // 2
    canvas[
        pane.y + dy : pane.y + dy + new_h,
        pane.x + dx : pane.x + dx + new_w,
    ] = resized


# ---------------------------------------------------------------------------
# Sequential video stream readers (zero random-seek overhead)
# ---------------------------------------------------------------------------

class _SequentialVideoReader:
    """
    Forward-only OpenCV `VideoCapture` wrapper synchronized by per-frame
    presentation timestamps (`CAP_PROP_POS_MSEC`) for both VFR and CFR streams.

    Why PTS-driven instead of `int(t_sec * fps)`:
    Browser `MediaRecorder` outputs Variable Frame Rate (VFR) WebM streams
    using Matroska's 1 ms timebase, causing OpenCV to report bogus headers
    (`CAP_PROP_FPS == 1000.0` and invalid `CAP_PROP_FRAME_COUNT`). Falling back
    to `OUTPUT_FPS` (15 FPS) on a ~30 FPS webcam plays applicant video at 0.5x
    speed and drifts progressively behind the real-time audio track.

    Instead, this reader advances using lightweight `cap.grab()` skips guided
    by each frame's true `CAP_PROP_POS_MSEC` timestamp (falling back to
    index-based `fps` stepping ONLY if a container never produces advancing
    timestamps), and calls `cap.retrieve()` once for the target frame.
    """

    # Stop grabbing once the grabbed frame's PTS is within ~half a 30 FPS frame
    # of `target_ms`, keeping A/V alignment within +/-16 ms without overshooting.
    _PTS_TOLERANCE_MS: float = 16.0

    def __init__(self, video_path: Path, fallback_fps: float = float(OUTPUT_FPS)) -> None:
        self.video_path = video_path
        self._cap = cv2.VideoCapture(str(video_path))
        self.is_open = self._cap.isOpened()

        raw_fps = float(self._cap.get(cv2.CAP_PROP_FPS) or 0.0) if self.is_open else 0.0
        # Guard against bogus/infinite FPS reported by some WebM headers (e.g. 1000.0).
        self.fps = raw_fps if 1.0 <= raw_fps <= 120.0 else fallback_fps

        raw_count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) if self.is_open else 0
        self.frame_count = raw_count if raw_count > 0 else 0
        self.duration_sec = (self.frame_count / self.fps) if self.frame_count > 0 else 0.0

        self._current_idx: int = -1
        self._current_pts_ms: float = -1.0
        self._pts_reliable: Optional[bool] = None
        self._last_rgb: Optional[np.ndarray] = None
        self._eof: bool = not self.is_open

    def _decode_grabbed(self) -> tuple[Optional[np.ndarray], bool]:
        """Decode the most recently `grab()`ped frame into RGB."""
        ok, bgr = self._cap.retrieve()
        if not ok or bgr is None:
            return self._last_rgb, False
        self._last_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        return self._last_rgb, True

    def read_at(self, t_sec: float) -> tuple[Optional[np.ndarray], bool]:
        """
        Return `(frame_rgb, changed)` for timestamp `t_sec`.
        `changed` is False when the same frame as the previous tick is reused
        so the compositor can skip redundant resize + blit work.
        """
        if self._eof:
            return self._last_rgb, False

        target_ms = max(0.0, float(t_sec) * 1000.0)
        grabbed_any = False

        # Prime the reader with frame 0 on first call.
        if self._current_idx < 0:
            if not self._cap.grab():
                self._eof = True
                return self._last_rgb, False
            self._current_idx = 0
            self._current_pts_ms = max(
                0.0, float(self._cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
            )
            grabbed_any = True

        # Fast path: reuse current frame if its timestamp already satisfies `target_ms`.
        if self._pts_reliable is False:
            target_idx = max(0, int(float(t_sec) * self.fps))
            if target_idx <= self._current_idx and self._last_rgb is not None:
                return self._last_rgb, False
        elif (
            self._last_rgb is not None
            and self._current_pts_ms >= target_ms - self._PTS_TOLERANCE_MS
        ):
            return self._last_rgb, False

        # PTS-driven advance using lightweight `grab()` skips (no pixel decode).
        if self._pts_reliable is not False:
            fallback_step_ms = 1000.0 / max(self.fps, float(OUTPUT_FPS))
            while self._current_pts_ms < target_ms - self._PTS_TOLERANCE_MS:
                if not self._cap.grab():
                    self._eof = True
                    break
                self._current_idx += 1
                grabbed_any = True
                pos_ms = float(self._cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)

                if self._pts_reliable is None:
                    if pos_ms > self._current_pts_ms + 1e-3:
                        self._pts_reliable = True
                    elif self._current_idx >= 2:
                        # Container does not emit advancing POS_MSEC; fall back to index math.
                        self._pts_reliable = False
                        self._current_pts_ms = (self._current_idx / self.fps) * 1000.0
                        break

                if pos_ms > self._current_pts_ms:
                    self._current_pts_ms = pos_ms
                else:
                    # Protect against duplicate timestamps on individual VFR frames.
                    self._current_pts_ms += fallback_step_ms

        # Index-based fallback ONLY for containers whose POS_MSEC never advances.
        if self._pts_reliable is False and not self._eof:
            target_idx = max(0, int(float(t_sec) * self.fps))
            while self._current_idx < target_idx:
                if not self._cap.grab():
                    self._eof = True
                    break
                self._current_idx += 1
                grabbed_any = True
            self._current_pts_ms = (self._current_idx / self.fps) * 1000.0

        # Only call retrieve() when a valid frame is currently buffered (never after EOF).
        if not self._eof and (grabbed_any or self._last_rgb is None):
            return self._decode_grabbed()

        return self._last_rgb, False

    def close(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass


class _ImageSequenceReader:
    """
    Timestamp-indexed reader for discrete agent image frames (`image/jpeg` or
    `image/png`) recorded in `agent_video_index.jsonl`.
    """

    def __init__(self, video_dir: Path, entries: list[dict]) -> None:
        self.video_dir = video_dir
        self._entries = sorted(entries, key=lambda e: float(e.get("offset_sec", 0.0)))
        self._cursor: int = -1
        self._last_rgb: Optional[np.ndarray] = None
        self.duration_sec: float = (
            float(self._entries[-1].get("offset_sec", 0.0)) + (1.0 / OUTPUT_FPS)
            if self._entries
            else 0.0
        )

    def read_at(self, t_sec: float) -> tuple[Optional[np.ndarray], bool]:
        if not self._entries:
            return None, False

        # Advance cursor to the latest image frame whose offset_sec <= t_sec.
        next_idx = self._cursor
        while (
            next_idx + 1 < len(self._entries)
            and float(self._entries[next_idx + 1].get("offset_sec", 0.0)) <= t_sec + 1e-6
        ):
            next_idx += 1

        if next_idx < 0:
            next_idx = 0

        if next_idx == self._cursor and self._last_rgb is not None:
            return self._last_rgb, False

        self._cursor = next_idx
        frame_path = self.video_dir / str(self._entries[next_idx]["file"])
        bgr = cv2.imread(str(frame_path), cv2.IMREAD_COLOR)
        if bgr is None:
            return self._last_rgb, False

        self._last_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        return self._last_rgb, True

    def close(self) -> None:
        return None


# ---------------------------------------------------------------------------
# Stream discovery, validation, and native 24 kHz audio mixing
# ---------------------------------------------------------------------------

def _load_jsonl(path: Path) -> list[dict]:
    """Read a JSONL index file safely, ignoring malformed trailing lines."""
    if not path.exists() or path.stat().st_size == 0:
        return []
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _resolve_agent_video_source(
    manifest: BufferManifest,
) -> tuple[Optional[Path], list[dict]]:
    """
    Locate the buffered agent video source (either a sequential container file
    like `agent_stream.mp4` or discrete image frames referenced in the JSONL
    index). Returns `(video_file_path, image_entries)`.
    """
    if not manifest.agent_video_dir.exists():
        return None, []

    entries = _load_jsonl(manifest.agent_video_index_path)

    # 1. Prefer container video stream (`agent_stream.*`) if present and non-empty.
    for candidate in sorted(manifest.agent_video_dir.iterdir()):
        if (
            candidate.is_file()
            and candidate.suffix.lower() in {".mp4", ".webm", ".mkv", ".avi", ".mov"}
            and candidate.stat().st_size > 0
        ):
            return candidate, []

    # 2. Otherwise check for discrete image frames in the index.
    image_entries = [
        e
        for e in entries
        if str(e.get("mime_type", "")).startswith("image/")
        and (manifest.agent_video_dir / str(e.get("file", ""))).exists()
    ]
    if image_entries:
        return None, image_entries

    return None, []


def _extract_audio_24k_via_ffmpeg(media_path: Path) -> np.ndarray:
    """
    Decode/resample any container's audio track directly to native 24 kHz
    mono float32 `[-1.0, 1.0]` in a single FFmpeg pass (zero 44.1/48 kHz
    intermediate upsampling). Returns an empty float32 array if the file has
    no audio track.
    """
    if not media_path.exists() or media_path.stat().st_size == 0:
        return np.zeros(0, dtype=np.float32)

    ffmpeg_exe = _get_ffmpeg_executable()
    if not ffmpeg_exe:
        logger.warning("FFmpeg executable not found; skipping audio extraction for %s", media_path)
        return np.zeros(0, dtype=np.float32)

    cmd = [
        ffmpeg_exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(AUDIO_SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return np.zeros(0, dtype=np.float32)

        # Ensure even byte count for 16-bit PCM samples.
        raw = proc.stdout
        usable = len(raw) - (len(raw) % 2)
        if usable <= 0:
            return np.zeros(0, dtype=np.float32)
        pcm_i16 = np.frombuffer(raw[:usable], dtype="<i2")
        return pcm_i16.astype(np.float32) / 32768.0
    except Exception as exc:
        logger.warning("Failed extracting 24kHz audio from %s: %s", media_path, exc)
        return np.zeros(0, dtype=np.float32)


def _load_agent_audio_24k(
    manifest: BufferManifest,
    agent_video_file: Optional[Path],
    duration_sec: float,
) -> np.ndarray:
    """
    Load the agent's native 24 kHz mono audio track as float32 `[-1.0, 1.0]`.

    - Primary: raw `agent_audio_24k.pcm` (aligned to wall-clock offsets via
      companion `agent_audio_index.jsonl` when present, or sequential when absent).
    - Fallback: extract embedded audio directly at 24 kHz from `agent_video_file`.
    """
    total_samples = max(1, int(round(duration_sec * AUDIO_SAMPLE_RATE)))
    pcm_path = manifest.agent_audio_pcm_path

    if pcm_path.exists() and pcm_path.stat().st_size >= 2:
        raw = pcm_path.read_bytes()
        usable = len(raw) - (len(raw) % 2)
        pcm_f32 = np.frombuffer(raw[:usable], dtype="<i2").astype(np.float32) / 32768.0

        # Check for companion timeline index to preserve silence gaps between turns.
        audio_index_path = manifest.temp_dir / "agent_audio_index.jsonl"
        entries = _load_jsonl(audio_index_path)

        if entries:
            track = np.zeros(total_samples, dtype=np.float32)
            # Track the end of the previous placed chunk so bursty chunks that
            # arrive faster than real-time (common with Gemini Live) concatenate
            # contiguously without overlapping, while genuine silence gaps
            # between speaking turns advance to their wall-clock offset.
            cursor = 0
            for entry in entries:
                byte_off = int(entry.get("byte_offset", 0))
                byte_size = int(entry.get("size", 0))
                offset_sec = float(entry.get("offset_sec", 0.0))

                src_start = byte_off // 2
                src_len = byte_size // 2
                if src_len <= 0 or src_start >= len(pcm_f32):
                    continue

                chunk = pcm_f32[src_start : min(len(pcm_f32), src_start + src_len)]
                wall_pos = max(0, int(round(offset_sec * AUDIO_SAMPLE_RATE)))
                dst_start = max(cursor, wall_pos)
                if dst_start >= total_samples:
                    continue
                dst_end = min(total_samples, dst_start + len(chunk))
                track[dst_start:dst_end] += chunk[: dst_end - dst_start]
                cursor = dst_end
            return track

        # Raw sequential PCM without companion index.
        return pcm_f32

    if agent_video_file is not None:
        return _extract_audio_24k_via_ffmpeg(agent_video_file)

    return np.zeros(0, dtype=np.float32)


def _mix_audio_tracks_24k(
    agent_track: np.ndarray,
    applicant_track: np.ndarray,
    duration_sec: float,
) -> Optional[np.ndarray]:
    """
    Mix agent and applicant mono tracks natively at 24 kHz without upsampling.
    Returns a `(N, 1)` float32 array ready for MoviePy `AudioArrayClip`, or
    `None` if both tracks are completely empty.
    """
    if agent_track.size == 0 and applicant_track.size == 0:
        return None

    total_samples = max(1, int(round(duration_sec * AUDIO_SAMPLE_RATE)))
    mixed = np.zeros(total_samples, dtype=np.float32)

    if agent_track.size > 0:
        n = min(total_samples, agent_track.size)
        mixed[:n] += agent_track[:n]

    if applicant_track.size > 0:
        n = min(total_samples, applicant_track.size)
        mixed[:n] += applicant_track[:n]

    # Peak-limit only if overlapping speech exceeds headroom so audio never clips.
    peak = float(np.max(np.abs(mixed))) if mixed.size > 0 else 0.0
    if peak > 0.98:
        mixed *= 0.98 / peak

    # IMPORTANT: MoviePy 2.x's `AudioArrayClip` has a bug with mono `(N, 1)` arrays
    # where `ffmpeg_audiowriter` writes 2x samples at half speed (0.5x pitch / 2x
    # duration). Returning a 2-channel `(N, 2)` stereo array (identical L/R) keeps
    # native 24 kHz timing and pitch 100% exact (1.0x speed).
    return np.column_stack((mixed, mixed))


def _estimate_duration_sec(
    manifest: BufferManifest,
    agent_reader: _SequentialVideoReader | _ImageSequenceReader,
    applicant_reader: _SequentialVideoReader,
    agent_audio_len: int,
    applicant_audio_len: int,
) -> float:
    """
    Determine an accurate composite duration in seconds across video headers,
    JSONL indexes, wall-clock recording timestamps, and audio sample counts.
    """
    candidates: list[float] = []

    if agent_reader.duration_sec > 0:
        candidates.append(agent_reader.duration_sec)
    if applicant_reader.duration_sec > 0:
        candidates.append(applicant_reader.duration_sec)

    if (
        manifest.recording_start_ts is not None
        and manifest.recording_end_ts is not None
        and manifest.recording_end_ts > manifest.recording_start_ts
    ):
        candidates.append(manifest.recording_end_ts - manifest.recording_start_ts)

    for idx_path in (manifest.agent_video_index_path, manifest.applicant_index_path):
        rows = _load_jsonl(idx_path)
        if rows:
            max_off = max(float(r.get("offset_sec", 0.0)) for r in rows)
            if max_off > 0:
                candidates.append(max_off + (1.0 / OUTPUT_FPS))

    if agent_audio_len > 0:
        candidates.append(agent_audio_len / float(AUDIO_SAMPLE_RATE))
    if applicant_audio_len > 0:
        candidates.append(applicant_audio_len / float(AUDIO_SAMPLE_RATE))

    if not candidates:
        return 1.0

    # Clamp to at least 1 frame (1/15s) so MoviePy always produces a valid MP4.
    return max(1.0 / OUTPUT_FPS, max(candidates))


def _cleanup_temp_dir(temp_dir: Path, session_id: str) -> None:
    """Remove the per-session temporary stream buffer directory cleanly."""
    if not temp_dir.exists():
        return
    try:
        shutil.rmtree(temp_dir, ignore_errors=True)
        logger.info("Cleaned up temp recording buffer for session %s: %s", session_id, temp_dir)
    except Exception as exc:  # pragma: no cover - defensive OS cleanup
        logger.warning(
            "Failed to clean up temp dir %s for session %s: %s",
            temp_dir,
            session_id,
            exc,
        )


def _validate_manifest_streams(
    manifest: BufferManifest,
) -> tuple[Optional[str], Optional[Path], list[dict]]:
    """
    Validate that dual-stream recording was active and BOTH agent and applicant
    video streams exist and are non-empty on disk.

    Returns `(skip_reason, agent_video_file, agent_image_entries)`.
    """
    if not manifest.dual_stream_active:
        reason = manifest.skip_reason or "Dual-stream recording was not active"
        return reason, None, []

    if (
        not manifest.applicant_webm_path.exists()
        or manifest.applicant_webm_path.stat().st_size == 0
    ):
        return "Applicant video stream file is missing or empty", None, []

    agent_video_file, agent_image_entries = _resolve_agent_video_source(manifest)
    if agent_video_file is None and not agent_image_entries:
        return "Agent video stream file is missing or empty", None, []

    return None, agent_video_file, agent_image_entries


# ---------------------------------------------------------------------------
# Synchronous worker (executed inside asyncio.to_thread)
# ---------------------------------------------------------------------------

def _composite_sync(
    manifest: BufferManifest,
    output_mp4_path: Path,
    agent_video_file: Optional[Path],
    agent_image_entries: list[dict],
    brand_name: str = DEFAULT_BRAND_NAME,
) -> dict:
    """
    CPU-bound compositing worker executed off the FastAPI event loop.
    """
    started = time.perf_counter()
    VideoClip, AudioArrayClip, is_moviepy_v2 = _import_moviepy()

    agent_reader: Optional[_SequentialVideoReader | _ImageSequenceReader] = None
    applicant_reader: Optional[_SequentialVideoReader] = None
    video_clip = None
    audio_clip = None

    try:
        # 1. Open forward-only stream readers (zero per-frame seeking).
        if agent_video_file is not None:
            agent_reader = _SequentialVideoReader(agent_video_file)
            if not agent_reader.is_open:
                raise RuntimeError(f"Unable to open agent video file: {agent_video_file}")
        else:
            agent_reader = _ImageSequenceReader(manifest.agent_video_dir, agent_image_entries)

        applicant_reader = _SequentialVideoReader(manifest.applicant_webm_path)
        if not applicant_reader.is_open:
            raise RuntimeError(
                f"Unable to open applicant video file: {manifest.applicant_webm_path}"
            )

        # 2. Extract applicant audio natively at 24 kHz before finalizing duration.
        applicant_audio_24k = _extract_audio_24k_via_ffmpeg(manifest.applicant_webm_path)

        # Probe raw agent PCM length for duration estimation.
        raw_agent_pcm_samples = (
            manifest.agent_audio_pcm_path.stat().st_size // 2
            if manifest.agent_audio_pcm_path.exists()
            else 0
        )

        duration_sec = _estimate_duration_sec(
            manifest=manifest,
            agent_reader=agent_reader,
            applicant_reader=applicant_reader,
            agent_audio_len=raw_agent_pcm_samples,
            applicant_audio_len=applicant_audio_24k.size,
        )

        # 3. Load and mix native 24 kHz audio tracks.
        agent_audio_24k = _load_agent_audio_24k(
            manifest=manifest,
            agent_video_file=agent_video_file,
            duration_sec=duration_sec,
        )
        mixed_audio_24k = _mix_audio_tracks_24k(
            agent_track=agent_audio_24k,
            applicant_track=applicant_audio_24k,
            duration_sec=duration_sec,
        )

        # 4. Pre-render static bright-theme chrome ONCE into a single mutable buffer.
        canvas, clock_bg_patch, _left_ph, _right_ph = _build_static_canvas(
            brand_name=brand_name
        )
        left_last_dims: list[Optional[tuple[int, int]]] = [None]
        right_last_dims: list[Optional[tuple[int, int]]] = [None]
        last_clock_sec: list[int] = [-1]

        def make_frame(t: float) -> np.ndarray:
            """
            Zero-copy frame generator for MoviePy.
            Updates ONLY the left/right pane slices in-place and redraws the
            REC MM:SS clock overlay ONLY once per second (every 15 frames).
            """
            left_rgb, left_changed = agent_reader.read_at(t)  # type: ignore[union-attr]
            if left_changed and left_rgb is not None:
                _blit_letterboxed(canvas, LEFT_PANE, left_rgb, left_last_dims)

            right_rgb, right_changed = applicant_reader.read_at(t)  # type: ignore[union-attr]
            if right_changed and right_rgb is not None:
                _blit_letterboxed(canvas, RIGHT_PANE, right_rgb, right_last_dims)

            sec = int(t)
            if sec != last_clock_sec[0]:
                _draw_clock_in_place(canvas, clock_bg_patch, sec)
                last_clock_sec[0] = sec

            return canvas

        # 5. Assemble MoviePy clip and encode with fast multi-threaded H.264/AAC.
        output_mp4_path.parent.mkdir(parents=True, exist_ok=True)
        video_clip = VideoClip(make_frame, duration=duration_sec)

        has_audio = mixed_audio_24k is not None and mixed_audio_24k.size > 0
        if has_audio:
            audio_clip = AudioArrayClip(mixed_audio_24k, fps=AUDIO_SAMPLE_RATE)
            if is_moviepy_v2:
                video_clip = video_clip.with_audio(audio_clip)
            else:
                video_clip = video_clip.set_audio(audio_clip)

        encode_threads = min(8, max(2, os.cpu_count() or 4))
        logger.info(
            "Starting H.264/AAC composite for session %s -> %s "
            "(%dx%d @ %dfps, duration=%.2fs, audio_24k=%s, threads=%d)",
            manifest.session_id,
            output_mp4_path,
            CANVAS_WIDTH,
            CANVAS_HEIGHT,
            OUTPUT_FPS,
            duration_sec,
            has_audio,
            encode_threads,
        )

        write_kwargs: dict = {
            "fps": OUTPUT_FPS,
            "codec": "libx264",
            "preset": "ultrafast",
            "threads": encode_threads,
            "ffmpeg_params": [
                "-crf",
                "28",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
            ],
            "logger": None,
        }
        if has_audio:
            write_kwargs.update(
                {
                    "audio": True,
                    "audio_codec": "aac",
                    "audio_bitrate": "96k",
                    "audio_fps": AUDIO_SAMPLE_RATE,
                }
            )
        else:
            write_kwargs["audio"] = False

        video_clip.write_videofile(str(output_mp4_path), **write_kwargs)

        elapsed = time.perf_counter() - started
        file_size = output_mp4_path.stat().st_size if output_mp4_path.exists() else 0
        logger.info(
            "Completed composite for session %s in %.2fs (size=%d bytes, duration=%.2fs)",
            manifest.session_id,
            elapsed,
            file_size,
            duration_sec,
        )

        return {
            "status": "ready",
            "session_id": manifest.session_id,
            "output_path": str(output_mp4_path),
            "width": CANVAS_WIDTH,
            "height": CANVAS_HEIGHT,
            "fps": OUTPUT_FPS,
            "audio_fps": AUDIO_SAMPLE_RATE if has_audio else None,
            "duration_sec": round(duration_sec, 3),
            "file_size_bytes": file_size,
            "elapsed_sec": round(elapsed, 3),
        }

    finally:
        # Close all OpenCV and MoviePy handles BEFORE removing temp files
        # (prevents Windows file-lock PermissionError during rmtree).
        if audio_clip is not None:
            try:
                audio_clip.close()
            except Exception:
                pass
        if video_clip is not None:
            try:
                video_clip.close()
            except Exception:
                pass
        if agent_reader is not None:
            agent_reader.close()
        if applicant_reader is not None:
            applicant_reader.close()


# ---------------------------------------------------------------------------
# Public async API
# ---------------------------------------------------------------------------

async def _notify_status(
    callback: Optional[Callable[[str, Optional[str]], None]],
    status: str,
    detail: Optional[str] = None,
) -> None:
    """Invoke `on_status_change` safely (supporting both sync and async callbacks)."""
    if callback is None:
        return
    try:
        result = callback(status, detail)
        if inspect.isawaitable(result):
            await result
    except Exception as exc:
        logger.warning("on_status_change(%s) callback raised: %s", status, exc)


async def composite_session_recording(
    manifest: BufferManifest,
    output_mp4_path: Path,
    on_status_change: Optional[Callable[[str, Optional[str]], None]] = None,
    brand_name: str = DEFAULT_BRAND_NAME,
) -> dict:
    """
    Asynchronously composite a dual-stream Personal Discussion recording into
    a single `768x432` @ `15 FPS` H.264/AAC MP4 file.

    - Runs all OpenCV + MoviePy encoding inside `asyncio.to_thread` so the
      FastAPI event loop is never blocked.
    - If `not manifest.dual_stream_active` or either stream file is missing or
      empty, skips compositing cleanly, invokes `on_status_change("skipped", reason)`,
      deletes `manifest.temp_dir`, and returns `{"status": "skipped", "reason": ...}`.
    """
    output_mp4_path = Path(output_mp4_path)

    skip_reason, agent_video_file, agent_image_entries = _validate_manifest_streams(
        manifest
    )
    if skip_reason is not None:
        logger.info(
            "Skipping video compositing for session %s: %s",
            manifest.session_id,
            skip_reason,
        )
        await _notify_status(on_status_change, "skipped", skip_reason)
        await asyncio.to_thread(_cleanup_temp_dir, manifest.temp_dir, manifest.session_id)
        return {
            "status": "skipped",
            "session_id": manifest.session_id,
            "reason": skip_reason,
        }

    await _notify_status(on_status_change, "processing", None)

    try:
        result = await asyncio.to_thread(
            _composite_sync,
            manifest,
            output_mp4_path,
            agent_video_file,
            agent_image_entries,
            brand_name,
        )
        await _notify_status(on_status_change, "ready", None)
        return result
    except Exception as exc:
        logger.exception(
            "Video compositing failed for session %s: %s", manifest.session_id, exc
        )
        await _notify_status(on_status_change, "failed", str(exc))
        return {
            "status": "failed",
            "session_id": manifest.session_id,
            "reason": str(exc),
        }
    finally:
        await asyncio.to_thread(_cleanup_temp_dir, manifest.temp_dir, manifest.session_id)
