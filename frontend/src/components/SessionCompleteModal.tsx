import React from 'react';
import { CheckCircle2, FolderOpen, Video, ShieldAlert, ArrowRight } from 'lucide-react';
import { RecordingState, SessionCompletePayload } from '../types/interview';

interface SessionCompleteModalProps {
  open: boolean;
  isManualEnd?: boolean;
  sessionId: string;
  payload: SessionCompletePayload | null;
  completedQuestions: number;
  totalQuestions?: number;
  riskFlagsCount: number;
  recordingState: RecordingState;
  onOpenPackage: (sessionId: string) => void;
  onClose: () => void;
}

export const SessionCompleteModal: React.FC<SessionCompleteModalProps> = ({
  open,
  isManualEnd = false,
  sessionId,
  payload,
  completedQuestions,
  totalQuestions = 18,
  riskFlagsCount,
  recordingState,
  onOpenPackage,
  onClose,
}) => {
  if (!open) return null;

  const finalRecState = payload?.recording_status ?? recordingState;
  const totalQ = payload?.total_questions ?? totalQuestions;
  const doneQ = payload?.completed_questions ?? completedQuestions;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="session-complete-title"
    >
      <div className="w-full max-w-lg overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="bg-brand-navy px-6 py-5 text-white">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/20">
              <CheckCircle2 className="h-6 w-6 text-emerald-400" />
            </div>
            <div>
              <h2 id="session-complete-title" className="text-lg font-bold">
                {isManualEnd ? 'End Personal Discussion?' : 'Personal Discussion Complete'}
              </h2>
              <p className="text-xs text-slate-200">
                Session ID: <span className="font-mono">{sessionId}</span>
              </p>
            </div>
          </div>
        </div>

        <div className="space-y-4 px-6 py-5 text-sm text-slate-700">
          <p className="leading-relaxed">
            {isManualEnd
              ? `You have completed ${doneQ} of ${totalQ} underwriting questions. Click "Stay Here" to continue the live interview, or finish now to finalize your recording and open the Discussion Package.`
              : payload?.summary ||
                'All underwriting interview questions have been captured and standardized in English. Your complete Discussion Package is ready for review.'}
          </p>

          <div className="grid grid-cols-3 gap-3 text-center">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="text-lg font-bold text-brand-navy tabular-nums">
                {doneQ}/{totalQ}
              </div>
              <div className="text-[11px] font-medium text-slate-500">Questions</div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center justify-center gap-1 text-lg font-bold text-amber-600 tabular-nums">
                <ShieldAlert className="h-4 w-4" />
                <span>{payload?.risk_flags_count ?? riskFlagsCount}</span>
              </div>
              <div className="text-[11px] font-medium text-slate-500">Risk Flags</div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center justify-center gap-1 text-xs font-bold uppercase text-brand-navy">
                <Video className="h-4 w-4 text-brand-gold-dark" />
                <span>{finalRecState}</span>
              </div>
              <div className="mt-1 text-[11px] font-medium text-slate-500">Recording</div>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-slate-100 bg-slate-50 px-6 py-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
          >
            Stay Here
          </button>
          <button
            type="button"
            onClick={() => onOpenPackage(sessionId)}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-navy px-5 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-brand-navy-dark"
          >
            <FolderOpen className="h-4 w-4 text-brand-gold" />
            <span>{isManualEnd ? 'End & Open Package' : 'Open Discussion Package'}</span>
            <ArrowRight className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  );
};
