import React, { useState } from 'react';
import { ChevronDown, ChevronUp, Cpu, Coins } from 'lucide-react';
import { TokenUsageSnapshot } from '../types/interview';
import { formatCompactNumber, formatInr, formatUsd } from '../utils/audioMedia';

interface TokenUsageWidgetProps {
  usage: TokenUsageSnapshot;
  compact?: boolean;
}

export const TokenUsageWidget: React.FC<TokenUsageWidgetProps> = ({ usage, compact = false }) => {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:border-brand-navy/40 hover:bg-white"
        title="Live AI Token Usage & Estimated Cost"
      >
        <Cpu className="h-3.5 w-3.5 text-brand-navy" />
        <span className="tabular-nums font-semibold text-brand-navy">
          {formatCompactNumber(usage.total_tokens)} tok
        </span>
        {!compact && (
          <span className="hidden sm:inline-flex items-center gap-1 rounded bg-brand-gold-light px-1.5 py-0.5 text-[11px] font-semibold text-brand-navy">
            {formatInr(usage.cost_inr)}
          </span>
        )}
        {expanded ? (
          <ChevronUp className="h-3.5 w-3.5 text-slate-500" />
        ) : (
          <ChevronDown className="h-3.5 w-3.5 text-slate-500" />
        )}
      </button>

      {expanded && (
        <div className="absolute right-0 top-full z-50 mt-2 w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-xl">
          <div className="mb-3 flex items-center justify-between border-b border-slate-100 pb-2">
            <div className="flex items-center gap-2">
              <Coins className="h-4 w-4 text-brand-gold-dark" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-brand-navy">
                Session Token Telemetry
              </h3>
            </div>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600 tabular-nums">
              {formatCompactNumber(usage.total_tokens)} total
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
              <div className="mb-1.5 flex items-center justify-between font-semibold text-slate-700">
                <span>Input</span>
                <span className="tabular-nums text-brand-navy">
                  {formatCompactNumber(usage.total_input_tokens)}
                </span>
              </div>
              <div className="space-y-1 text-[11px] text-slate-600">
                <div className="flex justify-between">
                  <span>Text ($0.75/M)</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.input_text_tokens)}</span>
                </div>
                <div className="flex justify-between">
                  <span>Audio ($3/M)</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.input_audio_tokens)}</span>
                </div>
                <div className="flex justify-between">
                  <span>Video ($1/M)</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.input_video_tokens)}</span>
                </div>
                <div className="flex justify-between border-t border-slate-200/70 pt-1 text-[10px] text-slate-500">
                  <span>Cached (0.1×)</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.cached_tokens)}</span>
                </div>
              </div>
            </div>

            <div className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
              <div className="mb-1.5 flex items-center justify-between font-semibold text-slate-700">
                <span>Output</span>
                <span className="tabular-nums text-brand-navy">
                  {formatCompactNumber(usage.total_output_tokens)}
                </span>
              </div>
              <div className="space-y-1 text-[11px] text-slate-600">
                <div className="flex justify-between">
                  <span>Text ($4.50/M)</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.output_text_tokens)}</span>
                </div>
                <div className="flex justify-between">
                  <span>Audio ($12/M)</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.output_audio_tokens)}</span>
                </div>
                <div className="flex justify-between">
                  <span>Avatar ($1/M)</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.output_video_tokens)}</span>
                </div>
                <div className="flex justify-between border-t border-slate-200/70 pt-1 text-[10px] text-slate-500">
                  <span>incl. Thoughts</span>
                  <span className="tabular-nums">{formatCompactNumber(usage.thought_tokens)}</span>
                </div>
              </div>
            </div>
          </div>

          <div className="mt-3 flex items-center justify-between rounded-lg border border-brand-gold/40 bg-brand-gold-light/60 px-3 py-2">
            <span className="text-xs font-semibold text-brand-navy">Est. Session Cost</span>
            <div className="text-right tabular-nums">
              <div className="text-xs font-bold text-brand-navy">{formatInr(usage.cost_inr)}</div>
              <div className="text-[11px] text-slate-600">{formatUsd(usage.cost_usd)}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
