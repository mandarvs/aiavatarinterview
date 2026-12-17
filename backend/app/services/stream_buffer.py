"""
Session Stream Buffer for Dual-Stream Personal Discussion Recording.

This module provides low-overhead, thread-safe disk buffering of live interview
media streams so that active WebSocket calls incur minimal CPU and memory load:
  1. Agent video chunks (Gemini Live Avatar fragmented MP4 or image frames)
  2. Agent 24 kHz 16-bit mono PCM audio with timeline offset markers
  3. Applicant 400 kbps WebM video/audio chunks from browser MediaRecorder

Dual-Stream Gate:
Recording transitions to active ONLY when `recording_enabled` is True AND both
the agent video stream and the applicant video stream are connected. If either
stream never connects, `close()` emits a `BufferManifest` with
`dual_stream_active=False` and a descriptive `skip_reason` so the downstream
compositor cleanly skips encoding and reclaims temp storage.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Optional, TextIO

logger = logging.getLogger(__name__)


# Mapping from common MIME types to file extensions for agent video buffering.
_MIME_TO_EXT: dict[str, str] = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


@dataclass
class BufferManifest:
    """
    Immutable summary of all buffered media artifacts produced by a session.

    Passed directly from `SessionStreamBuffer.close()` into
    `video_compositor.composite_session_recording(...)`.
    """

    session_id: str
    temp_dir: Path
    agent_video_dir: Path
    agent_video_index_path: Path
    agent_audio_pcm_path: Path
    applicant_webm_path: Path
    applicant_index_path: Path
    dual_stream_active: bool
    skip_reason: Optional[str]
    recording_start_ts: Optional[float]
    recording_end_ts: Optional[float]


def _normalize_mime(mime_type: str) -> str:
    """Strip codec parameters (e.g. 'video/mp4; codecs=avc1') to base MIME."""
    return (mime_type or "").split(";", 1)[0].strip().lower()


class SessionStreamBuffer:
    """
    Thread-safe local disk buffer for a single Personal Discussion session.

    All append methods perform simple sequential writes so the FastAPI event
    loop and WebSocket handlers stay responsive under live audio/video traffic.
    """

    def __init__(
        self,
        session_id: str,
        temp_root: Path,
        recording_enabled: bool = True,
    ) -> None:
        self.session_id = session_id
        self.temp_root = Path(temp_root)
        self.recording_enabled = bool(recording_enabled)

        # Resolve per-session temp directory layout.
        self.temp_dir = self.temp_root / self.session_id
        self.agent_video_dir = self.temp_dir / "agent_video"
        self.agent_video_index_path = self.temp_dir / "agent_video_index.jsonl"
        self.agent_audio_pcm_path = self.temp_dir / "agent_audio_24k.pcm"
        # Companion JSONL index storing wall-clock offsets for each PCM write
        # so silence gaps between agent speaking turns are preserved accurately.
        self.agent_audio_index_path = self.temp_dir / "agent_audio_index.jsonl"
        self.applicant_webm_path = self.temp_dir / "applicant_stream.webm"
        self.applicant_index_path = self.temp_dir / "applicant_index.jsonl"

        # Create temp directories up front so paths are always valid.
        self.agent_video_dir.mkdir(parents=True, exist_ok=True)

        # Concurrency guard: /ws/interview and /ws/recording write concurrently.
        self._lock = threading.RLock()

        # Connection gate flags.
        self._agent_video_connected: bool = False
        self._applicant_video_connected: bool = False

        # Recording lifecycle flags & timing references.
        self._recording_active: bool = False
        self._closed: bool = False
        self._recording_start_ts: Optional[float] = None
        self._recording_start_mono: Optional[float] = None
        self._recording_end_ts: Optional[float] = None

        # Open file handles (lazily initialized on start_recording).
        self._agent_video_stream_fh: Optional[BinaryIO] = None
        self._agent_video_stream_filename: Optional[str] = None
        self._agent_video_index_fh: Optional[TextIO] = None
        self._agent_audio_pcm_fh: Optional[BinaryIO] = None
        self._agent_audio_index_fh: Optional[TextIO] = None
        self._applicant_webm_fh: Optional[BinaryIO] = None
        self._applicant_index_fh: Optional[TextIO] = None

        # Running counters for diagnostics and byte-offset indexing.
        self._agent_video_seq: int = 0
        self._agent_video_bytes: int = 0
        self._agent_audio_seq: int = 0
        self._agent_audio_bytes: int = 0
        self._applicant_webm_seq: int = 0
        self._applicant_webm_bytes: int = 0

        logger.info(
            "Initialized SessionStreamBuffer session_id=%s recording_enabled=%s temp_dir=%s",
            self.session_id,
            self.recording_enabled,
            self.temp_dir,
        )

    # ------------------------------------------------------------------
    # Dual-stream connection gating
    # ------------------------------------------------------------------

    def mark_agent_video_connected(self, connected: bool = True) -> None:
        """Mark whether the Gemini Live Avatar video stream is connected."""
        with self._lock:
            prev = self._agent_video_connected
            self._agent_video_connected = bool(connected)
            if prev != self._agent_video_connected:
                logger.info(
                    "Session %s agent_video_connected=%s (dual_stream_ready=%s)",
                    self.session_id,
                    self._agent_video_connected,
                    self.is_dual_stream_ready(),
                )

    def mark_applicant_video_connected(self, connected: bool) -> None:
        """Mark whether the applicant's webcam video stream is connected."""
        with self._lock:
            prev = self._applicant_video_connected
            self._applicant_video_connected = bool(connected)
            if prev != self._applicant_video_connected:
                logger.info(
                    "Session %s applicant_video_connected=%s (dual_stream_ready=%s)",
                    self.session_id,
                    self._applicant_video_connected,
                    self.is_dual_stream_ready(),
                )

    def is_dual_stream_ready(self) -> bool:
        """
        Return True ONLY when BOTH agent video and applicant video streams
        are connected and active.
        """
        with self._lock:
            return self._agent_video_connected and self._applicant_video_connected

    def start_recording(self) -> bool:
        """
        Transition to active disk buffering if and only if recording is enabled
        and both video streams are connected.

        Returns True when recording is active (including idempotent calls).
        """
        with self._lock:
            if self._closed:
                logger.warning(
                    "Session %s start_recording ignored: buffer already closed",
                    self.session_id,
                )
                return False

            if self._recording_active:
                return True

            if not self.recording_enabled:
                logger.info(
                    "Session %s start_recording blocked: recording_enabled=False",
                    self.session_id,
                )
                return False

            if not self.is_dual_stream_ready():
                logger.info(
                    "Session %s start_recording waiting: agent=%s applicant=%s",
                    self.session_id,
                    self._agent_video_connected,
                    self._applicant_video_connected,
                )
                return False

            # Open append-only file handles with buffered I/O to minimize syscalls.
            self._agent_video_index_fh = open(
                self.agent_video_index_path, "w", encoding="utf-8"
            )
            self._agent_audio_pcm_fh = open(self.agent_audio_pcm_path, "wb")
            self._agent_audio_index_fh = open(
                self.agent_audio_index_path, "w", encoding="utf-8"
            )
            self._applicant_webm_fh = open(self.applicant_webm_path, "wb")
            self._applicant_index_fh = open(
                self.applicant_index_path, "w", encoding="utf-8"
            )

            self._recording_start_ts = time.time()
            self._recording_start_mono = time.monotonic()
            self._recording_active = True

            logger.info(
                "Session %s dual-stream recording STARTED at ts=%.3f",
                self.session_id,
                self._recording_start_ts,
            )
            return True

    # ------------------------------------------------------------------
    # Low-overhead sequential stream appenders
    # ------------------------------------------------------------------

    def _current_offset_sec(self) -> float:
        """Compute monotonic elapsed seconds since recording started."""
        if self._recording_start_mono is None:
            return 0.0
        return max(0.0, time.monotonic() - self._recording_start_mono)

    def append_agent_video(self, chunk: bytes, mime_type: str) -> None:
        """
        Buffer an incoming agent video chunk with wall-clock offset metadata.

        - For container video streams (`video/mp4`, `video/webm`, etc.), chunks
          are appended sequentially to a single file (`agent_stream.<ext>`) so
          fragmented MP4 (fMP4) init + media segments remain contiguous for
          FFmpeg/OpenCV decoding with minimal syscall overhead.
        - For discrete image frames (`image/jpeg`, `image/png`, etc.), each
          frame is written as `frame_XXXXXX.<ext>` with its exact timestamp in
          `agent_video_index.jsonl`.
        """
        if not chunk:
            return

        with self._lock:
            if not self._recording_active or self._closed:
                return

            base_mime = _normalize_mime(mime_type)
            ext = _MIME_TO_EXT.get(base_mime, ".bin")
            offset_sec = self._current_offset_sec()
            wall_ts = time.time()
            seq = self._agent_video_seq
            self._agent_video_seq += 1

            if base_mime.startswith("image/"):
                # Discrete image frame: store individually for timestamped lookup.
                filename = f"frame_{seq:06d}{ext}"
                frame_path = self.agent_video_dir / filename
                frame_path.write_bytes(chunk)
                byte_offset = 0
            else:
                # Continuous video stream (e.g., Gemini Live Avatar fMP4).
                if self._agent_video_stream_fh is None:
                    filename = f"agent_stream{ext}"
                    self._agent_video_stream_filename = filename
                    self._agent_video_stream_fh = open(
                        self.agent_video_dir / filename, "wb"
                    )
                else:
                    filename = self._agent_video_stream_filename or f"agent_stream{ext}"

                byte_offset = self._agent_video_bytes
                self._agent_video_stream_fh.write(chunk)

            self._agent_video_bytes += len(chunk)

            if self._agent_video_index_fh is not None:
                entry = {
                    "seq": seq,
                    "offset_sec": round(offset_sec, 4),
                    "wall_ts": round(wall_ts, 4),
                    "byte_offset": byte_offset,
                    "size": len(chunk),
                    "mime_type": base_mime or mime_type,
                    "file": filename,
                }
                self._agent_video_index_fh.write(json.dumps(entry) + "\n")

            if seq == 0 or seq % 250 == 0:
                logger.debug(
                    "Session %s buffered agent_video seq=%d mime=%s total_bytes=%d offset=%.2fs",
                    self.session_id,
                    seq,
                    base_mime,
                    self._agent_video_bytes,
                    offset_sec,
                )

    def append_agent_audio_24k(self, pcm_bytes: bytes) -> None:
        """
        Append raw 24 kHz 16-bit signed little-endian mono PCM bytes directly
        to `agent_audio_24k.pcm` and record a timestamp marker in
        `agent_audio_index.jsonl`.
        """
        if not pcm_bytes:
            return

        with self._lock:
            if not self._recording_active or self._closed:
                return
            if self._agent_audio_pcm_fh is None:
                return

            offset_sec = self._current_offset_sec()
            wall_ts = time.time()
            seq = self._agent_audio_seq
            self._agent_audio_seq += 1

            byte_offset = self._agent_audio_bytes
            self._agent_audio_pcm_fh.write(pcm_bytes)
            self._agent_audio_bytes += len(pcm_bytes)

            if self._agent_audio_index_fh is not None:
                entry = {
                    "seq": seq,
                    "offset_sec": round(offset_sec, 4),
                    "wall_ts": round(wall_ts, 4),
                    "byte_offset": byte_offset,
                    "size": len(pcm_bytes),
                }
                self._agent_audio_index_fh.write(json.dumps(entry) + "\n")

    def append_applicant_webm(self, chunk: bytes) -> None:
        """
        Append incoming 400 kbps MediaRecorder WebM bytes to
        `applicant_stream.webm` with a timeline entry in `applicant_index.jsonl`.
        """
        if not chunk:
            return

        with self._lock:
            if not self._recording_active or self._closed:
                return
            if self._applicant_webm_fh is None:
                return

            offset_sec = self._current_offset_sec()
            wall_ts = time.time()
            seq = self._applicant_webm_seq
            self._applicant_webm_seq += 1

            byte_offset = self._applicant_webm_bytes
            self._applicant_webm_fh.write(chunk)
            self._applicant_webm_bytes += len(chunk)

            if self._applicant_index_fh is not None:
                entry = {
                    "seq": seq,
                    "offset_sec": round(offset_sec, 4),
                    "wall_ts": round(wall_ts, 4),
                    "byte_offset": byte_offset,
                    "size": len(chunk),
                }
                self._applicant_index_fh.write(json.dumps(entry) + "\n")

            if seq == 0 or seq % 100 == 0:
                logger.debug(
                    "Session %s buffered applicant_webm seq=%d total_bytes=%d offset=%.2fs",
                    self.session_id,
                    seq,
                    self._applicant_webm_bytes,
                    offset_sec,
                )

    # ------------------------------------------------------------------
    # Teardown & manifest creation
    # ------------------------------------------------------------------

    def _close_handle(self, handle: Optional[BinaryIO | TextIO], label: str) -> None:
        """Safely flush and close a single file handle without raising."""
        if handle is None:
            return
        try:
            handle.flush()
            handle.close()
        except Exception as exc:  # pragma: no cover - defensive OS cleanup
            logger.warning(
                "Session %s failed closing %s handle: %s",
                self.session_id,
                label,
                exc,
            )

    def _compute_skip_reason(self) -> Optional[str]:
        """Return a human-readable skip reason if dual-stream recording never ran."""
        if not self.recording_enabled:
            return "Recording disabled for this session"
        if not self._recording_active:
            if not self._agent_video_connected and not self._applicant_video_connected:
                return "Neither agent nor applicant video stream connected"
            if not self._agent_video_connected:
                return "Agent video stream never connected"
            if not self._applicant_video_connected:
                return "Applicant video stream never connected"
            return "Dual-stream recording was never started"
        return None

    def close(self) -> BufferManifest:
        """
        Flush and close all file handles cleanly and return a `BufferManifest`.

        Safe to call multiple times (idempotent).
        """
        with self._lock:
            if not self._closed:
                if self._recording_active and self._recording_end_ts is None:
                    self._recording_end_ts = time.time()

                self._close_handle(self._agent_video_stream_fh, "agent_video_stream")
                self._close_handle(self._agent_video_index_fh, "agent_video_index")
                self._close_handle(self._agent_audio_pcm_fh, "agent_audio_pcm")
                self._close_handle(self._agent_audio_index_fh, "agent_audio_index")
                self._close_handle(self._applicant_webm_fh, "applicant_webm")
                self._close_handle(self._applicant_index_fh, "applicant_index")

                self._agent_video_stream_fh = None
                self._agent_video_index_fh = None
                self._agent_audio_pcm_fh = None
                self._agent_audio_index_fh = None
                self._applicant_webm_fh = None
                self._applicant_index_fh = None
                self._closed = True

                logger.info(
                    "Closed SessionStreamBuffer session_id=%s dual_stream_active=%s "
                    "agent_video_bytes=%d agent_audio_bytes=%d applicant_webm_bytes=%d",
                    self.session_id,
                    self._recording_active,
                    self._agent_video_bytes,
                    self._agent_audio_bytes,
                    self._applicant_webm_bytes,
                )

            skip_reason = self._compute_skip_reason()
            dual_active = self._recording_active and skip_reason is None

            return BufferManifest(
                session_id=self.session_id,
                temp_dir=self.temp_dir,
                agent_video_dir=self.agent_video_dir,
                agent_video_index_path=self.agent_video_index_path,
                agent_audio_pcm_path=self.agent_audio_pcm_path,
                applicant_webm_path=self.applicant_webm_path,
                applicant_index_path=self.applicant_index_path,
                dual_stream_active=dual_active,
                skip_reason=skip_reason,
                recording_start_ts=self._recording_start_ts,
                recording_end_ts=self._recording_end_ts,
            )
