import {
  AppConfig,
  CreateSessionRequest,
  CreateSessionResponse,
  EMPTY_TOKEN_USAGE,
  FinancialValidationResult,
  InterviewLanguage,
  QaEntry,
  QuestionCategory,
  QuestionMetadata,
  RecordingState,
  RiskFlag,
  SessionDetailPackage,
  SessionSummaryItem,
  TokenUsageSnapshot,
  TranscriptLine,
} from '../types/interview';

const API_BASE = '/api';

export function buildWsUrl(path: string): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}${path}`;
}

export function getSessionVideoUrl(sessionId: string): string {
  return `${API_BASE}/sessions/${encodeURIComponent(sessionId)}/video`;
}

export async function fetchAppConfig(): Promise<AppConfig> {
  try {
    const res = await fetch(`${API_BASE}/config`);
    if (!res.ok) {
      return {};
    }
    return (await res.json()) as AppConfig;
  } catch {
    return {};
  }
}

export async function createSession(
  payload: CreateSessionRequest
): Promise<CreateSessionResponse> {
  const res = await fetch(`${API_BASE}/sessions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => res.statusText);
    throw new Error(`Failed to create session (${res.status}): ${errText}`);
  }
  const data = (await res.json()) as Record<string, unknown>;
  const sessionId = String(data.session_id ?? data.id ?? '');
  if (!sessionId) {
    throw new Error('Backend did not return a session_id');
  }
  return {
    session_id: sessionId,
    language: (data.language as InterviewLanguage) ?? payload.language,
    recording_enabled: Boolean(data.recording_enabled ?? payload.recording_enabled),
    recording_consent: Boolean(data.recording_consent ?? payload.recording_consent),
    created_at: typeof data.created_at === 'string' ? data.created_at : undefined,
    status: typeof data.status === 'string' ? data.status : undefined,
  };
}

export function normalizeTokenUsage(raw: unknown): TokenUsageSnapshot {
  if (!raw || typeof raw !== 'object') {
    return { ...EMPTY_TOKEN_USAGE };
  }
  const outer = raw as Record<string, unknown>;
  const d =
    outer.usage && typeof outer.usage === 'object'
      ? (outer.usage as Record<string, unknown>)
      : outer;
  const inputObj =
    (d.input_tokens as Record<string, unknown> | undefined) ??
    (d.input as Record<string, unknown> | undefined) ??
    {};
  const outputObj =
    (d.output_tokens as Record<string, unknown> | undefined) ??
    (d.output as Record<string, unknown> | undefined) ??
    {};

  const inputText = Number(d.input_text_tokens ?? inputObj.text ?? 0) || 0;
  const inputAudio = Number(d.input_audio_tokens ?? inputObj.audio ?? 0) || 0;
  const inputVideo = Number(d.input_video_tokens ?? inputObj.video ?? d.input_image_tokens ?? 0) || 0;
  const cachedTokens =
    Number(d.total_cached_tokens ?? d.cached_content_token_count ?? 0) || 0;
  const toolUseInputTokens = Number(d.tool_use_input_tokens ?? 0) || 0;

  const outputText = Number(d.output_text_tokens ?? outputObj.text ?? 0) || 0;
  const outputAudio = Number(d.output_audio_tokens ?? outputObj.audio ?? 0) || 0;
  const outputVideo = Number(d.output_video_tokens ?? outputObj.video ?? 0) || 0;
  const thoughtTokens = Number(d.thought_tokens ?? d.thoughts_token_count ?? 0) || 0;

  const totalInput =
    Number(d.total_input_tokens ?? d.prompt_token_count ?? 0) ||
    inputText + inputAudio + inputVideo;
  const totalOutput =
    Number(d.total_output_tokens ?? d.candidates_token_count ?? 0) ||
    outputText + outputAudio + outputVideo;
  const totalTokens =
    Number(d.total_tokens ?? d.total_token_count ?? 0) || totalInput + totalOutput;

  const costUsd = Number(d.cost_usd ?? d.estimated_cost_usd ?? 0) || 0;
  const costInr = Number(d.cost_inr ?? d.estimated_cost_inr ?? costUsd * 95) || 0;

  return {
    input_text_tokens: inputText,
    input_audio_tokens: inputAudio,
    input_video_tokens: inputVideo,
    cached_tokens: cachedTokens,
    tool_use_input_tokens: toolUseInputTokens,
    output_text_tokens: outputText,
    output_audio_tokens: outputAudio,
    output_video_tokens: outputVideo,
    thought_tokens: thoughtTokens,
    total_input_tokens: totalInput,
    total_output_tokens: totalOutput,
    total_tokens: totalTokens,
    cost_usd: costUsd,
    cost_inr: costInr,
  };
}

