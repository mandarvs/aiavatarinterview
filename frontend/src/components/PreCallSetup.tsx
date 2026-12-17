import React, { useEffect, useRef, useState } from 'react';
import {
  Camera,
  Mic,
  Volume2,
  CheckCircle2,
  AlertTriangle,
  Globe,
  Video,
  Play,
  RefreshCw,
} from 'lucide-react';
import {
  ApplicantDefaults,
  CategoryMetadata,
  InterviewLanguage,
  PreCallSetupResult,
} from '../types/interview';
import { RecordingConsentModal } from './RecordingConsentModal';

interface PreCallSetupProps {
  brandName?: string;
  loanProductTitle?: string;
  totalQuestions?: number;
  categories?: CategoryMetadata[];
  applicantDefaults?: ApplicantDefaults;
  onStartSession: (setup: PreCallSetupResult) => void;
  isStarting?: boolean;
  errorMessage?: string | null;
}

export const PreCallSetup: React.FC<PreCallSetupProps> = ({
  brandName = 'My Finance',
  loanProductTitle,
  totalQuestions = 18,
  categories,
  applicantDefaults,
  onStartSession,
  isStarting = false,
  errorMessage = null,
}) => {
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const mountedRef = useRef<boolean>(true);
  const previewSeqRef = useRef<number>(0);

  const [videoDevices, setVideoDevices] = useState<MediaDeviceInfo[]>([]);
  const [audioInputDevices, setAudioInputDevices] = useState<MediaDeviceInfo[]>([]);
  const [audioOutputDevices, setAudioOutputDevices] = useState<MediaDeviceInfo[]>([]);

  const [selectedVideoId, setSelectedVideoId] = useState<string>('');
  const [selectedAudioInId, setSelectedAudioInId] = useState<string>('');
  const [selectedAudioOutId, setSelectedAudioOutId] = useState<string>('');

  const [language, setLanguage] = useState<InterviewLanguage>('en-in');
  const [recordingEnabled, setRecordingEnabled] = useState<boolean>(true);
  const [consentModalOpen, setConsentModalOpen] = useState<boolean>(false);

  const [micLevel, setMicLevel] = useState<number>(0);
  const [deviceError, setDeviceError] = useState<string | null>(null);
  const [mediaReady, setMediaReady] = useState<boolean>(false);

  const stopPreview = () => {
    // Invalidate any in-flight getUserMedia() request so it stops its own tracks on resolve.
    previewSeqRef.current += 1;
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close();
      audioCtxRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (previewVideoRef.current) {
      previewVideoRef.current.srcObject = null;
    }
  };

  const startPreview = async (videoId?: string, audioInId?: string) => {
    stopPreview();
    const requestSeq = previewSeqRef.current;
    setDeviceError(null);
    setMediaReady(false);

    try {
      const constraints: MediaStreamConstraints = {
        video: videoId
          ? { deviceId: { exact: videoId }, width: { ideal: 640 }, height: { ideal: 480 } }
          : { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' },
        audio: {
          ...(audioInId ? { deviceId: { exact: audioInId } } : {}),
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      };

      const stream = await navigator.mediaDevices.getUserMedia(constraints);

      // Guard against React StrictMode unmount or a newer device-switch request:
      // if this request is stale, immediately stop every track so the browser camera
      // indicator never stays red after navigating away.
      if (!mountedRef.current || requestSeq !== previewSeqRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }

      streamRef.current = stream;

      if (previewVideoRef.current) {
        previewVideoRef.current.srcObject = stream;
      }

      // Enumerate devices after permission granted
      const devices = await navigator.mediaDevices.enumerateDevices();
      const vids = devices.filter((d) => d.kind === 'videoinput');
      const mics = devices.filter((d) => d.kind === 'audioinput');
      const outs = devices.filter((d) => d.kind === 'audiooutput');
      setVideoDevices(vids);
      setAudioInputDevices(mics);
      setAudioOutputDevices(outs);

      if (!videoId && vids[0]) setSelectedVideoId(vids[0].deviceId);
      if (!audioInId && mics[0]) setSelectedAudioInId(mics[0].deviceId);
      if (!selectedAudioOutId && outs[0]) setSelectedAudioOutId(outs[0].deviceId);

      // Audio level meter via AnalyserNode
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioCtx();
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);
      const dataArray = new Uint8Array(analyser.frequencyBinCount);

      const tick = () => {
        analyser.getByteTimeDomainData(dataArray);
        let sum = 0;
        for (let i = 0; i < dataArray.length; i++) {
          const v = (dataArray[i] - 128) / 128;
          sum += v * v;
        }
        const rms = Math.sqrt(sum / dataArray.length);
        setMicLevel(Math.min(100, Math.round(rms * 320)));
        rafRef.current = requestAnimationFrame(tick);
      };
      tick();
      setMediaReady(true);
    } catch (err) {
      const msg =
        err instanceof Error
          ? err.message
          : 'Unable to access camera or microphone. Please check browser permissions.';
      setDeviceError(msg);
    }
  };

  useEffect(() => {
    mountedRef.current = true;
    void startPreview();
    return () => {
      mountedRef.current = false;
      stopPreview();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleVideoDeviceChange = (deviceId: string) => {
    setSelectedVideoId(deviceId);
    void startPreview(deviceId, selectedAudioInId || undefined);
  };

  const handleAudioInDeviceChange = (deviceId: string) => {
    setSelectedAudioInId(deviceId);
    void startPreview(selectedVideoId || undefined, deviceId);
  };

  const handleBeginClick = () => {
    if (recordingEnabled) {
      setConsentModalOpen(true);
    } else {
      stopPreview();
      onStartSession({
        language,
        recordingEnabled: false,
        recordingConsent: false,
        selectedVideoDeviceId: selectedVideoId,
        selectedAudioInputDeviceId: selectedAudioInId,
        selectedAudioOutputDeviceId: selectedAudioOutId,
      });
    }
  };

  const handleConsentAgree = () => {
    setConsentModalOpen(false);
    stopPreview();
    onStartSession({
      language,
      recordingEnabled: true,
      recordingConsent: true,
      selectedVideoDeviceId: selectedVideoId,
      selectedAudioInputDeviceId: selectedAudioInId,
      selectedAudioOutputDeviceId: selectedAudioOutId,
    });
  };

  const categorySummary =
    categories && categories.length > 0
      ? categories.map((c) => c.label).join(', ')
      : 'KYC, Practice, Financials, Debt';

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center px-4 py-8">
      <div className="mb-6 flex flex-col gap-1">
        <span className="text-xs font-bold uppercase tracking-wider text-brand-gold-dark">
          Pre-Discussion Readiness Check
        </span>
        <h1 className="text-2xl font-bold tracking-tight text-brand-navy">
          {loanProductTitle ? `${loanProductTitle} — Personal Discussion` : 'Personal Discussion'}
        </h1>
        <p className="text-sm text-slate-600">
          Verify your camera and microphone, choose your preferred discussion language, and begin
          your live {totalQuestions}-question credit underwriting interview.
        </p>
      </div>

      {errorMessage && (
        <div className="mb-5 flex items-center gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
          <span>{errorMessage}</span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left: Camera & Mic Preview */}
        <div className="flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-7">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Camera className="h-4 w-4 text-brand-navy" />
              <h2 className="text-sm font-bold text-brand-navy">Camera &amp; Microphone Check</h2>
            </div>
            {mediaReady ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                <CheckCircle2 className="h-3.5 w-3.5" />
                Devices Ready
              </span>
            ) : (
              <button
                type="button"
                onClick={() => void startPreview(selectedVideoId, selectedAudioInId)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-brand-navy hover:underline"
              >
                <RefreshCw className="h-3 w-3" />
                Retry Access
              </button>
            )}
          </div>

          {/* Live Video Preview */}
          <div className="relative aspect-video w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-900">
            <video
              ref={previewVideoRef}
              autoPlay
              muted
              playsInline
              className="h-full w-full scale-x-[-1] object-contain object-center"
            />
            {/* Subtle face centering guide */}
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
              <div className="h-40 w-32 rounded-full border-2 border-dashed border-white/40" />
            </div>
            {deviceError && (
              <div className="absolute inset-0 flex flex-col items-center justify-center bg-slate-900/85 p-6 text-center text-white">
                <AlertTriangle className="mb-2 h-8 w-8 text-brand-gold" />
                <p className="text-sm font-semibold">Camera / Microphone Access Needed</p>
                <p className="mt-1 max-w-sm text-xs text-slate-300">{deviceError}</p>
              </div>
            )}
          </div>

          {/* Audio Level Meter */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="mb-1.5 flex items-center justify-between text-xs">
              <span className="flex items-center gap-1.5 font-semibold text-slate-700">
                <Mic className="h-3.5 w-3.5 text-brand-navy" />
                Microphone Input Level (AEC / NS / AGC Enabled)
              </span>
              <span className="tabular-nums font-semibold text-brand-navy">{micLevel}%</span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-gradient-to-r from-emerald-500 via-brand-gold to-brand-navy transition-all duration-75"
                style={{ width: `${Math.max(3, micLevel)}%` }}
              />
            </div>
          </div>

          {/* Device Selectors */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="flex flex-col gap-1 text-xs font-semibold text-slate-700">
              <span className="flex items-center gap-1">
                <Camera className="h-3.5 w-3.5 text-slate-500" />
                Camera
              </span>
              <select
                value={selectedVideoId}
                onChange={(e) => handleVideoDeviceChange(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-brand-navy focus:outline-none"
              >
                {videoDevices.length === 0 && <option value="">Default Camera</option>}
                {videoDevices.map((d, idx) => (
                  <option key={d.deviceId || idx} value={d.deviceId}>
                    {d.label || `Camera ${idx + 1}`}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-xs font-semibold text-slate-700">
              <span className="flex items-center gap-1">
                <Mic className="h-3.5 w-3.5 text-slate-500" />
                Microphone
              </span>
              <select
                value={selectedAudioInId}
                onChange={(e) => handleAudioInDeviceChange(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-brand-navy focus:outline-none"
              >
                {audioInputDevices.length === 0 && <option value="">Default Microphone</option>}
                {audioInputDevices.map((d, idx) => (
                  <option key={d.deviceId || idx} value={d.deviceId}>
                    {d.label || `Microphone ${idx + 1}`}
                  </option>
                ))}
              </select>
            </label>

            <label className="flex flex-col gap-1 text-xs font-semibold text-slate-700">
              <span className="flex items-center gap-1">
                <Volume2 className="h-3.5 w-3.5 text-slate-500" />
                Speaker
              </span>
              <select
                value={selectedAudioOutId}
                onChange={(e) => setSelectedAudioOutId(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-brand-navy focus:outline-none"
              >
                {audioOutputDevices.length === 0 && <option value="">System Default</option>}
                {audioOutputDevices.map((d, idx) => (
                  <option key={d.deviceId || idx} value={d.deviceId}>
                    {d.label || `Speaker ${idx + 1}`}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        {/* Right: Language, Recording Opt-In & Start */}
        <div className="flex flex-col justify-between gap-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs lg:col-span-5">
          <div className="space-y-5">
            {/* Language Selection */}
            <div>
              <div className="mb-2 flex items-center gap-2">
                <Globe className="h-4 w-4 text-brand-navy" />
                <h2 className="text-sm font-bold text-brand-navy">Discussion Language</h2>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => setLanguage('en-in')}
                  className={`flex flex-col items-start rounded-xl border p-3.5 text-left transition ${
                    language === 'en-in'
                      ? 'border-brand-navy bg-brand-navy/5 ring-2 ring-brand-navy/20'
                      : 'border-slate-200 bg-white hover:border-slate-300'
                  }`}
                >
                  <span className="text-sm font-bold text-brand-navy">English</span>
                  <span className="text-[11px] font-medium text-slate-500">
                    Indian English (en-in)
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => setLanguage('hi-in')}
                  className={`flex flex-col items-start rounded-xl border p-3.5 text-left transition ${
                    language === 'hi-in'
                      ? 'border-brand-navy bg-brand-navy/5 ring-2 ring-brand-navy/20'
                      : 'border-slate-200 bg-white hover:border-slate-300'
                  }`}
                >
                  <span className="text-sm font-bold text-brand-navy">हिन्दी</span>
                  <span className="text-[11px] font-medium text-slate-500">
                    Hindi / Hinglish (hi-in)
                  </span>
                </button>
              </div>
              <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-600">
                Note: You may switch languages anytime during the call. All captured credit
                underwriting data points are standardized and stored in{' '}
                <strong className="text-brand-navy">English</strong>.
              </p>
            </div>

            {/* Recording Opt-in */}
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
              <label className="flex cursor-pointer items-start gap-3">
                <input
                  type="checkbox"
                  checked={recordingEnabled}
                  onChange={(e) => setRecordingEnabled(e.target.checked)}
                  className="mt-1 h-4 w-4 rounded border-slate-300 accent-brand-navy"
                />
                <div>
                  <div className="flex items-center gap-1.5 text-sm font-bold text-brand-navy">
                    <Video className="h-4 w-4 text-brand-gold-dark" />
                    <span>Enable Compliance Video Recording</span>
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-slate-600">
                    Records side-by-side AI Credit Manager &amp; Applicant video/audio into the
                    archived Discussion Package. Explicit consent is required before starting.
                  </p>
                </div>
              </label>
            </div>

            {/* Applicant Context Card */}
            <div className="rounded-xl border border-brand-navy/15 bg-brand-navy/[0.03] p-3.5 text-xs">
              <div className="font-bold text-brand-navy">Session Overview</div>
              <div className="mt-1.5 grid grid-cols-2 gap-y-1 text-slate-600">
                {applicantDefaults?.applicant_name && (
                  <>
                    <span>Applicant:</span>
                    <span className="font-semibold text-slate-800">
                      {applicantDefaults.applicant_name}
                    </span>
                  </>
                )}
                {applicantDefaults?.application_id && (
                  <>
                    <span>Application ID:</span>
                    <span className="font-mono font-semibold text-slate-800">
                      {applicantDefaults.application_id}
                    </span>
                  </>
                )}
                <span>Interview Script:</span>
                <span className="font-semibold text-slate-800">
                  {totalQuestions} Credit Questions
                </span>
                <span>Categories:</span>
                <span className="font-semibold text-slate-800">{categorySummary}</span>
                <span>AI Verification:</span>
                <span className="font-semibold text-slate-800">Financial &amp; Bureau Checks</span>
              </div>
            </div>
          </div>

          <button
            type="button"
            disabled={isStarting || !mediaReady}
            onClick={handleBeginClick}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-brand-navy px-5 py-3.5 text-sm font-bold text-white shadow-sm transition hover:bg-brand-navy-dark disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Play className="h-4 w-4 fill-brand-gold text-brand-gold" />
            <span>{isStarting ? 'Initializing Discussion...' : 'Begin Personal Discussion'}</span>
          </button>
        </div>
      </div>

      <RecordingConsentModal
        open={consentModalOpen}
        brandName={brandName}
        onAgree={handleConsentAgree}
        onDecline={() => setConsentModalOpen(false)}
      />
    </div>
  );
};
