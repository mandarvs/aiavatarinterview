import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle } from 'lucide-react';
import {
  AgentConnectionState,
  AppConfig,
  EMPTY_TOKEN_USAGE,
  FinancialValidationResult,
  InterviewLanguage,
  PreCallSetupResult,
  QaEntry,
  RecordingState,
  RiskFlag,
  SessionCompletePayload,
  TokenUsageSnapshot,
  TranscriptLine,
} from '../types/interview';
import {
  buildWsUrl,
  createSession,
  fetchAppConfig,
  normalizeFinancialValidation,
  normalizeQaEntry,
  normalizeRiskFlag,
  normalizeTokenUsage,
  normalizeTranscriptLine,
} from '../services/api';
import { selectPreferredWebmMimeType } from '../utils/audioMedia';
import { HeaderBar } from '../components/HeaderBar';
import { PreCallSetup } from '../components/PreCallSetup';
import { AgentVideoStage, AgentVideoStageHandle } from '../components/AgentVideoStage';
import { ApplicantVideoPane } from '../components/ApplicantVideoPane';
import { TelemetryProgressDock } from '../components/TelemetryProgressDock';
import { CaptionBar } from '../components/CaptionBar';
import { ActionDock } from '../components/ActionDock';
import { SessionCompleteModal } from '../components/SessionCompleteModal';

