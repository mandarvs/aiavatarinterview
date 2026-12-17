import React, { useEffect, useRef } from 'react';
import {
  CheckCircle2,
  ShieldAlert,
  Calculator,
  ClipboardList,
  Radio,
} from 'lucide-react';
import {
  CategoryMetadata,
  FinancialValidationResult,
  QaEntry,
  QuestionMetadata,
  RiskFlag,
} from '../types/interview';
import { formatInr } from '../utils/audioMedia';

interface TelemetryProgressDockProps {
  qaEntries: QaEntry[];
  financialValidation: FinancialValidationResult | null;
  riskFlags: RiskFlag[];
  questions?: QuestionMetadata[];
  categories?: CategoryMetadata[];
  totalQuestions?: number;
}

export const TelemetryProgressDock: React.FC<TelemetryProgressDockProps> = ({
  qaEntries,
  financialValidation,
  riskFlags,
  questions = [],
  categories,
  totalQuestions,
}) => {
  const activeQuestionRef = useRef<HTMLDivElement | null>(null);
  const qaCardRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const prevSnapshotsRef = useRef<Record<string, string>>({});

  const effectiveTotal =
    totalQuestions && totalQuestions > 0
      ? totalQuestions
      : questions.length > 0
      ? questions.length
      : 18;

  const completedCount = qaEntries.length;
  const answeredNumbers = new Set(qaEntries.map((q) => q.question_number));

  let nextQuestionMeta: QuestionMetadata | null = null;
  if (completedCount < effectiveTotal) {
    if (questions.length > 0) {
      nextQuestionMeta = questions.find((q) => !answeredNumbers.has(q.number)) ?? null;
    } else {
      let nextNum = 1;
      while (answeredNumbers.has(nextNum) && nextNum <= effectiveTotal) {
        nextNum += 1;
      }
      if (nextNum <= effectiveTotal) {
        const qId = `Q${String(nextNum).padStart(2, '0')}`;
        nextQuestionMeta = {
          id: qId,
          number: nextNum,
          category: 'General',
          label: `Question ${nextNum}`,
        };
      }
    }
  }

  const currentStep = nextQuestionMeta ? nextQuestionMeta.number : effectiveTotal;
  const overallPct = Math.min(100, Math.round((completedCount / effectiveTotal) * 100));

  // Auto-scroll smoothly:
  // - If an existing earlier Q&A was revised/re-answered, scroll directly to that updated card.
  // - Otherwise scroll to the current active question card (or latest captured Q&A when done).
  const qaFingerprint = qaEntries
    .map((q) => `${q.question_id}:${q.revision_count ?? 1}:${q.answer_en}`)
    .join('|');
  useEffect(() => {
    const prev = prevSnapshotsRef.current;
    let revisedId: string | null = null;
    const nextSnap: Record<string, string> = {};
    for (const q of qaEntries) {
      const sig = `${q.revision_count ?? 1}:${q.answer_en}`;
      nextSnap[q.question_id] = sig;
      if (prev[q.question_id] !== undefined && prev[q.question_id] !== sig) {
        revisedId = q.question_id;
      }
    }
    prevSnapshotsRef.current = nextSnap;

    const targetEl = revisedId ? qaCardRefs.current[revisedId] : activeQuestionRef.current;
    if (targetEl && typeof targetEl.scrollIntoView === 'function') {
      targetEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [qaFingerprint, qaEntries]);

  const categoryCounts: Record<string, number> = {};
  for (const qa of qaEntries) {
    categoryCounts[qa.category] = (categoryCounts[qa.category] || 0) + 1;
  }

  const effectiveCategories: CategoryMetadata[] = (() => {
    if (categories && categories.length > 0) {
      return categories;
    }
    if (questions.length > 0) {
      const counts = new Map<string, number>();
      for (const q of questions) {
        counts.set(q.category, (counts.get(q.category) ?? 0) + 1);
      }
      return Array.from(counts.entries()).map(([key, count]) => ({
        key,
        label: key,
        count,
      }));
    }
    if (qaEntries.length > 0) {
      const counts = new Map<string, number>();
      for (const qa of qaEntries) {
        counts.set(qa.category, (counts.get(qa.category) ?? 0) + 1);
      }
      return Array.from(counts.entries()).map(([key, count]) => ({
        key,
        label: key,
        count,
      }));
    }
    return [];
  })();

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
      {/* Header + Step Counter */}
      <div className="shrink-0 border-b border-slate-100 bg-slate-50/80 px-3.5 py-2.5">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <ClipboardList className="h-4 w-4 text-brand-navy" />
            <span className="text-xs font-bold text-brand-navy">Credit Telemetry</span>
          </div>
          <span className="rounded-full bg-brand-navy px-2.5 py-0.5 text-[11px] font-bold text-white tabular-nums">
            Step {completedCount >= effectiveTotal ? effectiveTotal : currentStep} of{' '}
            {effectiveTotal}
          </span>
        </div>

        {/* Overall Progress Bar */}
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
          <div
            className="h-full rounded-full bg-brand-gold transition-all duration-300"
            style={{ width: `${overallPct}%` }}
          />
        </div>

        {/* Category Progress Pills */}
        {effectiveCategories.length > 0 && (
          <div
            className="mt-2 grid gap-1.5"
            style={{
              gridTemplateColumns: `repeat(${Math.min(4, effectiveCategories.length)}, minmax(0, 1fr))`,
            }}
          >
            {effectiveCategories.map((cat) => {
              const done = categoryCounts[cat.key] ?? 0;
              const complete = cat.count > 0 && done >= cat.count;
              const active = done > 0 && !complete;
              return (
                <div
                  key={cat.key}
                  className={`rounded-lg border px-1.5 py-1 text-center text-[10px] font-semibold ${
                    complete
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                      : active
                      ? 'border-brand-gold bg-brand-gold-light/60 text-brand-navy'
                      : 'border-slate-200 bg-white text-slate-500'
                  }`}
                >
                  <div className="truncate">{cat.label}</div>
                  <div className="tabular-nums text-[9px] opacity-85">
                    {done}/{cat.count}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Scrollable Telemetry Body */}
      <div className="flex-1 space-y-3 overflow-y-auto p-3.5">
        {/* Risk Flag Alerts */}
        {riskFlags.length > 0 && (
          <div className="space-y-2">
            <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-rose-700">
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>Risk &amp; Bureau Alerts ({riskFlags.length})</span>
            </div>
            {riskFlags.map((flag, idx) => {
              const isHigh = flag.severity === 'HIGH';
              const isMed = flag.severity === 'MEDIUM';
              return (
                <div
                  key={`${flag.code}-${idx}`}
                  className={`rounded-xl border p-2.5 text-xs ${
                    isHigh
                      ? 'border-rose-200 bg-rose-50 text-rose-950'
                      : isMed
                      ? 'border-amber-200 bg-amber-50 text-amber-950'
                      : 'border-sky-200 bg-sky-50 text-sky-950'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[10px] font-bold uppercase tracking-tight">
                      {flag.code}
                    </span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[9px] font-bold ${
                        isHigh
                          ? 'bg-rose-600 text-white'
                          : isMed
                          ? 'bg-amber-500 text-white'
                          : 'bg-sky-600 text-white'
                      }`}
                    >
                      {flag.severity}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] leading-snug">{flag.description}</p>
                </div>
              );
            })}
          </div>
        )}

        {/* Financial Validation Card */}
        {financialValidation && (
          <div
            className={`rounded-xl border p-3 text-xs ${
              financialValidation.is_consistent
                ? 'border-emerald-200 bg-emerald-50/70 text-emerald-950'
                : 'border-amber-200 bg-amber-50/80 text-amber-950'
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 font-bold">
                <Calculator className="h-3.5 w-3.5" />
                Financial Consistency Check
              </span>
              <span
                className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                  financialValidation.is_consistent
                    ? 'bg-emerald-600 text-white'
                    : 'bg-amber-600 text-white'
                }`}
              >
                {financialValidation.is_consistent ? 'CONSISTENT' : 'DISCREPANCY'}
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-snug">{financialValidation.summary}</p>
            {(financialValidation.stated_monthly_gross !== undefined ||
              financialValidation.stated_monthly_net !== undefined) && (
              <div className="mt-2 grid grid-cols-2 gap-1.5 rounded-lg bg-white/70 p-2 text-[10px] tabular-nums">
                {financialValidation.stated_monthly_gross !== undefined && (
                  <div>
                    <span className="text-slate-500">Stated Gross:</span>{' '}
                    <strong className="text-slate-900">
                      {formatInr(financialValidation.stated_monthly_gross)}
                    </strong>
                  </div>
                )}
                {financialValidation.computed_monthly_gross !== undefined && (
                  <div>
                    <span className="text-slate-500">Computed Gross:</span>{' '}
                    <strong className="text-slate-900">
                      {formatInr(financialValidation.computed_monthly_gross)}
                    </strong>
                  </div>
                )}
                {financialValidation.stated_monthly_net !== undefined && (
                  <div>
                    <span className="text-slate-500">Stated Net:</span>{' '}
                    <strong className="text-slate-900">
                      {formatInr(financialValidation.stated_monthly_net)}
                    </strong>
                  </div>
                )}
                {financialValidation.computed_monthly_net !== undefined && (
                  <div>
                    <span className="text-slate-500">Computed Net:</span>{' '}
                    <strong className="text-slate-900">
                      {formatInr(financialValidation.computed_monthly_net)}
                    </strong>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Captured Canonical English Q&As */}
        <div>
          <div className="mb-2 flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-slate-500">
            <span>
              Captured English Q&amp;A ({completedCount}/{effectiveTotal})
            </span>
            <span className="text-[10px] font-medium normal-case text-slate-400">
              Canonical EN
            </span>
          </div>

          <div className="space-y-2">
            {qaEntries.map((qa, idx) => {
              const meta = questions.find((q) => q.number === qa.question_number);
              const isLatestAndDone = !nextQuestionMeta && idx === qaEntries.length - 1;
              return (
                <div
                  key={qa.question_id}
                  ref={(node) => {
                    qaCardRefs.current[qa.question_id] = node;
                    if (isLatestAndDone) {
                      activeQuestionRef.current = node;
                    }
                  }}
                  className={`rounded-xl border p-2.5 text-xs transition hover:border-brand-navy/30 hover:bg-white ${
                    qa.is_revised
                      ? 'border-sky-200 bg-sky-50/40'
                      : 'border-slate-200 bg-slate-50/60'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                      <span className="font-mono text-[10px] font-bold text-brand-navy">
                        {qa.question_id}
                      </span>
                      <span className="truncate text-[11px] font-semibold text-slate-700">
                        {meta?.label ?? qa.question_text ?? qa.question_id}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-1">
                      {qa.is_revised && (
                        <span
                          title={
                            qa.previous_answers && qa.previous_answers.length > 0
                              ? `Previous answer: ${qa.previous_answers[qa.previous_answers.length - 1]}`
                              : 'Updated by applicant'
                          }
                          className="rounded bg-sky-100 px-1.5 py-0.5 text-[9px] font-bold text-sky-700"
                        >
                          Updated
                        </span>
                      )}
                      <span className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[9px] font-semibold text-slate-600">
                        {qa.category}
                      </span>
                    </div>
                  </div>
                  <p className="mt-1 pl-5 text-xs font-medium text-slate-900">{qa.answer_en}</p>
                </div>
              );
            })}

            {nextQuestionMeta && (
              <div
                ref={activeQuestionRef}
                data-testid="active-question-card"
                className="rounded-xl border border-brand-gold bg-brand-gold-light/40 p-2.5 text-xs shadow-2xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <Radio className="h-3.5 w-3.5 shrink-0 animate-pulse text-brand-navy" />
                    <span className="font-mono text-[10px] font-bold text-brand-navy">
                      {nextQuestionMeta.id}
                    </span>
                    <span className="truncate text-[11px] font-bold text-brand-navy">
                      {nextQuestionMeta.label}
                    </span>
                  </div>
                  <span className="shrink-0 rounded bg-brand-navy/10 px-1.5 py-0.5 text-[9px] font-bold text-brand-navy">
                    Current
                  </span>
                </div>
                <p className="mt-1 pl-5 text-[11px] italic text-slate-600">
                  Listening for response — canonical English answer will appear here...
                </p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
