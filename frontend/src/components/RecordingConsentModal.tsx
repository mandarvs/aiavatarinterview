import React from 'react';
import { Video, ShieldAlert, CheckCircle2, X } from 'lucide-react';

interface RecordingConsentModalProps {
  open: boolean;
  brandName?: string;
  onAgree: () => void;
  onDecline: () => void;
}

export const RecordingConsentModal: React.FC<RecordingConsentModalProps> = ({
  open,
  brandName = 'My Finance',
  onAgree,
  onDecline,
}) => {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="recording-consent-title"
    >
      <div className="w-full max-w-lg overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        {/* Top Banner */}
        <div className="flex items-center justify-between bg-brand-navy px-6 py-4 text-white">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/10">
              <Video className="h-5 w-5 text-brand-gold" />
            </div>
            <div>
              <h2 id="recording-consent-title" className="text-base font-bold">
                Video &amp; Audio Recording Consent
              </h2>
              <p className="text-xs text-slate-200">
                {brandName} Compliance &amp; Audit Requirement
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onDecline}
            className="rounded-lg p-1 text-slate-300 transition hover:bg-white/10 hover:text-white"
            aria-label="Close consent dialog"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="space-y-4 px-6 py-5 text-sm text-slate-700">
          <p className="leading-relaxed">
            This Personal Discussion session will record{' '}
            <strong className="text-brand-navy">
              both your video and audio streams alongside the AI Credit Manager&apos;s video and
              audio
            </strong>{' '}
            into a unified side-by-side compliance recording.
          </p>

          <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs text-amber-950">
            <div className="flex items-start gap-2.5">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div className="space-y-1">
                <p className="font-semibold">How your recording is used:</p>
                <ul className="list-disc space-y-1 pl-4 text-amber-900/90">
                  <li>
                    Stored securely inside the {brandName} Discussion Package for credit
                    underwriting verification and regulatory audit.
                  </li>
                  <li>
                    Recording begins automatically only once both video streams are active.
                  </li>
                  <li>
                    Declining will return you to setup without starting the session.
                  </li>
                </ul>
              </div>
            </div>
          </div>

          <p className="text-xs text-slate-500">
            By clicking <strong>&ldquo;I agree&rdquo;</strong>, you provide explicit consent to
            audio and video recording for this loan underwriting discussion.
          </p>
        </div>

        {/* Actions */}
        <div className="flex items-center justify-end gap-3 border-t border-slate-100 bg-slate-50 px-6 py-4">
          <button
            type="button"
            onClick={onDecline}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-100"
          >
            Decline
          </button>
          <button
            type="button"
            onClick={onAgree}
            className="inline-flex items-center gap-2 rounded-lg bg-brand-navy px-5 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-brand-navy-dark"
          >
            <CheckCircle2 className="h-4 w-4 text-brand-gold" />
            <span>I agree</span>
          </button>
        </div>
      </div>
    </div>
  );
};
