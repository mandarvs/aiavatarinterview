import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Loader2, Radio, WifiOff, Volume2 } from 'lucide-react';
import { AgentConnectionState } from '../types/interview';
import { AgentPcmAudioPlayer, base64ToUint8Array } from '../utils/audioMedia';

export interface AgentVideoStageHandle {
  enqueueMedia: (mimeType: string, base64Data: string) => void;
  handleInterrupted: () => void;
  setAudioOutputDevice: (deviceId: string) => Promise<void>;
  resetMedia: () => void;
}

interface AgentVideoStageProps {
  brandName?: string;
  connectionState: AgentConnectionState;
  agentSpeaking: boolean;
  onAgentVideoActive?: (active: boolean) => void;
}

const MSE_MP4_CODECS = [
  'video/mp4; codecs="avc1.42c01f, mp4a.40.2"',
  'video/mp4; codecs="avc1.42E01E, mp4a.40.2"',
  'video/mp4; codecs="avc1.64001F, mp4a.40.2"',
  'video/mp4; codecs="avc1.4D401E, mp4a.40.2"',
  'video/mp4; codecs="avc1.42c01f"',
  'video/mp4; codecs="avc1.42E01E"',
  'video/mp4',
];

function isFtypInitSegment(bytes: Uint8Array): boolean {
  return (
    bytes.byteLength >= 8 &&
    bytes[4] === 0x66 && // f
    bytes[5] === 0x74 && // t
    bytes[6] === 0x79 && // y
    bytes[7] === 0x70    // p
  );
}

function getSupportedMseCodec(): string | null {
  if (typeof window === 'undefined' || typeof MediaSource === 'undefined') {
    return null;
  }
  for (const codec of MSE_MP4_CODECS) {
    if (MediaSource.isTypeSupported(codec)) {
      return codec;
    }
  }
  return null;
}

