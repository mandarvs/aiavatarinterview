import React from 'react';
import {
  Mic,
  MicOff,
  Video,
  VideoOff,
  RotateCcw,
  Volume2,
  PhoneOff,
} from 'lucide-react';

interface ActionDockProps {
  micMuted: boolean;
  onToggleMic: () => void;
  cameraMuted: boolean;
  onToggleCamera: () => void;
  onRepeatQuestion: () => void;
  onEndDiscussion: () => void;
  audioOutputDevices: MediaDeviceInfo[];
  selectedAudioOutputId: string;
  onSelectAudioOutput: (deviceId: string) => void;
  disabled?: boolean;
}

export const ActionDock: React.FC<ActionDockProps> = ({
  micMuted,
  onToggleMic,
  cameraMuted,
  onToggleCamera,
  onRepeatQuestion,
  onEndDiscussion,
  audioOutputDevices,
  selectedAudioOutputId,
  onSelectAudioOutput,
  disabled = false,
}) => {
  return (
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-white px-4 py-2.5 shadow-xs">
      {/* Left Controls: Mic, Camera, Repeat */}
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onToggleMic}
          disabled={disabled}
          className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
            micMuted
              ? 'border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100'
              : 'border border-slate-200 bg-slate-50 text-slate-800 hover:border-brand-navy/40 hover:bg-white'
          }`}
        >
          {micMuted ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4 text-brand-navy" />}
          <span>{micMuted ? 'Unmute Mic' : 'Mute Mic'}</span>
        </button>

        <button
          type="button"
          onClick={onToggleCamera}
          disabled={disabled}
          className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
            cameraMuted
              ? 'border border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100'
              : 'border border-slate-200 bg-slate-50 text-slate-800 hover:border-brand-navy/40 hover:bg-white'
          }`}
        >
          {cameraMuted ? (
            <VideoOff className="h-4 w-4" />
          ) : (
            <Video className="h-4 w-4 text-brand-navy" />
          )}
          <span className="hidden sm:inline">
            {cameraMuted ? 'Resume Camera' : 'Camera Privacy'}
          </span>
        </button>

        <button
          type="button"
          onClick={onRepeatQuestion}
          disabled={disabled}
          className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-semibold text-brand-navy transition hover:border-brand-navy hover:bg-white disabled:opacity-50"
        >
          <RotateCcw className="h-4 w-4 text-brand-gold-dark" />
          <span className="hidden md:inline">Repeat Question</span>
        </button>
      </div>

      {/* Right Controls: Speaker Selector & End Discussion */}
      <div className="flex items-center gap-2.5">
        <div className="hidden sm:flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5">
          <Volume2 className="h-3.5 w-3.5 text-slate-500" />
          <select
            value={selectedAudioOutputId}
            onChange={(e) => onSelectAudioOutput(e.target.value)}
            aria-label="Audio Output Device"
            className="max-w-[160px] bg-transparent text-xs font-medium text-slate-700 focus:outline-none"
          >
            {audioOutputDevices.length === 0 && <option value="">Default Speaker</option>}
            {audioOutputDevices.map((d, idx) => (
              <option key={d.deviceId || idx} value={d.deviceId}>
                {d.label || `Speaker ${idx + 1}`}
              </option>
            ))}
          </select>
        </div>

        <button
          type="button"
          onClick={onEndDiscussion}
          className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2 text-xs font-bold text-white shadow-xs transition hover:bg-rose-700"
        >
          <PhoneOff className="h-4 w-4" />
          <span>End Discussion</span>
        </button>
      </div>
    </div>
  );
};