export function inferQuestionCategory(
  qNum: number,
  rawCategory?: unknown,
  questions?: QuestionMetadata[]
): QuestionCategory {
  if (typeof rawCategory === 'string' && rawCategory.trim().length > 0) {
    return rawCategory.trim();
  }
  const found = questions?.find((q) => q.number === qNum);
  if (found && found.category) {
    return found.category;
  }
  return 'General';
}

export function normalizeQaEntry(
  rawInput: Record<string, unknown>,
  fallbackIndex = 1,
  questions?: QuestionMetadata[]
): QaEntry {
  const raw =
    rawInput.qa && typeof rawInput.qa === 'object'
      ? (rawInput.qa as Record<string, unknown>)
      : rawInput;
  const explicitId = raw.question_id ?? raw.id;
  const idNumMatch = explicitId !== undefined ? String(explicitId).match(/\d+/) : null;
  const qNum =
    Number(raw.question_number ?? (idNumMatch ? parseInt(idNumMatch[0], 10) : fallbackIndex)) ||
    fallbackIndex;
  const normalizedId =
    explicitId !== undefined && String(explicitId).toUpperCase().startsWith('Q')
      ? String(explicitId).toUpperCase()
      : `Q${String(qNum).padStart(2, '0')}`;
  const meta = questions?.find((q) => q.number === qNum);

  return {
    question_id: normalizedId,
    question_number: qNum,
    category: inferQuestionCategory(qNum, raw.category, questions),
    question_text: String(
      raw.question_text ?? raw.question_label ?? raw.question ?? meta?.label ?? normalizedId
    ),
    answer_en: String(
      raw.answer_en ??
        raw.canonical_english_answer ??
        raw.canonical_answer ??
        raw.answer ??
        raw.value ??
        ''
    ),
    raw_answer: typeof raw.raw_answer === 'string' ? raw.raw_answer : undefined,
    verified: raw.verified !== undefined ? Boolean(raw.verified) : true,
    timestamp:
      typeof raw.timestamp === 'string'
        ? raw.timestamp
        : typeof raw.timestamp_iso === 'string'
        ? raw.timestamp_iso
        : undefined,
    offset_sec:
      typeof raw.offset_sec === 'number'
        ? raw.offset_sec
        : typeof raw.offset_seconds === 'number'
        ? raw.offset_seconds
        : undefined,
    revision_count:
      typeof raw.revision_count === 'number' ? raw.revision_count : undefined,
    is_revised:
      raw.is_revised !== undefined
        ? Boolean(raw.is_revised)
        : rawInput.was_revision !== undefined
        ? Boolean(rawInput.was_revision)
        : undefined,
    previous_answers: Array.isArray(raw.previous_answers)
      ? raw.previous_answers.map(String)
      : undefined,
  };
}

