import React, { useEffect, useRef } from 'react';
import { Mic, MicOff, VideoOff, User } from 'lucide-react';

interface ApplicantVideoPaneProps {
  stream: MediaStream | null;
  cameraMuted: boolean;
  micMuted: boolean;
  micLevel: number;
}

export const ApplicantVideoPane: React.FC<ApplicantVideoPaneProps> = ({
  stream,
  cameraMuted,
  micMuted,
  micLevel,
}) => {
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.srcObject = stream;
    }
  }, [stream]);

  return (
    <div className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/80 px-3 py-1.5">
        <div className="flex items-center gap-1.5">
          <User className="h-3.5 w-3.5 text-brand-navy" />
          <span className="text-xs font-bold text-brand-navy">Applicant (You)</span>
        </div>
        <div className="flex items-center gap-2">
          {micMuted ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-semibold text-rose-700">
              <MicOff className="h-3 w-3" />
              Muted
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
              <Mic className="h-3 w-3" />
              Live
            </span>
          )}
        </div>
      </div>

      {/* Video Loopback */}
      <div className="relative aspect-video w-full overflow-hidden bg-slate-900">
        <video
          ref={videoRef}
          autoPlay
          muted
          playsInline
          className={`h-full w-full scale-x-[-1] object-contain object-center ${
            cameraMuted ? 'opacity-0' : 'opacity-100'
          }`}
        />

        {/* Facial Centering Guide */}
        {!cameraMuted && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <div className="h-28 w-22 rounded-full border border-dashed border-white/35" />
          </div>
        )}

        {/* Camera Off Overlay */}
        {cameraMuted && (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-slate-900 text-slate-300">
            <VideoOff className="mb-1.5 h-7 w-7 text-slate-400" />
            <span className="text-xs font-semibold">Camera Privacy Mode</span>
          </div>
        )}

        {/* Mic Energy Meter Overlay */}
        <div className="absolute bottom-2 left-2 right-2 flex items-center gap-2 rounded-lg bg-slate-900/70 px-2.5 py-1 backdrop-blur-xs">
          {micMuted ? (
            <MicOff className="h-3 w-3 shrink-0 text-rose-400" />
          ) : (
            <Mic className="h-3 w-3 shrink-0 text-emerald-400" />
          )}
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-700">
            <div
              className={`h-full rounded-full transition-all duration-75 ${
                micMuted ? 'bg-rose-500/40' : 'bg-emerald-400'
              }`}
              style={{ width: `${micMuted ? 0 : Math.max(4, Math.min(100, micLevel))}%` }}
            />
          </div>
        </div>
      </div>
    </div>
  );
};
