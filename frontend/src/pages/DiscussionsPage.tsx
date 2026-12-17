import React, { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  FolderArchive,
  Video,
  FileJson,
  ShieldAlert,
  Clock,
  CheckCircle2,
  AlertTriangle,
  RefreshCw,
  MessageSquareText,
  Table2,
  PlayCircle,
  Globe,
  Hourglass,
} from 'lucide-react';
import {
  EMPTY_TOKEN_USAGE,
  RecordingState,
  SessionDetailPackage,
  SessionSummaryItem,
} from '../types/interview';

const COMPOSITING_POLL_INTERVAL_MS = 2500;

function isRecordingInProgress(status: RecordingState): boolean {
  return (
    status === 'compositing' ||
    status === 'processing' ||
    status === 'recording' ||
    status === 'waiting' ||
    status === 'waiting_for_streams'
  );
}

function isRecordingErrored(status: RecordingState): boolean {
  return status === 'error' || status === 'failed';
}
import {
  fetchAppConfig,
  fetchSessionDetail,
  fetchSessions,
  getSessionVideoUrl,
} from '../services/api';
import { formatDurationMMSS, formatInr } from '../utils/audioMedia';
import { HeaderBar } from '../components/HeaderBar';

export const DiscussionsPage: React.FC = () => {
  const { sessionId: routeSessionId } = useParams<{ sessionId?: string }>();
  const navigate = useNavigate();

  const videoPlayerRef = useRef<HTMLVideoElement | null>(null);

  const [brandName, setBrandName] = useState<string>('My Finance');
  const [sessions, setSessions] = useState<SessionSummaryItem[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [selectedDetail, setSelectedDetail] = useState<SessionDetailPackage | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [activeTranscriptId, setActiveTranscriptId] = useState<string | null>(null);
  const [videoReloadToken, setVideoReloadToken] = useState<number>(0);

  const loadSessions = async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const items = await fetchSessions();
      // Sort newest first
      items.sort(
        (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
      );
      setSessions(items);
      if (!routeSessionId && items.length > 0) {
        navigate(`/discussions/${encodeURIComponent(items[0].session_id)}`, {
          replace: true,
        });
      }
    } catch (err) {
      setListError(err instanceof Error ? err.message : 'Unable to load past discussions.');
    } finally {
      setLoadingList(false);
    }
  };

  useEffect(() => {
    let active = true;
    void fetchAppConfig().then((cfg) => {
      if (active && cfg.brand_name) {
        setBrandName(cfg.brand_name);
      }
    });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    void loadSessions();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!routeSessionId) {
      setSelectedDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setDetailError(null);
    fetchSessionDetail(routeSessionId)
      .then((pkg) => {
        if (!cancelled) {
          setSelectedDetail(pkg);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setDetailError(
            err instanceof Error ? err.message : 'Unable to load discussion package.'
          );
          setSelectedDetail(null);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingDetail(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [routeSessionId]);

  // Continuously poll the backend while the selected session's video is compositing,
  // and auto-load the HTML5 video player as soon as compositing succeeds (or stop on error).
  const shouldPollCompositing = Boolean(
    selectedDetail &&
      !selectedDetail.video_available &&
      isRecordingInProgress(selectedDetail.recording_status)
  );
  const pollingSessionId = selectedDetail?.session_id;

  useEffect(() => {
    if (!shouldPollCompositing || !pollingSessionId) {
      return;
    }

    let cancelled = false;
    let inFlight = false;

    const timer = window.setInterval(() => {
      if (cancelled || inFlight) return;
      inFlight = true;
      void fetchSessionDetail(pollingSessionId)
        .then((fresh) => {
          if (cancelled) return;
          setSelectedDetail(fresh);
          if (fresh.video_available) {
            setVideoReloadToken(Date.now());
          }
          // Keep the left sidebar badge in sync with latest recording status
          setSessions((prev) =>
            prev.map((s) =>
              s.session_id === fresh.session_id
                ? {
                    ...s,
                    recording_status: fresh.recording_status,
                    video_available: fresh.video_available,
                  }
                : s
            )
          );
        })
        .catch(() => {
          // Transient poll failure; retry on next tick
        })
        .finally(() => {
          inFlight = false;
        });
    }, COMPOSITING_POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [shouldPollCompositing, pollingSessionId]);

  const handleSeekToTimestamp = (offsetSec: number, lineId: string) => {
    setActiveTranscriptId(lineId);
    const player = videoPlayerRef.current;
    if (player) {
      player.currentTime = Math.max(0, offsetSec);
      void player.play().catch(() => {});
      player.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  };

  const detailTotalQuestions =
    typeof selectedDetail?.metadata?.total_questions === 'number' &&
    selectedDetail.metadata.total_questions > 0
      ? selectedDetail.metadata.total_questions
      : 18;

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <HeaderBar
        brandName={brandName}
        inCall={false}
        tokenUsage={selectedDetail?.token_usage ?? EMPTY_TOKEN_USAGE}
      />

      <main className="mx-auto flex w-full max-w-[1440px] flex-1 flex-col gap-5 p-4 lg:flex-row">
        {/* Left Sidebar: Past Sessions List */}
        <aside className="flex w-full shrink-0 flex-col rounded-2xl border border-slate-200 bg-white shadow-xs lg:w-80 lg:max-h-[calc(100vh-5.5rem)]">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
            <div className="flex items-center gap-2">
              <FolderArchive className="h-4 w-4 text-brand-navy" />
              <h1 className="text-sm font-bold text-brand-navy">Past Discussions</h1>
            </div>
            <button
              type="button"
              onClick={() => void loadSessions()}
              className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100 hover:text-brand-navy"
              title="Refresh sessions"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? 'animate-spin' : ''}`} />
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-2.5">
            {listError && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                {listError}
              </div>
            )}

            {!loadingList && !listError && sessions.length === 0 && (
              <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500">
                No completed discussion packages yet. Start a new Personal Discussion to generate
                one.
              </div>
            )}

            <div className="space-y-2">
              {sessions.map((item) => {
                const isSelected = item.session_id === routeSessionId;
                return (
                  <button
                    key={item.session_id}
                    type="button"
                    onClick={() =>
                      navigate(`/discussions/${encodeURIComponent(item.session_id)}`)
                    }
                    className={`w-full rounded-xl border p-3 text-left transition ${
                      isSelected
                        ? 'border-brand-navy bg-brand-navy/5 ring-1 ring-brand-navy/20'
                        : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-bold text-brand-navy">
                        {item.applicant_name || 'Applicant'}
                      </span>
                      <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600">
                        {item.language.toUpperCase()}
                      </span>
                    </div>

                    <div className="mt-1 truncate font-mono text-[10px] text-slate-500">
                      {item.session_id}
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px] font-semibold">
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-700 tabular-nums">
                        {item.completed_questions}/{item.total_questions} Qs
                      </span>
                      {item.video_available ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-emerald-700">
                          <Video className="h-2.5 w-2.5" />
                          Video
                        </span>
                      ) : isRecordingInProgress(item.recording_status) ? (
                        <span className="inline-flex animate-pulse items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-amber-800">
                          <Hourglass className="h-2.5 w-2.5" />
                          Compositing
                        </span>
                      ) : isRecordingErrored(item.recording_status) ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-rose-700">
                          <AlertTriangle className="h-2.5 w-2.5" />
                          Error
                        </span>
                      ) : null}
                      {item.risk_flags_count > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-rose-700">
                          <ShieldAlert className="h-2.5 w-2.5" />
                          {item.risk_flags_count} Flag{item.risk_flags_count > 1 ? 's' : ''}
                        </span>
                      )}
                    </div>

                    <div className="mt-1.5 flex items-center gap-1 text-[10px] text-slate-400">
                      <Clock className="h-3 w-3" />
                      <span>{new Date(item.created_at).toLocaleString()}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </aside>

        {/* Right Workspace: Selected Discussion Package */}
        <section className="flex min-w-0 flex-1 flex-col gap-5">
          {loadingDetail && (
            <div className="flex flex-1 items-center justify-center rounded-2xl border border-slate-200 bg-white p-12 text-sm text-slate-500">
              Loading Discussion Package...
            </div>
          )}

          {detailError && !loadingDetail && (
            <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-800">
              {detailError}
            </div>
          )}

          {!selectedDetail && !loadingDetail && !detailError && (
            <div className="flex flex-1 flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center">
              <FolderArchive className="mb-3 h-10 w-10 text-slate-300" />
              <h2 className="text-base font-bold text-brand-navy">Select a Discussion Package</h2>
              <p className="mt-1 max-w-md text-xs text-slate-500">
                Choose a past interview from the list on the left to inspect its compliance video
                recording, canonical English credit JSON, underwriting Q&amp;A table, and interactive
                timestamped transcript.
              </p>
            </div>
          )}

          {selectedDetail && !loadingDetail && (
            <>
              {/* Package Header Summary */}
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div>
                    <span className="text-[11px] font-bold uppercase tracking-wider text-brand-gold-dark">
                      {brandName} Discussion Package
                    </span>
                    <h2 className="mt-0.5 text-xl font-bold text-brand-navy">
                      {selectedDetail.applicant_name || 'Applicant Discussion'}
                    </h2>
                    <p className="mt-0.5 font-mono text-xs text-slate-500">
                      Session ID: {selectedDetail.session_id}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs font-semibold">
                    <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-slate-700">
                      <Globe className="h-3.5 w-3.5 text-brand-navy" />
                      {selectedDetail.language === 'hi-in' ? 'Hindi (hi-in)' : 'English (en-in)'}
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-brand-navy tabular-nums">
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                      {selectedDetail.qa_answers.length}/{detailTotalQuestions} Q&amp;As
                    </span>
                    {selectedDetail.token_usage && (
                      <span className="rounded-lg border border-brand-gold/40 bg-brand-gold-light/70 px-2.5 py-1 text-brand-navy tabular-nums">
                        Cost: {formatInr(selectedDetail.token_usage.cost_inr)}
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Row 1: HTML5 Video Recording Viewer + Risk Flags & Application JSON */}
              <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
                {/* (b) HTML5 Video Recording Viewer */}
                <div className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs xl:col-span-7">
                  <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/80 px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <Video className="h-4 w-4 text-brand-navy" />
                      <h3 className="text-xs font-bold uppercase tracking-wider text-brand-navy">
                        Side-by-Side Compliance Recording
                      </h3>
                    </div>
                    {selectedDetail.video_available ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold uppercase text-emerald-800">
                        <CheckCircle2 className="h-3 w-3" />
                        Ready
                      </span>
                    ) : isRecordingInProgress(selectedDetail.recording_status) ? (
                      <span
                        data-testid="compositing-status-pill"
                        className="inline-flex animate-pulse items-center gap-1.5 rounded-full border border-amber-300 bg-amber-100 px-2.5 py-0.5 text-[10px] font-bold uppercase text-amber-900"
                      >
                        <Hourglass className="h-3 w-3 animate-spin" />
                        Compositing...
                      </span>
                    ) : isRecordingErrored(selectedDetail.recording_status) ? (
                      <span
                        data-testid="compositing-error-pill"
                        className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-100 px-2.5 py-0.5 text-[10px] font-bold uppercase text-rose-800"
                      >
                        <AlertTriangle className="h-3 w-3" />
                        Compositing Error
                      </span>
                    ) : (
                      <span className="rounded-full bg-slate-200/80 px-2 py-0.5 text-[10px] font-bold uppercase text-slate-700">
                        {selectedDetail.recording_status}
                      </span>
                    )}
                  </div>

                  <div className="flex flex-1 items-center justify-center bg-slate-950 p-3">
                    {selectedDetail.video_available ? (
                      <video
                        key={`${selectedDetail.session_id}-${videoReloadToken}`}
                        ref={videoPlayerRef}
                        controls
                        preload="metadata"
                        src={
                          videoReloadToken > 0
                            ? `${getSessionVideoUrl(selectedDetail.session_id)}?v=${videoReloadToken}`
                            : getSessionVideoUrl(selectedDetail.session_id)
                        }
                        className="aspect-video w-full rounded-lg bg-black object-contain"
                      />
                    ) : isRecordingInProgress(selectedDetail.recording_status) ? (
                      <div className="flex aspect-video w-full flex-col items-center justify-center rounded-lg border border-amber-500/30 bg-slate-900 p-6 text-center text-slate-200">
                        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-amber-500/15 text-amber-400">
                          <Hourglass className="h-6 w-6 animate-pulse" />
                        </div>
                        <p className="text-sm font-bold text-amber-300">
                          Compositing Side-by-Side Recording...
                        </p>
                        <p className="mt-1.5 max-w-sm text-xs text-slate-400">
                          Encoding 768×432 @ 15 FPS video with 24 kHz audio. Checking status
                          automatically — the player will load as soon as it is ready.
                        </p>
                      </div>
                    ) : isRecordingErrored(selectedDetail.recording_status) ? (
                      <div className="flex aspect-video w-full flex-col items-center justify-center rounded-lg border border-rose-500/40 bg-slate-900 p-6 text-center text-rose-200">
                        <AlertTriangle className="mb-2 h-8 w-8 text-rose-400" />
                        <p className="text-sm font-bold text-rose-300">
                          Recording Compositing Failed
                        </p>
                        <p className="mt-1 max-w-sm text-xs text-rose-200/80">
                          {selectedDetail.recording_skip_reason ||
                            'An error occurred while compositing the side-by-side recording.'}
                        </p>
                      </div>
                    ) : (
                      <div className="flex aspect-video w-full flex-col items-center justify-center rounded-lg border border-slate-800 bg-slate-900 p-6 text-center text-slate-300">
                        <Video className="mb-2 h-8 w-8 text-slate-500" />
                        <p className="text-sm font-semibold">Recording Unavailable</p>
                        <p className="mt-1 max-w-sm text-xs text-slate-400">
                          {selectedDetail.recording_skip_reason ||
                            `Recording status: ${selectedDetail.recording_status}.`}
                        </p>
                      </div>
                    )}
                  </div>
                </div>

                {/* (a) Application Details, Risk Flags & Canonical English Credit JSON */}
                <div className="flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs xl:col-span-5">
                  <div className="flex items-center gap-2 border-b border-slate-100 pb-2">
                    <FileJson className="h-4 w-4 text-brand-navy" />
                    <h3 className="text-xs font-bold uppercase tracking-wider text-brand-navy">
                      Risk Flags &amp; Canonical English Credit JSON
                    </h3>
                  </div>

                  {/* Risk Flags */}
                  {selectedDetail.risk_flags.length > 0 ? (
                    <div className="space-y-2">
                      {selectedDetail.risk_flags.map((flag, idx) => (
                        <div
                          key={`${flag.code}-${idx}`}
                          className={`rounded-xl border p-2.5 text-xs ${
                            flag.severity === 'HIGH'
                              ? 'border-rose-200 bg-rose-50 text-rose-950'
                              : 'border-amber-200 bg-amber-50 text-amber-950'
                          }`}
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-mono text-[11px] font-bold">{flag.code}</span>
                            <span className="rounded bg-rose-600 px-1.5 py-0.5 text-[9px] font-bold text-white">
                              {flag.severity}
                            </span>
                          </div>
                          <p className="mt-1 text-[11px]">{flag.description}</p>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      <span>No risk flags raised during this discussion.</span>
                    </div>
                  )}

                  {/* Financial Validation Summary */}
                  {selectedDetail.financial_validation && (
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs">
                      <div className="flex items-center justify-between font-bold text-brand-navy">
                        <span>Financial Consistency</span>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] ${
                            selectedDetail.financial_validation.is_consistent
                              ? 'bg-emerald-100 text-emerald-800'
                              : 'bg-amber-100 text-amber-800'
                          }`}
                        >
                          {selectedDetail.financial_validation.is_consistent
                            ? 'CONSISTENT'
                            : 'DISCREPANCY'}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] text-slate-600">
                        {selectedDetail.financial_validation.summary}
                      </p>
                    </div>
                  )}

                  {/* Raw Canonical Credit JSON */}
                  <div className="flex-1 overflow-hidden rounded-xl border border-slate-200 bg-slate-950">
                    <pre className="max-h-64 overflow-auto p-3 font-mono text-[11px] leading-relaxed text-emerald-300">
                      {JSON.stringify(selectedDetail.credit_facts, null, 2)}
                    </pre>
                  </div>
                </div>
              </div>

              {/* Row 2: (c) Structured 18-Q Q&A Table */}
              <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
                <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/80 px-4 py-3">
                  <div className="flex items-center gap-2">
                    <Table2 className="h-4 w-4 text-brand-navy" />
                    <h3 className="text-xs font-bold uppercase tracking-wider text-brand-navy">
                      Structured {detailTotalQuestions}-Question Underwriting Table (Canonical English)
                    </h3>
                  </div>
                  <span className="text-xs font-semibold text-slate-500">
                    {selectedDetail.qa_answers.length} captured
                  </span>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                        <th className="px-4 py-2.5">ID</th>
                        <th className="px-4 py-2.5">Category</th>
                        <th className="px-4 py-2.5">Question</th>
                        <th className="px-4 py-2.5">Captured Answer (EN)</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {selectedDetail.qa_answers.length === 0 ? (
                        <tr>
                          <td colSpan={4} className="px-4 py-6 text-center text-slate-400">
                            <AlertTriangle className="mx-auto mb-1 h-4 w-4" />
                            No Q&amp;A entries were recorded for this session.
                          </td>
                        </tr>
                      ) : (
                        selectedDetail.qa_answers.map((qa) => (
                          <tr key={qa.question_id} className="hover:bg-slate-50/80">
                            <td className="whitespace-nowrap px-4 py-2.5 font-mono font-bold text-brand-navy">
                              {qa.question_id}
                            </td>
                            <td className="whitespace-nowrap px-4 py-2.5">
                              <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700">
                                {qa.category}
                              </span>
                            </td>
                            <td className="px-4 py-2.5 font-medium text-slate-700">
                              {qa.question_text}
                            </td>
                            <td className="px-4 py-2.5 font-semibold text-slate-900">
                              <div className="flex flex-wrap items-center gap-2">
                                <span>{qa.answer_en}</span>
                                {qa.is_revised && (
                                  <span
                                    title={
                                      qa.previous_answers && qa.previous_answers.length > 0
                                        ? `Previous: ${qa.previous_answers.join(' -> ')}`
                                        : 'Revised by applicant'
                                    }
                                    className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-bold text-sky-700"
                                  >
                                    Updated (v{qa.revision_count ?? 2})
                                  </span>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Row 3: (d) Full Timestamped Transcript (click to seek video) */}
              <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
                <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/80 px-4 py-3">
                  <div className="flex items-center gap-2">
                    <MessageSquareText className="h-4 w-4 text-brand-navy" />
                    <h3 className="text-xs font-bold uppercase tracking-wider text-brand-navy">
                      Full Timestamped Transcript
                    </h3>
                  </div>
                  <span className="text-[11px] font-medium text-slate-500">
                    Click any line to jump the video player to that moment
                  </span>
                </div>

                <div className="max-h-96 divide-y divide-slate-100 overflow-y-auto">
                  {selectedDetail.transcript.length === 0 ? (
                    <div className="p-6 text-center text-xs text-slate-400">
                      No transcript lines recorded for this session.
                    </div>
                  ) : (
                    selectedDetail.transcript.map((line) => {
                      const isActive = activeTranscriptId === line.id;
                      return (
                        <button
                          key={line.id}
                          type="button"
                          onClick={() => handleSeekToTimestamp(line.offset_sec, line.id)}
                          className={`flex w-full items-start gap-3 px-4 py-2.5 text-left text-xs transition hover:bg-brand-navy/[0.04] ${
                            isActive ? 'bg-brand-gold-light/50' : ''
                          }`}
                        >
                          <span className="mt-0.5 inline-flex shrink-0 items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-brand-navy tabular-nums">
                            <PlayCircle className="h-3 w-3 text-brand-gold-dark" />
                            {formatDurationMMSS(line.offset_sec)}
                          </span>
                          <span
                            className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                              line.speaker === 'agent'
                                ? 'bg-brand-navy text-white'
                                : line.speaker === 'applicant'
                                ? 'bg-brand-gold-light text-brand-navy'
                                : 'bg-slate-200 text-slate-700'
                            }`}
                          >
                            {line.speaker === 'agent'
                              ? 'Credit Manager'
                              : line.speaker === 'applicant'
                              ? 'Applicant'
                              : 'System'}
                          </span>
                          <span className="flex-1 leading-relaxed text-slate-800">{line.text}</span>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            </>
          )}
        </section>
      </main>
    </div>
  );
};
