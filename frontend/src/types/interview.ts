export type InterviewLanguage = 'en-in' | 'hi-in';

export type AgentConnectionState =
  | 'idle'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'disconnected'
  | 'error';

export type RecordingState =
  | 'disabled'
  | 'waiting'
  | 'waiting_for_streams'
  | 'recording'
  | 'compositing'
  | 'processing'
  | 'completed'
  | 'ready'
  | 'skipped'
  | 'failed'
  | 'error';

export type QuestionCategory = string;

export interface QuestionMetadata {
  id: string;
  number: number;
  key?: string;
  category: QuestionCategory;
  category_full?: string;
  label: string;
}

export interface CategoryMetadata {
  key: string;
  label: string;
  full_label?: string;
  count: number;
}

export interface ApplicantDefaults {
  applicant_name: string;
  application_id: string;
}

export interface AppConfig {
  brand_name?: string;
  loan_product_title?: string;
  context_profile?: string;
  model?: string;
  location?: string;
  usd_to_inr?: number;
  usd_to_inr_rate?: number;
  default_language?: InterviewLanguage;
  total_questions?: number;
  questions?: QuestionMetadata[];
  categories?: CategoryMetadata[];
  recording_default?: boolean;
  applicant_defaults?: ApplicantDefaults;
}

export interface CreateSessionRequest {
  language: InterviewLanguage;
  recording_enabled: boolean;
  recording_consent: boolean;
}

export interface CreateSessionResponse {
  session_id: string;
  language: InterviewLanguage;
  recording_enabled: boolean;
  recording_consent: boolean;
  created_at?: string;
  status?: string;
}

export interface TokenUsageSnapshot {
  input_text_tokens: number;
  input_audio_tokens: number;
  input_video_tokens: number;
  cached_tokens: number;
  tool_use_input_tokens: number;
  output_text_tokens: number;
  output_audio_tokens: number;
  output_video_tokens: number;
  thought_tokens: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_inr: number;
}

export const EMPTY_TOKEN_USAGE: TokenUsageSnapshot = {
  input_text_tokens: 0,
  input_audio_tokens: 0,
  input_video_tokens: 0,
  cached_tokens: 0,
  tool_use_input_tokens: 0,
  output_text_tokens: 0,
  output_audio_tokens: 0,
  output_video_tokens: 0,
  thought_tokens: 0,
  total_input_tokens: 0,
  total_output_tokens: 0,
  total_tokens: 0,
  cost_usd: 0,
  cost_inr: 0,
};

export interface QaEntry {
  question_id: string;
  question_number: number;
  category: QuestionCategory;
  question_text?: string;
  answer_en: string;
  raw_answer?: string;
  verified?: boolean;
  timestamp?: string;
  offset_sec?: number;
  revision_count?: number;
  is_revised?: boolean;
  previous_answers?: string[];
}

export interface RiskFlag {
  code: string;
  severity: 'HIGH' | 'MEDIUM' | 'LOW' | 'INFO';
  title?: string;
  description: string;
  timestamp?: string;
  offset_sec?: number;
  details?: Record<string, unknown>;
}

export interface FinancialValidationResult {
  is_consistent: boolean;
  status?: string;
  stated_monthly_gross?: number;
  computed_monthly_gross?: number;
  stated_monthly_expenses?: number;
  stated_monthly_net?: number;
  computed_monthly_net?: number;
  variance_pct?: number;
  summary: string;
  notes?: string[];
  raw?: Record<string, unknown>;
}

export interface TranscriptLine {
  id: string;
  speaker: 'agent' | 'applicant' | 'system';
  text: string;
  timestamp?: string;
  offset_sec: number;
  is_final?: boolean;
}

export interface SessionCompletePayload {
  session_id?: string;
  summary?: string;
  completed_questions?: number;
  total_questions?: number;
  recording_status?: RecordingState;
  risk_flags_count?: number;
  recommendation?: string;
}

export interface SessionSummaryItem {
  session_id: string;
  applicant_name?: string;
  created_at: string;
  ended_at?: string;
  duration_sec?: number;
  language: InterviewLanguage;
  status: string;
  completed_questions: number;
  total_questions: number;
  recording_enabled: boolean;
  recording_status: RecordingState;
  video_available: boolean;
  risk_flags_count: number;
  token_usage?: TokenUsageSnapshot;
}

export interface SessionDetailPackage {
  session_id: string;
  metadata: Record<string, unknown>;
  applicant_name?: string;
  created_at?: string;
  ended_at?: string;
  duration_sec?: number;
  language: InterviewLanguage;
  status: string;
  recording_status: RecordingState;
  recording_skip_reason?: string;
  video_available: boolean;
  qa_answers: QaEntry[];
  credit_facts: Record<string, unknown>;
  risk_flags: RiskFlag[];
  financial_validation?: FinancialValidationResult | null;
  token_usage?: TokenUsageSnapshot;
  transcript: TranscriptLine[];
}

export interface PreCallSetupResult {
  language: InterviewLanguage;
  recordingEnabled: boolean;
  recordingConsent: boolean;
  selectedVideoDeviceId: string;
  selectedAudioInputDeviceId: string;
  selectedAudioOutputDeviceId: string;
}
