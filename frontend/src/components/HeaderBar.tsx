import React from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  ShieldCheck,
  Clock,
  Activity,
  FolderArchive,
  Video,
  Globe,
} from 'lucide-react';
import {
  InterviewLanguage,
  RecordingState,
  TokenUsageSnapshot,
  EMPTY_TOKEN_USAGE,
} from '../types/interview';
import { formatDurationMMSS } from '../utils/audioMedia';
import { TokenUsageWidget } from './TokenUsageWidget';

interface HeaderBarProps {
  brandName?: string;
  inCall?: boolean;
  language?: InterviewLanguage;
  onLanguageSwitch?: (lang: InterviewLanguage) => void;
  rttMs?: number | null;
  callDurationSec?: number;
  recordingState?: RecordingState;
  recordingDurationSec?: number;
  tokenUsage?: TokenUsageSnapshot;
}

export const HeaderBar: React.FC<HeaderBarProps> = ({
  brandName = 'My Finance',
  inCall = false,
  language = 'en-in',
  onLanguageSwitch,
  rttMs = null,
  callDurationSec = 0,
  recordingState = 'disabled',
  recordingDurationSec = 0,
  tokenUsage = EMPTY_TOKEN_USAGE,
}) => {
  const location = useLocation();
  const isHttps = typeof window !== 'undefined' && window.location.protocol === 'https:';
  const isDiscussionsPage = location.pathname.startsWith('/discussions');

  const latencyColor =
    rttMs === null
      ? 'text-slate-500 bg-slate-100 border-slate-200'
      : rttMs < 150
      ? 'text-emerald-700 bg-emerald-50 border-emerald-200'
      : rttMs < 350
      ? 'text-amber-700 bg-amber-50 border-amber-200'
      : 'text-rose-700 bg-rose-50 border-rose-200';

  return (
    <header className="sticky top-0 z-40 flex h-14 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-4 shadow-xs">
      {/* Left: Brand Logo & SSL/Local Badge */}
      <div className="flex items-center gap-3">
        <Link to="/" className="flex items-center gap-2.5">
          <img
            src="/my-finance-logo.svg"
            alt={brandName}
            className="h-8 w-auto object-contain"
          />
          <div className="hidden md:flex flex-col border-l border-slate-200 pl-3">
            <span className="text-xs font-bold tracking-tight text-brand-navy">
              AI Personal Discussion
            </span>
            <span className="text-[10px] font-medium text-slate-500">
              Credit Underwriting Desk
            </span>
          </div>
        </Link>

        <span
          className={`hidden sm:inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
            isHttps
              ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
              : 'border-slate-200 bg-slate-50 text-slate-600'
          }`}
        >
          <ShieldCheck className="h-3 w-3" />
          {isHttps ? 'SSL Encrypted' : 'Local Secure'}
        </span>
      </div>

      {/* Center: Live Call Telemetry */}
      {inCall && (
        <div className="flex items-center gap-2 sm:gap-3">
          {/* Persistent [EN | HI] Language Toggle */}
          {onLanguageSwitch && (
            <div
              className="flex items-center rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold"
              role="group"
              aria-label="Interview Language"
            >
              <Globe className="mx-1.5 h-3.5 w-3.5 text-slate-500 hidden sm:block" />
              <button
                type="button"
                onClick={() => onLanguageSwitch('en-in')}
                className={`rounded-md px-2 py-1 transition ${
                  language === 'en-in'
                    ? 'bg-brand-navy text-white shadow-xs'
                    : 'text-slate-600 hover:text-brand-navy'
                }`}
              >
                EN
              </button>
              <button
                type="button"
                onClick={() => onLanguageSwitch('hi-in')}
                className={`rounded-md px-2 py-1 transition ${
                  language === 'hi-in'
                    ? 'bg-brand-navy text-white shadow-xs'
                    : 'text-slate-600 hover:text-brand-navy'
                }`}
              >
                HI
              </button>
            </div>
          )}

          {/* RTT Latency Badge */}
          <div
            className={`hidden lg:flex items-center gap-1.5 rounded-lg border px-2 py-1 text-xs font-semibold tabular-nums ${latencyColor}`}
            title="WebSocket Round-Trip Latency"
          >
            <Activity className="h-3.5 w-3.5" />
            <span>{rttMs !== null ? `${rttMs} ms` : '-- ms'}</span>
          </div>

          {/* Active Call Timer */}
          <div className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-brand-navy tabular-nums">
            <Clock className="h-3.5 w-3.5 text-brand-navy" />
            <span>{formatDurationMMSS(callDurationSec)}</span>
          </div>

          {/* Pulsing Red REC Indicator */}
          {recordingState === 'recording' && (
            <div className="flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-bold text-rose-700 tabular-nums">
              <span className="relative flex h-2.5 w-2.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-rose-500 opacity-75" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-rose-600" />
              </span>
              <span>REC {formatDurationMMSS(recordingDurationSec)}</span>
            </div>
          )}

          {recordingState === 'waiting' && (
            <div className="hidden sm:flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-700">
              <span className="h-2 w-2 rounded-full bg-amber-500" />
              <span>REC Standby</span>
            </div>
          )}
        </div>
      )}

      {/* Right: Token Widget + Nav */}
      <div className="flex items-center gap-2.5">
        <TokenUsageWidget usage={tokenUsage} />

        {isDiscussionsPage ? (
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-navy px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-brand-navy-dark"
          >
            <Video className="h-3.5 w-3.5 text-brand-gold" />
            <span>New Discussion</span>
          </Link>
        ) : (
          <Link
            to="/discussions"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-brand-navy transition hover:border-brand-navy hover:bg-slate-50"
          >
            <FolderArchive className="h-3.5 w-3.5 text-brand-gold-dark" />
            <span className="hidden sm:inline">Past Discussions</span>
          </Link>
        )}
      </div>
    </header>
  );
};