export function normalizeRiskFlag(rawInput: Record<string, unknown>): RiskFlag {
  const raw =
    rawInput.flag && typeof rawInput.flag === 'object'
      ? (rawInput.flag as Record<string, unknown>)
      : rawInput;
  const sevRaw = String(raw.severity ?? 'HIGH').toUpperCase();
  const severity: RiskFlag['severity'] =
    sevRaw === 'HIGH' || sevRaw === 'MEDIUM' || sevRaw === 'LOW' || sevRaw === 'INFO'
      ? sevRaw
      : 'HIGH';
  return {
    code: String(raw.code ?? raw.flag ?? raw.flag_code ?? 'RISK_ALERT'),
    severity,
    title: typeof raw.title === 'string' ? raw.title : undefined,
    description: String(
      raw.description ?? raw.note ?? raw.message ?? raw.reason ?? 'Risk anomaly detected'
    ),
    timestamp:
      typeof raw.timestamp === 'string'
        ? raw.timestamp
        : typeof raw.timestamp_iso === 'string'
        ? raw.timestamp_iso
        : undefined,
    offset_sec:
      typeof raw.offset_sec === 'number'
        ? raw.offset_sec
        : typeof raw.offset_seconds === 'number'
        ? raw.offset_seconds
        : undefined,
    details:
      raw.details && typeof raw.details === 'object'
        ? (raw.details as Record<string, unknown>)
        : raw.metadata && typeof raw.metadata === 'object'
        ? (raw.metadata as Record<string, unknown>)
        : undefined,
  };
}

export function normalizeFinancialValidation(
  rawInput: Record<string, unknown>
): FinancialValidationResult {
  const raw =
    rawInput.validation && typeof rawInput.validation === 'object'
      ? (rawInput.validation as Record<string, unknown>)
      : rawInput;
  const isConsistent = Boolean(
    raw.is_consistent ??
      raw.overall_consistent ??
      raw.consistent ??
      raw.passed ??
      raw.status === 'CONSISTENT'
  );
  return {
    is_consistent: isConsistent,
    status: typeof raw.status === 'string' ? raw.status : isConsistent ? 'CONSISTENT' : 'DISCREPANCY',
    stated_monthly_gross:
      raw.stated_monthly_gross !== undefined
        ? Number(raw.stated_monthly_gross)
        : raw.stated_gross_monthly_inr !== undefined
        ? Number(raw.stated_gross_monthly_inr)
        : raw.stated_gross_receipts !== undefined
        ? Number(raw.stated_gross_receipts)
        : undefined,
    computed_monthly_gross:
      raw.computed_monthly_gross !== undefined
        ? Number(raw.computed_monthly_gross)
        : raw.computed_gross_monthly_inr !== undefined
        ? Number(raw.computed_gross_monthly_inr)
        : raw.computed_gross_receipts !== undefined
        ? Number(raw.computed_gross_receipts)
        : undefined,
    stated_monthly_expenses:
      raw.stated_monthly_expenses !== undefined
        ? Number(raw.stated_monthly_expenses)
        : raw.total_calculated_overhead_inr !== undefined
        ? Number(raw.total_calculated_overhead_inr)
        : raw.monthly_expenses !== undefined
        ? Number(raw.monthly_expenses)
        : undefined,
    stated_monthly_net:
      raw.stated_monthly_net !== undefined
        ? Number(raw.stated_monthly_net)
        : raw.stated_net_monthly_inr !== undefined
        ? Number(raw.stated_net_monthly_inr)
        : raw.stated_net_profit !== undefined
        ? Number(raw.stated_net_profit)
        : undefined,
    computed_monthly_net:
      raw.computed_monthly_net !== undefined
        ? Number(raw.computed_monthly_net)
        : raw.derived_net_monthly_inr !== undefined
        ? Number(raw.derived_net_monthly_inr)
        : raw.computed_net_profit !== undefined
        ? Number(raw.computed_net_profit)
        : undefined,
    variance_pct:
      raw.variance_pct !== undefined
        ? Number(raw.variance_pct)
        : raw.gross_variance_pct !== undefined
        ? Number(raw.gross_variance_pct)
        : raw.discrepancy_pct !== undefined
        ? Number(raw.discrepancy_pct)
        : undefined,
    summary: String(
      raw.summary ??
        raw.message ??
        (isConsistent
          ? 'Financial figures are mathematically consistent.'
          : 'Financial discrepancy detected between stated and computed figures.')
    ),
    notes: Array.isArray(raw.notes) ? raw.notes.map(String) : undefined,
    raw,
  };
}