export const InterviewPage: React.FC = () => {
  const navigate = useNavigate();

  // Phase: setup -> active
  const [phase, setPhase] = useState<'setup' | 'active'>('setup');
  const [isStarting, setIsStarting] = useState(false);
  const [setupError, setSetupError] = useState<string | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);

  // Dynamic app config from backend /api/config
  const [appConfig, setAppConfig] = useState<AppConfig>({});
  const appConfigRef = useRef<AppConfig>({});

  // Session state
  const [sessionId, setSessionId] = useState<string>('');
  const [language, setLanguage] = useState<InterviewLanguage>('en-in');
  const [connectionState, setConnectionState] = useState<AgentConnectionState>('idle');
  const [agentSpeaking, setAgentSpeaking] = useState(false);
  const [rttMs, setRttMs] = useState<number | null>(null);
  const [callDurationSec, setCallDurationSec] = useState(0);

  // Recording state
  const [recordingState, setRecordingState] = useState<RecordingState>('disabled');
  const [recordingDurationSec, setRecordingDurationSec] = useState(0);
  const recordingEnabledRef = useRef(false);

  // Local media controls
  const [localStream, setLocalStream] = useState<MediaStream | null>(null);
  const [micMuted, setMicMuted] = useState(false);
  const [cameraMuted, setCameraMuted] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [audioOutputDevices, setAudioOutputDevices] = useState<MediaDeviceInfo[]>([]);
  const [selectedAudioOutputId, setSelectedAudioOutputId] = useState<string>('');

  // Telemetry state
  const [qaEntries, setQaEntries] = useState<QaEntry[]>([]);
  const [riskFlags, setRiskFlags] = useState<RiskFlag[]>([]);
  const [financialValidation, setFinancialValidation] =
    useState<FinancialValidationResult | null>(null);
  const [tokenUsage, setTokenUsage] = useState<TokenUsageSnapshot>(EMPTY_TOKEN_USAGE);
  const [transcriptLines, setTranscriptLines] = useState<TranscriptLine[]>([]);

  // Completion modal
  const [completeModalOpen, setCompleteModalOpen] = useState(false);
  const [isManualEndPrompt, setIsManualEndPrompt] = useState(false);
  const [completePayload, setCompletePayload] = useState<SessionCompletePayload | null>(null);

  // Refs for streaming resources
  const agentStageRef = useRef<AgentVideoStageHandle | null>(null);
  const interviewWsRef = useRef<WebSocket | null>(null);
  const recordingWsRef = useRef<WebSocket | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const localStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const workletNodeRef = useRef<AudioWorkletNode | null>(null);
  const frameIntervalRef = useRef<number | null>(null);
  const pingIntervalRef = useRef<number | null>(null);
  const callTimerRef = useRef<number | null>(null);
  const recTimerRef = useRef<number | null>(null);
  const sessionStartMsRef = useRef<number>(Date.now());
  const micMutedRef = useRef<boolean>(false);
  const cameraMutedRef = useRef<boolean>(false);
  const pausedForModalRef = useRef<boolean>(false);
  const hiddenCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const hiddenVideoRef = useRef<HTMLVideoElement | null>(null);

  const sendInterviewJson = useCallback((payload: Record<string, unknown>) => {
    const ws = interviewWsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
    }
  }, []);

  const stopRecordingPipeline = useCallback(() => {
    if (recTimerRef.current !== null) {
      window.clearInterval(recTimerRef.current);
      recTimerRef.current = null;
    }

    const recorder = mediaRecorderRef.current;
    if (recorder && recorder.state !== 'inactive') {
      try {
        recorder.stop();
      } catch {
        // Ignore stop errors
      }
    }
    mediaRecorderRef.current = null;

    const recWs = recordingWsRef.current;
    if (recWs) {
      try {
        if (recWs.readyState === WebSocket.OPEN) {
          recWs.send(JSON.stringify({ type: 'recording_stop' }));
        }
        recWs.close();
      } catch {
        // Ignore close errors
      }
      recordingWsRef.current = null;
    }
  }, []);

  const startRecordingPipeline = useCallback(
    (activeSessionId: string) => {
      if (!recordingEnabledRef.current || mediaRecorderRef.current) return;
      const stream = localStreamRef.current;
      if (!stream) return;

      const recWsUrl = buildWsUrl(`/ws/recording/${encodeURIComponent(activeSessionId)}`);
      const recWs = new WebSocket(recWsUrl);
      recWs.binaryType = 'arraybuffer';
      recordingWsRef.current = recWs;

      recWs.onopen = () => {
        const mimeType = selectPreferredWebmMimeType();
        const options: MediaRecorderOptions = {
          videoBitsPerSecond: 400_000,
          ...(mimeType ? { mimeType } : {}),
        };

        try {
          const recorder = new MediaRecorder(stream, options);
          mediaRecorderRef.current = recorder;

          recorder.ondataavailable = (ev: BlobEvent) => {
            if (ev.data && ev.data.size > 0 && recWs.readyState === WebSocket.OPEN) {
              void ev.data.arrayBuffer().then((buf) => {
                if (recWs.readyState === WebSocket.OPEN) {
                  recWs.send(buf);
                }
              });
            }
          };

          recorder.start(1000);

          setRecordingDurationSec(0);
          if (recTimerRef.current !== null) {
            window.clearInterval(recTimerRef.current);
          }
          recTimerRef.current = window.setInterval(() => {
            setRecordingDurationSec((prev) => prev + 1);
          }, 1000);
        } catch (err) {
          console.error('Failed to start MediaRecorder:', err);
          setLiveError('Unable to start browser MediaRecorder for compliance recording.');
        }
      };

      recWs.onerror = () => {
        console.error('Recording WebSocket error');
      };
    },
    []
  );

  const teardownAllResources = useCallback(() => {
    stopRecordingPipeline();

    if (frameIntervalRef.current !== null) {
      window.clearInterval(frameIntervalRef.current);
      frameIntervalRef.current = null;
    }
    if (pingIntervalRef.current !== null) {
      window.clearInterval(pingIntervalRef.current);
      pingIntervalRef.current = null;
    }
    if (callTimerRef.current !== null) {
      window.clearInterval(callTimerRef.current);
      callTimerRef.current = null;
    }

    if (workletNodeRef.current) {
      workletNodeRef.current.disconnect();
      workletNodeRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close();
      audioCtxRef.current = null;
    }
    if (hiddenVideoRef.current) {
      hiddenVideoRef.current.srcObject = null;
      hiddenVideoRef.current = null;
    }
    if (localStreamRef.current) {
      localStreamRef.current.getTracks().forEach((t) => t.stop());
      localStreamRef.current = null;
      setLocalStream(null);
    }
    if (interviewWsRef.current) {
      try {
        interviewWsRef.current.close();
      } catch {
        // Ignore
      }
      interviewWsRef.current = null;
    }
  }, [stopRecordingPipeline]);

  useEffect(() => {
    let active = true;
    void fetchAppConfig().then((cfg) => {
      if (!active) return;
      setAppConfig(cfg);
      appConfigRef.current = cfg;
      if (cfg.default_language === 'en-in' || cfg.default_language === 'hi-in') {
        setLanguage(cfg.default_language);
      }
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    return () => {
      teardownAllResources();
    };
  }, [teardownAllResources]);

  const startAudioAndVideoCapture = async (stream: MediaStream) => {
    // 1. AudioWorklet 16 kHz 16-bit LE mono PCM capture
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    const ctx = new AudioCtx();
    audioCtxRef.current = ctx;

    await ctx.audioWorklet.addModule('/pcm-processor.js');
    const source = ctx.createMediaStreamSource(stream);
    const worklet = new AudioWorkletNode(ctx, 'pcm-16k-processor', {
      processorOptions: { sampleRate: ctx.sampleRate },
    });
    workletNodeRef.current = worklet;

    worklet.port.onmessage = (event: MessageEvent<{ pcm: ArrayBuffer; rms: number }>) => {
      const { pcm, rms } = event.data;
      setMicLevel(Math.min(100, Math.round(rms * 360)));
      if (micMutedRef.current || pausedForModalRef.current) return;
      const ws = interviewWsRef.current;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(pcm);
      }
    };

    source.connect(worklet);

    // 2. 1 FPS JPEG webcam frame capture
    const videoEl = document.createElement('video');
    videoEl.srcObject = stream;
    videoEl.muted = true;
    videoEl.playsInline = true;
    await videoEl.play().catch(() => {});
    hiddenVideoRef.current = videoEl;

    const canvas = document.createElement('canvas');
    canvas.width = 480;
    canvas.height = 360;
    hiddenCanvasRef.current = canvas;

    frameIntervalRef.current = window.setInterval(() => {
      if (cameraMutedRef.current) return;
      const ws = interviewWsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      if (videoEl.readyState < 2) return;
      const ctx2d = canvas.getContext('2d');
      if (!ctx2d) return;
      ctx2d.drawImage(videoEl, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL('image/jpeg', 0.72);
      const base64 = dataUrl.split(',')[1];
      if (base64) {
        ws.send(JSON.stringify({ type: 'video_frame', data: base64 }));
      }
    }, 1000);
  };

  const handleStartSession = async (setup: PreCallSetupResult) => {
    setIsStarting(true);
    setSetupError(null);
    setLiveError(null);

    try {
      const created = await createSession({
        language: setup.language,
        recording_enabled: setup.recordingEnabled,
        recording_consent: setup.recordingConsent,
      });

      const activeId = created.session_id;
      setSessionId(activeId);
      setLanguage(setup.language);
      recordingEnabledRef.current = setup.recordingEnabled && setup.recordingConsent;
      setRecordingState(
        setup.recordingEnabled && setup.recordingConsent ? 'waiting' : 'disabled'
      );

      // Stop any previous stream before acquiring a fresh one
      if (localStreamRef.current) {
        localStreamRef.current.getTracks().forEach((t) => t.stop());
        localStreamRef.current = null;
      }

      // Acquire live camera & mic stream with AEC/NS/AGC
      const stream = await navigator.mediaDevices.getUserMedia({
        video: setup.selectedVideoDeviceId
          ? {
              deviceId: { exact: setup.selectedVideoDeviceId },
              width: { ideal: 640 },
              height: { ideal: 480 },
            }
          : { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' },
        audio: {
          ...(setup.selectedAudioInputDeviceId
            ? { deviceId: { exact: setup.selectedAudioInputDeviceId } }
            : {}),
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });

      localStreamRef.current = stream;
      setLocalStream(stream);
      micMutedRef.current = false;
      cameraMutedRef.current = false;
      setMicMuted(false);
      setCameraMuted(false);

      // Populate audio output devices
      const devices = await navigator.mediaDevices.enumerateDevices();
      const outs = devices.filter((d) => d.kind === 'audiooutput');
      setAudioOutputDevices(outs);
      setSelectedAudioOutputId(setup.selectedAudioOutputDeviceId || outs[0]?.deviceId || '');

      // Reset telemetry state
      setQaEntries([]);
      setRiskFlags([]);
      setFinancialValidation(null);
      setTokenUsage(EMPTY_TOKEN_USAGE);
      setTranscriptLines([]);
      setCallDurationSec(0);
      setRecordingDurationSec(0);
      setCompleteModalOpen(false);
      setCompletePayload(null);

      setPhase('active');
      setConnectionState('connecting');
      sessionStartMsRef.current = Date.now();

      // Open /ws/interview/{session_id}
      const wsUrl = buildWsUrl(`/ws/interview/${encodeURIComponent(activeId)}`);
      const ws = new WebSocket(wsUrl);
      interviewWsRef.current = ws;

      ws.onopen = async () => {
        setConnectionState('connected');
        if (setup.selectedAudioOutputDeviceId) {
          await agentStageRef.current?.setAudioOutputDevice(setup.selectedAudioOutputDeviceId);
        }

        try {
          await startAudioAndVideoCapture(stream);
          // Notify backend that applicant webcam stream is ready (for dual-stream recording gate)
          ws.send(JSON.stringify({ type: 'applicant_video_ready', ready: true }));
        } catch (err) {
          console.error('Failed to start audio/video capture:', err);
          setLiveError('Microphone/camera streaming initialization failed.');
        }

        // Start call timer & RTT ping loop
        callTimerRef.current = window.setInterval(() => {
          setCallDurationSec(Math.floor((Date.now() - sessionStartMsRef.current) / 1000));
        }, 1000);

        pingIntervalRef.current = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping', ts: Date.now() }));
          }
        }, 3000);
      };

      ws.onmessage = (event: MessageEvent) => {
        if (typeof event.data !== 'string') return;
        let msg: Record<string, unknown>;
        try {
          msg = JSON.parse(event.data) as Record<string, unknown>;
        } catch {
          return;
        }

        const msgType = String(msg.type ?? '');
        switch (msgType) {
          case 'session_ready': {
            setConnectionState('connected');
            break;
          }

          case 'agent_media': {
            const mimeType = String(msg.mime_type ?? '');
            const data = String(msg.data ?? '');
            if (mimeType && data) {
              setAgentSpeaking(true);
              agentStageRef.current?.enqueueMedia(mimeType, data);
            }
            break;
          }

          case 'agent_interrupted': {
            setAgentSpeaking(false);
            agentStageRef.current?.handleInterrupted();
            break;
          }

          case 'agent_turn_complete': {
            setAgentSpeaking(false);
            break;
          }

          case 'transcript': {
            const offsetFallback = Math.floor((Date.now() - sessionStartMsRef.current) / 1000);
            const rawEntry =
              msg.entry && typeof msg.entry === 'object'
                ? (msg.entry as Record<string, unknown>)
                : msg;
            const normalized = normalizeTranscriptLine(
              { offset_sec: offsetFallback, ...rawEntry },
              Date.now()
            );
            if (normalized.text.trim()) {
              setTranscriptLines((prev) => [...prev, normalized]);
            }
            break;
          }

          case 'qa_update': {
            const rawQa =
              msg.qa && typeof msg.qa === 'object'
                ? (msg.qa as Record<string, unknown>)
                : msg;
            const entry = normalizeQaEntry(rawQa, 1, appConfigRef.current.questions);
            setQaEntries((prev) => {
              const filtered = prev.filter((item) => item.question_id !== entry.question_id);
              return [...filtered, entry].sort((a, b) => a.question_number - b.question_number);
            });
            break;
          }

          case 'risk_flag': {
            const rawFlag =
              msg.flag && typeof msg.flag === 'object'
                ? (msg.flag as Record<string, unknown>)
                : msg;
            const flag = normalizeRiskFlag(rawFlag);
            setRiskFlags((prev) => {
              const exists = prev.some(
                (f) => f.code === flag.code && f.description === flag.description
              );
              return exists ? prev : [flag, ...prev];
            });
            break;
          }

          case 'financial_validation': {
            const rawVal =
              msg.validation && typeof msg.validation === 'object'
                ? (msg.validation as Record<string, unknown>)
                : msg;
            setFinancialValidation(normalizeFinancialValidation(rawVal));
            break;
          }

          case 'token_usage': {
            const rawUsage =
              msg.usage && typeof msg.usage === 'object'
                ? (msg.usage as Record<string, unknown>)
                : msg;
            setTokenUsage(normalizeTokenUsage(rawUsage));
            break;
          }

          case 'recording_status': {
            const nextStatus = String(msg.status ?? 'disabled') as RecordingState;
            setRecordingState(nextStatus);
            // Dual-stream gate: start MediaRecorder ONLY when backend emits recording_status: "recording"
            if (nextStatus === 'recording') {
              startRecordingPipeline(activeId);
            } else if (
              nextStatus === 'processing' ||
              nextStatus === 'completed' ||
              nextStatus === 'ready' ||
              nextStatus === 'skipped' ||
              nextStatus === 'failed'
            ) {
              stopRecordingPipeline();
            }
            break;
          }

          case 'session_complete': {
            setAgentSpeaking(false);
            stopRecordingPipeline();
            // Release camera & microphone immediately once all questions are complete
            if (localStreamRef.current) {
              localStreamRef.current.getTracks().forEach((t) => t.stop());
              localStreamRef.current = null;
              setLocalStream(null);
            }
            if (hiddenVideoRef.current) {
              hiddenVideoRef.current.srcObject = null;
              hiddenVideoRef.current = null;
            }
            const fallbackTotal =
              appConfigRef.current.total_questions ??
              (appConfigRef.current.questions && appConfigRef.current.questions.length > 0
                ? appConfigRef.current.questions.length
                : 18);
            const payload: SessionCompletePayload = {
              session_id: String(msg.session_id ?? activeId),
              summary: typeof msg.summary === 'string' ? msg.summary : undefined,
              completed_questions:
                typeof msg.completed_questions === 'number'
                  ? msg.completed_questions
                  : typeof msg.questions_answered === 'number'
                  ? msg.questions_answered
                  : undefined,
              total_questions:
                typeof msg.total_questions === 'number' ? msg.total_questions : fallbackTotal,
              recording_status:
                typeof msg.recording_status === 'string'
                  ? (msg.recording_status as RecordingState)
                  : undefined,
              risk_flags_count:
                typeof msg.risk_flags_count === 'number'
                  ? msg.risk_flags_count
                  : typeof msg.risk_flag_count === 'number'
                  ? msg.risk_flag_count
                  : undefined,
            };
            setCompletePayload(payload);
            setIsManualEndPrompt(false);
            setCompleteModalOpen(true);
            break;
          }

          case 'pong': {
            const sentTs = Number(msg.ts ?? 0);
            if (sentTs > 0) {
              setRttMs(Math.max(1, Date.now() - sentTs));
            }
            break;
          }

          case 'error': {
            const errMsg = String(msg.message ?? 'An error occurred in the live session.');
            setLiveError(errMsg);
            break;
          }

          default:
            break;
        }
      };

      ws.onerror = () => {
        setConnectionState('error');
        setLiveError('WebSocket connection error. Please check that the backend server is running.');
      };

      ws.onclose = () => {
        setConnectionState((prev) => (prev === 'error' ? 'error' : 'disconnected'));
        setAgentSpeaking(false);
      };
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Unable to start discussion session.';
      setSetupError(msg);
      setPhase('setup');
    } finally {
      setIsStarting(false);
    }
  };

  const handleLanguageSwitch = (nextLang: InterviewLanguage) => {
    setLanguage(nextLang);
    sendInterviewJson({ type: 'switch_language', language: nextLang });
  };

  const handleToggleMic = () => {
    const next = !micMuted;
    setMicMuted(next);
    micMutedRef.current = next;
    localStreamRef.current?.getAudioTracks().forEach((t) => {
      t.enabled = !next;
    });
  };

  const handleToggleCamera = () => {
    const next = !cameraMuted;
    setCameraMuted(next);
    cameraMutedRef.current = next;
    localStreamRef.current?.getVideoTracks().forEach((t) => {
      t.enabled = !next;
    });
    sendInterviewJson({ type: 'applicant_video_ready', ready: !next });
  };

  const handleRepeatQuestion = () => {
    sendInterviewJson({ type: 'repeat_question' });
  };

  const handleSelectAudioOutput = (deviceId: string) => {
    setSelectedAudioOutputId(deviceId);
    void agentStageRef.current?.setAudioOutputDevice(deviceId);
  };

  const handleEndDiscussion = () => {
    // Pause mic forwarding while the user decides, keeping camera, recording,
    // and the Gemini Live WebSocket alive so clicking "Stay Here" resumes seamlessly.
    pausedForModalRef.current = true;
    setIsManualEndPrompt(true);
    setCompleteModalOpen(true);
  };

  const handleStayHere = () => {
    setCompleteModalOpen(false);
    if (isManualEndPrompt) {
      setIsManualEndPrompt(false);
      pausedForModalRef.current = false;
      // Ensure local webcam tracks remain enabled (unless user explicitly muted camera)
      if (!cameraMutedRef.current) {
        localStreamRef.current?.getVideoTracks().forEach((t) => {
          t.enabled = true;
        });
      }
      // Ask the avatar to say "Let's continue" (EN/HI) and resume the Q&A
      sendInterviewJson({ type: 'resume_session' });
    }
  };

  const handleOpenPackage = (targetSessionId: string) => {
    pausedForModalRef.current = false;
    setIsManualEndPrompt(false);
    sendInterviewJson({ type: 'end_session' });
    teardownAllResources();
    setConnectionState('disconnected');
    navigate(`/discussions/${encodeURIComponent(targetSessionId)}`);
  };

  const brandName = appConfig.brand_name || 'My Finance';
  const loanProductTitle = appConfig.loan_product_title;
  const configQuestions = appConfig.questions ?? [];
  const configCategories = appConfig.categories ?? [];
  const totalQuestions =
    appConfig.total_questions ?? (configQuestions.length > 0 ? configQuestions.length : 18);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-slate-50">
      <HeaderBar
        brandName={brandName}
        inCall={phase === 'active'}
        language={language}
        onLanguageSwitch={handleLanguageSwitch}
        rttMs={rttMs}
        callDurationSec={callDurationSec}
        recordingState={recordingState}
        recordingDurationSec={recordingDurationSec}
        tokenUsage={tokenUsage}
      />

      {phase === 'setup' ? (
        <main className="flex flex-1 overflow-y-auto">
          <PreCallSetup
            brandName={brandName}
            loanProductTitle={loanProductTitle}
            totalQuestions={totalQuestions}
            categories={configCategories}
            applicantDefaults={appConfig.applicant_defaults}
            onStartSession={handleStartSession}
            isStarting={isStarting}
            errorMessage={setupError}
          />
        </main>
      ) : (
        <main className="flex min-h-0 flex-1 flex-col gap-3 p-3">
          {liveError && (
            <div className="flex shrink-0 items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-800">
              <div className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />
                <span>{liveError}</span>
              </div>
              <button
                type="button"
                onClick={() => setLiveError(null)}
                className="font-semibold text-rose-700 hover:underline"
              >
                Dismiss
              </button>
            </div>
          )}

          {/* Main 65% Left / 35% Right Grid */}
          <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12">
            {/* 65% Left: AgentVideoStage (8 of 12 cols ~66%) */}
            <section className="flex min-h-0 flex-col lg:col-span-8">
              <AgentVideoStage
                ref={agentStageRef}
                brandName={brandName}
                connectionState={connectionState}
                agentSpeaking={agentSpeaking}
              />
            </section>

            {/* 35% Right: ApplicantVideoPane + TelemetryProgressDock (4 of 12 cols ~33%) */}
            <aside className="flex min-h-0 flex-col gap-3 lg:col-span-4">
              <ApplicantVideoPane
                stream={localStream}
                cameraMuted={cameraMuted}
                micMuted={micMuted}
                micLevel={micLevel}
              />
              <TelemetryProgressDock
                qaEntries={qaEntries}
                financialValidation={financialValidation}
                riskFlags={riskFlags}
                questions={configQuestions}
                categories={configCategories}
                totalQuestions={totalQuestions}
              />
            </aside>
          </div>

          {/* 100% Bottom: Synchronized Live Captions */}
          <CaptionBar lines={transcriptLines} />

          {/* Bottom Action Dock */}
          <ActionDock
            micMuted={micMuted}
            onToggleMic={handleToggleMic}
            cameraMuted={cameraMuted}
            onToggleCamera={handleToggleCamera}
            onRepeatQuestion={handleRepeatQuestion}
            onEndDiscussion={handleEndDiscussion}
            audioOutputDevices={audioOutputDevices}
            selectedAudioOutputId={selectedAudioOutputId}
            onSelectAudioOutput={handleSelectAudioOutput}
          />
        </main>
      )}

      <SessionCompleteModal
        open={completeModalOpen}
        isManualEnd={isManualEndPrompt}
        sessionId={sessionId}
        payload={completePayload}
        completedQuestions={qaEntries.length}
        totalQuestions={totalQuestions}
        riskFlagsCount={riskFlags.length}
        recordingState={recordingState}
        onOpenPackage={handleOpenPackage}
        onClose={handleStayHere}
      />
    </div>
  );
};
