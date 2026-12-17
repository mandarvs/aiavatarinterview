import React, { useEffect, useRef } from 'react';
import { Subtitles } from 'lucide-react';
import { TranscriptLine } from '../types/interview';
import { formatDurationMMSS } from '../utils/audioMedia';

interface CaptionBarProps {
  lines: TranscriptLine[];
}

export const CaptionBar: React.FC<CaptionBarProps> = ({ lines }) => {
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [lines]);

  const recentLines = lines.slice(-4);

  return (
    <div className="flex h-20 shrink-0 items-center gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-2 shadow-xs">
      <div className="hidden sm:flex shrink-0 flex-col items-center justify-center rounded-xl bg-brand-navy/5 px-2.5 py-1.5 text-brand-navy">
        <Subtitles className="h-4 w-4" />
        <span className="mt-0.5 text-[9px] font-bold uppercase tracking-wider">Captions</span>
      </div>

      <div ref={scrollRef} className="h-full flex-1 space-y-1 overflow-y-auto pr-1 text-xs">
        {recentLines.length === 0 ? (
          <div className="flex h-full items-center text-slate-400">
            Synchronized live captions for the AI Credit Manager and Applicant will appear here...
          </div>
        ) : (
          recentLines.map((line) => (
            <div key={line.id} className="flex items-baseline gap-2 leading-snug">
              <span className="shrink-0 font-mono text-[10px] text-slate-400 tabular-nums">
                {formatDurationMMSS(line.offset_sec)}
              </span>
              <span
                className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${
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
              <span className="text-slate-800">{line.text}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