export function normalizeTranscriptLine(
  rawInput: Record<string, unknown>,
  idx: number
): TranscriptLine {
  const raw =
    rawInput.entry && typeof rawInput.entry === 'object'
      ? (rawInput.entry as Record<string, unknown>)
      : rawInput;
  const speakerRaw = String(raw.speaker ?? raw.role ?? 'agent').toLowerCase();
  const speaker: TranscriptLine['speaker'] =
    speakerRaw === 'applicant' || speakerRaw === 'user' || speakerRaw === 'borrower'
      ? 'applicant'
      : speakerRaw === 'system'
      ? 'system'
      : 'agent';
  return {
    id: String(raw.id ?? `line-${idx}-${Date.now()}`),
    speaker,
    text: String(raw.text ?? raw.content ?? ''),
    timestamp:
      typeof raw.timestamp === 'string'
        ? raw.timestamp
        : typeof raw.timestamp_iso === 'string'
        ? raw.timestamp_iso
        : undefined,
    offset_sec:
      Number(raw.offset_sec ?? raw.offset_seconds ?? raw.seconds ?? raw.video_offset_sec ?? 0) ||
      0,
    is_final: raw.is_final !== undefined ? Boolean(raw.is_final) : true,
  };
}

export async function fetchSessions(): Promise<SessionSummaryItem[]> {
  const res = await fetch(`${API_BASE}/sessions`);
  if (!res.ok) {
    throw new Error(`Failed to fetch sessions (${res.status})`);
  }
  const body = (await res.json()) as unknown;
  const list = Array.isArray(body)
    ? body
    : Array.isArray((body as Record<string, unknown>)?.sessions)
    ? ((body as Record<string, unknown>).sessions as unknown[])
    : [];

  return list.map((item) => {
    const d = (item ?? {}) as Record<string, unknown>;
    const recStatus = String(d.recording_status ?? 'disabled') as RecordingState;
    return {
      session_id: String(d.session_id ?? d.id ?? ''),
      applicant_name:
        typeof d.applicant_name === 'string' && d.applicant_name.trim()
          ? d.applicant_name
          : 'Applicant',
      created_at: String(d.created_at ?? new Date().toISOString()),
      ended_at: typeof d.ended_at === 'string' ? d.ended_at : undefined,
      duration_sec:
        typeof d.duration_sec === 'number'
          ? d.duration_sec
          : typeof d.duration_seconds === 'number'
          ? d.duration_seconds
          : undefined,
      language: ((d.language ?? d.current_language ?? d.initial_language ?? 'en-in') as InterviewLanguage),
      status: String(d.status ?? 'completed'),
      completed_questions:
        Number(d.completed_questions ?? d.questions_answered ?? d.qa_count ?? 0) || 0,
      total_questions: Number(d.total_questions ?? 18) || 18,
      recording_enabled: Boolean(d.recording_enabled ?? false),
      recording_status: recStatus,
      video_available: Boolean(
        d.video_available ??
          d.has_video ??
          (recStatus === 'ready' || recStatus === 'completed')
      ),
      risk_flags_count: Number(d.risk_flags_count ?? d.risk_flag_count ?? 0) || 0,
      token_usage: d.token_usage ? normalizeTokenUsage(d.token_usage) : undefined,
    };
  });
}