export const AgentVideoStage = forwardRef<AgentVideoStageHandle, AgentVideoStageProps>(
  ({ brandName = 'My Finance', connectionState, agentSpeaking, onAgentVideoActive }, ref) => {
    const agentVideoRef = useRef<HTMLVideoElement | null>(null);
    const audioPlayerRef = useRef<AgentPcmAudioPlayer | null>(null);

    // MediaSource / SourceBuffer refs
    const mediaSourceRef = useRef<MediaSource | null>(null);
    const mediaSourceUrlRef = useRef<string | null>(null);
    const sourceBufferRef = useRef<SourceBuffer | null>(null);
    const mseQueueRef = useRef<Uint8Array[]>([]);
    const initSegmentRef = useRef<Uint8Array | null>(null);
    const mseActiveRef = useRef<boolean>(false);
    const mseFailedRef = useRef<boolean>(false);

    // Blob-queue fallback refs
    const blobQueueRef = useRef<string[]>([]);
    const playingBlobRef = useRef<boolean>(false);
    const activeBlobUrlRef = useRef<string | null>(null);

    const [hasVideoFrame, setHasVideoFrame] = useState(false);

    const markVideoActive = () => {
      if (!hasVideoFrame) {
        setHasVideoFrame(true);
        onAgentVideoActive?.(true);
      }
    };

    const cleanupMse = () => {
      mseQueueRef.current = [];
      mseActiveRef.current = false;
      const sb = sourceBufferRef.current;
      const ms = mediaSourceRef.current;
      if (sb && ms && ms.readyState === 'open') {
        try {
          if (!sb.updating) {
            sb.abort();
          }
        } catch {
          // Ignore teardown errors
        }
      }
      sourceBufferRef.current = null;
      if (mediaSourceRef.current) {
        try {
          if (mediaSourceRef.current.readyState === 'open') {
            mediaSourceRef.current.endOfStream();
          }
        } catch {
          // Ignore teardown errors
        }
        mediaSourceRef.current = null;
      }
      if (mediaSourceUrlRef.current) {
        URL.revokeObjectURL(mediaSourceUrlRef.current);
        mediaSourceUrlRef.current = null;
      }
    };

    const cleanupBlobQueue = () => {
      for (const url of blobQueueRef.current) {
        URL.revokeObjectURL(url);
      }
      blobQueueRef.current = [];
      if (activeBlobUrlRef.current) {
        URL.revokeObjectURL(activeBlobUrlRef.current);
        activeBlobUrlRef.current = null;
      }
      playingBlobRef.current = false;
    };

    const flushMseQueue = () => {
      const sb = sourceBufferRef.current;
      const ms = mediaSourceRef.current;
      const videoEl = agentVideoRef.current;
      if (!sb || !ms || ms.readyState !== 'open' || sb.updating) return;

      // Manage buffered ranges across multi-turn fMP4 fragments so playback never stalls
      if (videoEl && sb.buffered.length > 0) {
        const firstStart = sb.buffered.start(0);
        const lastRangeIdx = sb.buffered.length - 1;
        const lastStart = sb.buffered.start(lastRangeIdx);
        const lastEnd = sb.buffered.end(lastRangeIdx);

        // Jump across inter-turn timestamp gaps so <video> never pauses when Turn N+1 begins
        if (videoEl.currentTime < lastStart - 0.05) {
          try {
            videoEl.currentTime = lastStart + 0.01;
          } catch {
            // Ignore seek race
          }
        }

        // Trim old buffered media ONLY when >14s behind currentTime (prevents infinite remove loop)
        if (videoEl.currentTime - firstStart > 14 && lastEnd - firstStart > 18) {
          try {
            sb.remove(firstStart, Math.max(firstStart + 1, videoEl.currentTime - 8));
            return;
          } catch {
            // Ignore trim errors
          }
        }

        // Keep live edge tight if playback drifts behind by > 2.5 seconds
        if (lastEnd - videoEl.currentTime > 2.5 && !videoEl.paused) {
          try {
            videoEl.currentTime = Math.max(lastStart, lastEnd - 0.25);
          } catch {
            // Ignore seek race
          }
        }

        // Automatically resume playback when new fragments arrive after an inter-turn pause
        if (videoEl.paused && lastEnd > videoEl.currentTime + 0.02) {
          void videoEl.play().catch(() => {});
        }
      }

      const next = mseQueueRef.current.shift();
      if (!next) return;
      try {
        const copy = new Uint8Array(next.byteLength);
        copy.set(next);
        sb.appendBuffer(copy);
        if (videoEl) {
          videoEl.muted = false;
          if (videoEl.paused) {
            void videoEl.play().catch(() => {});
          }
        }
      } catch {
        // Recover MSE using cached ftyp+moov init segment before falling back to blob queue
        const cachedInit = initSegmentRef.current;
        if (cachedInit && !isFtypInitSegment(next)) {
          cleanupMse();
          mseQueueRef.current.push(cachedInit, next);
          initMseIfNeeded();
        } else {
          mseFailedRef.current = true;
          cleanupMse();
          enqueueBlobFallback(next, 'video/mp4');
        }
      }
    };

    const initMseIfNeeded = () => {
      if (mseFailedRef.current || mseActiveRef.current) return;
      const videoEl = agentVideoRef.current;
      const codec = getSupportedMseCodec();
      if (!videoEl || !codec) {
        mseFailedRef.current = true;
        return;
      }

      try {
        const ms = new MediaSource();
        mediaSourceRef.current = ms;
        mseActiveRef.current = true;
        const objectUrl = URL.createObjectURL(ms);
        mediaSourceUrlRef.current = objectUrl;
        videoEl.muted = false;
        videoEl.src = objectUrl;

        ms.addEventListener(
          'sourceopen',
          () => {
            if (mediaSourceRef.current !== ms) return;
            try {
              const sb = ms.addSourceBuffer(codec);
              sb.mode = 'sequence';
              sourceBufferRef.current = sb;
              sb.addEventListener('updateend', flushMseQueue);
              sb.addEventListener('error', () => {
                cleanupMse();
              });
              flushMseQueue();
            } catch {
              mseFailedRef.current = true;
              cleanupMse();
            }
          },
          { once: true }
        );

        void videoEl.play().catch(() => {
          // Autoplay may wait for first frame
        });
      } catch {
        mseFailedRef.current = true;
        cleanupMse();
      }
    };

    const playNextBlob = () => {
      const videoEl = agentVideoRef.current;
      if (!videoEl) return;
      const nextUrl = blobQueueRef.current.shift();
      if (!nextUrl) {
        playingBlobRef.current = false;
        return;
      }
      if (activeBlobUrlRef.current) {
        URL.revokeObjectURL(activeBlobUrlRef.current);
      }
      activeBlobUrlRef.current = nextUrl;
      playingBlobRef.current = true;
      videoEl.src = nextUrl;
      videoEl.onended = () => {
        playNextBlob();
      };
      videoEl.onerror = () => {
        playNextBlob();
      };
      void videoEl.play().catch(() => {
        playNextBlob();
      });
    };

    const enqueueBlobFallback = (bytes: Uint8Array, mimeType: string) => {
      const copy = new Uint8Array(bytes.byteLength);
      copy.set(bytes);
      const blob = new Blob([copy.buffer], { type: mimeType || 'video/mp4' });
      const url = URL.createObjectURL(blob);
      blobQueueRef.current.push(url);
      if (!playingBlobRef.current) {
        playNextBlob();
      }
    };

    useEffect(() => {
      audioPlayerRef.current = new AgentPcmAudioPlayer(24000);
      return () => {
        audioPlayerRef.current?.close();
        audioPlayerRef.current = null;
        cleanupMse();
        cleanupBlobQueue();
      };
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useImperativeHandle(ref, () => ({
      enqueueMedia(mimeType: string, base64Data: string) {
        if (!base64Data) return;
        const normalizedMime = mimeType.toLowerCase();
        const bytes = base64ToUint8Array(base64Data);

        if (normalizedMime.startsWith('audio/pcm')) {
          audioPlayerRef.current?.enqueuePcm16(bytes);
          return;
        }

        if (normalizedMime.startsWith('video/')) {
          markVideoActive();
          // Cache the DASH fMP4 ftyp+moov init segment for clean MSE recovery
          if (isFtypInitSegment(bytes)) {
            const initCopy = new Uint8Array(bytes.byteLength);
            initCopy.set(bytes);
            initSegmentRef.current = initCopy;
          }
          if (!mseFailedRef.current) {
            initMseIfNeeded();
            if (!mseFailedRef.current) {
              mseQueueRef.current.push(bytes);
              flushMseQueue();
              return;
            }
          }
          enqueueBlobFallback(bytes, mimeType);
        }
      },

      handleInterrupted() {
        // Immediately clear queued audio & video on barge-in
        audioPlayerRef.current?.clearQueue();
        mseQueueRef.current = [];
        cleanupBlobQueue();
        const sb = sourceBufferRef.current;
        const videoEl = agentVideoRef.current;
        if (sb && !sb.updating && videoEl && sb.buffered.length > 0) {
          try {
            const end = sb.buffered.end(sb.buffered.length - 1);
            if (end > videoEl.currentTime + 0.15) {
              videoEl.currentTime = Math.max(0, end - 0.05);
            }
          } catch {
            // Ignore seek errors on interrupt
          }
        }
      },

      async setAudioOutputDevice(deviceId: string) {
        await audioPlayerRef.current?.setSinkId(deviceId);
        const videoEl = agentVideoRef.current as
          | (HTMLVideoElement & { setSinkId?: (id: string) => Promise<void> })
          | null;
        if (videoEl && typeof videoEl.setSinkId === 'function' && deviceId) {
          try {
            await videoEl.setSinkId(deviceId);
          } catch {
            // Ignore unsupported sink selection
          }
        }
      },

      resetMedia() {
        audioPlayerRef.current?.clearQueue();
        cleanupMse();
        cleanupBlobQueue();
        mseFailedRef.current = false;
        setHasVideoFrame(false);
      },
    }));

    return (
      <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        {/* Stage Header */}
        <div className="flex shrink-0 items-center justify-between border-b border-slate-100 bg-slate-50/80 px-4 py-2">
          <div className="flex items-center gap-2">
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                connectionState === 'connected'
                  ? 'bg-emerald-500'
                  : connectionState === 'connecting' || connectionState === 'reconnecting'
                  ? 'animate-pulse bg-amber-500'
                  : 'bg-slate-300'
              }`}
            />
            <span className="text-xs font-bold text-brand-navy">
              AI Credit Manager — {brandName}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {agentSpeaking && (
              <span className="inline-flex items-center gap-1 rounded-full bg-brand-gold-light px-2.5 py-0.5 text-[11px] font-semibold text-brand-navy">
                <Volume2 className="h-3 w-3 text-brand-gold-dark" />
                Speaking
              </span>
            )}
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600">
              <Radio className="h-3 w-3 text-brand-navy" />
              Live Video Stage
            </span>
          </div>
        </div>

        {/* GEMINI.md Guardrail #2: relative flex-1 min-h-0 overflow-hidden parent + absolute inset-0 w-full h-full object-contain object-center video */}
        <div className="relative flex-1 min-h-0 overflow-hidden bg-slate-950">
          <video
            ref={agentVideoRef}
            autoPlay
            playsInline
            className="absolute inset-0 w-full h-full object-contain object-center"
          />

          {/* Overlay when waiting for first video frame or disconnected */}
          {!hasVideoFrame && (
            <div className="absolute inset-0 flex flex-col items-center justify-center bg-gradient-to-b from-slate-900 to-slate-950 p-6 text-center text-white">
              {connectionState === 'error' || connectionState === 'disconnected' ? (
                <>
                  <WifiOff className="mb-3 h-10 w-10 text-rose-400" />
                  <p className="text-sm font-semibold">Live Agent Stream Disconnected</p>
                  <p className="mt-1 text-xs text-slate-400">
                    The discussion stream is currently offline.
                  </p>
                </>
              ) : (
                <>
                  <Loader2 className="mb-3 h-9 w-9 animate-spin text-brand-gold" />
                  <p className="text-sm font-semibold">
                    Connecting to {brandName} AI Credit Manager...
                  </p>
                  <p className="mt-1 max-w-sm text-xs text-slate-400">
                    Initializing real-time bidirectional video &amp; 24 kHz audio stream.
                  </p>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    );
  }
);

AgentVideoStage.displayName = 'AgentVideoStage';