export async function fetchSessionDetail(sessionId: string): Promise<SessionDetailPackage> {
  const res = await fetch(`${API_BASE}/sessions/${encodeURIComponent(sessionId)}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch session ${sessionId} (${res.status})`);
  }
  const d = (await res.json()) as Record<string, unknown>;
  const metadata = (d.metadata as Record<string, unknown>) ?? d;
  const creditFacts = (d.credit_facts as Record<string, unknown>) ?? {};

  // Normalize qa_answers (array or keyed object)
  let qaList: QaEntry[] = [];
  const rawQa = d.qa_answers ?? d.answers ?? [];
  if (Array.isArray(rawQa)) {
    qaList = rawQa.map((item, idx) =>
      normalizeQaEntry((item ?? {}) as Record<string, unknown>, idx + 1)
    );
  } else if (rawQa && typeof rawQa === 'object') {
    qaList = Object.entries(rawQa as Record<string, unknown>).map(([key, val], idx) => {
      if (val && typeof val === 'object') {
        return normalizeQaEntry({ question_id: key, ...(val as Record<string, unknown>) }, idx + 1);
      }
      return normalizeQaEntry({ question_id: key, answer_en: String(val ?? '') }, idx + 1);
    });
  }
  qaList.sort((a, b) => a.question_number - b.question_number);

  // Normalize risk_flags
  const rawFlags = (d.risk_flags ?? creditFacts.risk_flags ?? []) as unknown[];
  const riskFlags = Array.isArray(rawFlags)
    ? rawFlags.map((f) => normalizeRiskFlag((f ?? {}) as Record<string, unknown>))
    : [];

  // Normalize transcript
  const rawTranscript = (d.transcript ?? []) as unknown[];
  const transcript = Array.isArray(rawTranscript)
    ? rawTranscript.map((line, idx) =>
        normalizeTranscriptLine((line ?? {}) as Record<string, unknown>, idx)
      )
    : [];

  const recStatus = String(
    d.recording_status ?? metadata.recording_status ?? 'disabled'
  ) as RecordingState;

  const rawFinVal = d.financial_validation ?? creditFacts.financial_validation;
  const financialValidation =
    rawFinVal && typeof rawFinVal === 'object'
      ? normalizeFinancialValidation(rawFinVal as Record<string, unknown>)
      : null;

  return {
    session_id: String(d.session_id ?? metadata.session_id ?? sessionId),
    metadata,
    applicant_name: String(
      d.applicant_name ?? metadata.applicant_name ?? creditFacts.applicant_name ?? 'Applicant'
    ),
    created_at:
      typeof metadata.created_at === 'string'
        ? metadata.created_at
        : typeof d.created_at === 'string'
        ? d.created_at
        : undefined,
    ended_at:
      typeof metadata.ended_at === 'string'
        ? metadata.ended_at
        : typeof d.ended_at === 'string'
        ? d.ended_at
        : undefined,
    duration_sec:
      typeof metadata.duration_sec === 'number'
        ? metadata.duration_sec
        : typeof metadata.duration_seconds === 'number'
        ? metadata.duration_seconds
        : typeof d.duration_sec === 'number'
        ? d.duration_sec
        : undefined,
    language: ((metadata.current_language ??
      metadata.initial_language ??
      metadata.language ??
      d.language ??
      'en-in') as InterviewLanguage),
    status: String(metadata.status ?? d.status ?? 'completed'),
    recording_status: recStatus,
    recording_skip_reason:
      typeof metadata.recording_skip_reason === 'string'
        ? metadata.recording_skip_reason
        : typeof d.recording_skip_reason === 'string'
        ? d.recording_skip_reason
        : undefined,
    video_available: Boolean(
      d.video_available ??
        metadata.video_available ??
        metadata.has_video ??
        (recStatus === 'ready' || recStatus === 'completed')
    ),
    qa_answers: qaList,
    credit_facts: creditFacts,
    risk_flags: riskFlags,
    financial_validation: financialValidation,
    token_usage: d.token_usage
      ? normalizeTokenUsage(d.token_usage)
      : metadata.token_usage
      ? normalizeTokenUsage(metadata.token_usage)
      : undefined,
    transcript,
  };
}
