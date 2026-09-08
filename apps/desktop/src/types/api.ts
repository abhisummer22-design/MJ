/**
 * MJ Desktop Client Types
 */

export type ConnectionStatus = "CONNECTING" | "CONNECTED" | "DISCONNECTED" | "ERROR";

export type MessageRole = "user" | "assistant" | "system";

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  createdAt: string;
  isStreaming?: boolean;
  /** Set when the provider stopped generating at the token budget, so the text ends mid-answer. */
  truncated?: boolean;
}

export interface BackendHealthResponse {
  status: string;
  service: string;
}

export interface BackendStatusResponse {
  service: string;
  environment: string;
  status: string;
  ai_configured: boolean;
  ai_reachable?: boolean;
}

export interface ChatRequestPayload {
  session_id: string;
  input_type: string;
  text: string;
}

export interface ChatResponsePayload {
  message: {
    role: string;
    content: string;
  };
  model: string;
  finish_reason?: string | null;
  truncated?: boolean;
}

export interface MessageHistoryItem {
  id: string;
  role: string;
  content: string;
  created_at: string;
}

export interface SessionHistoryResponse {
  session_id: string;
  conversation_id: string | null;
  messages: MessageHistoryItem[];
}

export interface ProviderKeyInfo {
  configured: boolean;
  key_preview: string | null;
  base_url: string;
  model: string;
}

export interface AIKeysStatusResponse {
  primary: ProviderKeyInfo;
  groq: ProviderKeyInfo;
  gemini: ProviderKeyInfo;
}

export interface UpdateAIKeysPayload {
  primary_api_key?: string;
  groq_api_key?: string;
  gemini_api_key?: string;
}

/** Whether the Google OAuth client credentials are stored. Never carries raw values. */
export interface GmailCredentialsStatus {
  configured: boolean;
  client_id_preview: string | null;
  client_secret_configured: boolean;
}

export interface UpdateGmailCredentialsPayload {
  client_id?: string;
  client_secret?: string;
}

/**
 * Two separate things have to be true before Gmail works: credentials exist
 * (`configured`) and an account has authorized MJ (`connected`). The UI distinguishes
 * them because the fix for each is different.
 */
export interface GmailConnectionStatus {
  configured: boolean;
  connected: boolean;
  account_email: string | null;
  scopes: string[];
  connected_at: string | null;
}

export interface GmailConnectResponse {
  status: GmailConnectionStatus;
  error: string | null;
}

export interface GmailDisconnectResponse {
  disconnected: boolean;
  status: GmailConnectionStatus;
}

export interface UserPreferences {
  reply_language: string;
  reply_style: string;
  voice_name: string;
  memory_capture_enabled: boolean;
  proactive_enabled: boolean;
  wake_word_enabled: boolean;
  wake_word: string;
}

export interface Suggestion {
  id: string;
  kind: string;
  title: string;
  detail: string;
  severity: "info" | "warning";
  action: "none" | "resume_task" | "review_confirmations";
  action_target: string | null;
}

export interface SuggestionsResponse {
  enabled: boolean;
  suggestions: Suggestion[];
}

export interface PreferencesResponse {
  preferences: UserPreferences;
  options: Record<string, string[]>;
}

export type UpdatePreferencesPayload = Partial<UserPreferences>;

export interface MemoryItem {
  memory_id: string;
  category: string;
  content: string;
  importance: number;
  source: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface MemoryListResponse {
  memories: MemoryItem[];
  total: number;
}

export interface SessionLogResponse {
  path: string;
  exists: boolean;
  lines: string[];
  returned: number;
  filtered: boolean;
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id?: string;
}

export interface ApiErrorResponse {
  error: ApiErrorDetail;
}

// ==========================================
// WebSocket Streaming Protocol Types
// ==========================================

export type WSClientMessageType = "USER_INPUT" | "INTERRUPT";
export type WSServerMessageType = "RESPONSE_START" | "TEXT_DELTA" | "RESPONSE_COMPLETE" | "ERROR";

export interface WSUserInputMessage {
  type: "USER_INPUT";
  request_id: string;
  session_id: string;
  input_type: string;
  text: string;
}

export interface WSInterruptMessage {
  type: "INTERRUPT";
  request_id: string;
}

export interface WSResponseStartMessage {
  type: "RESPONSE_START";
  request_id: string;
}

export interface WSTextDeltaMessage {
  type: "TEXT_DELTA";
  request_id: string;
  content: string;
}

export interface WSResponseCompleteMessage {
  type: "RESPONSE_COMPLETE";
  request_id: string;
  truncated?: boolean;
}

export interface ConfirmationItem {
  confirmation_id: string;
  task_id?: string | null;
  step_id?: string | null;
  tool_name: string;
  risk_level: string;
  title: string;
  description: string;
  target: string;
  arguments_summary?: Record<string, any>;
  status: string;
  created_at: string;
  expires_at?: string | null;
}

export interface WSConfirmationRequestedMessage {
  type: "CONFIRMATION_REQUESTED" | "CONFIRMATION_REQUIRED";
  confirmation_id: string;
  task_id?: string | null;
  step_id?: string | null;
  tool_name: string;
  risk_level: string;
  title?: string;
  description?: string;
  target?: string;
  reason?: string;
  arguments_summary?: Record<string, any>;
  status?: string;
  created_at?: string;
}

export interface WSConfirmationResolvedMessage {
  type: "CONFIRMATION_RESOLVED";
  confirmation_id: string;
  status: string;
  resolved_by?: string | null;
}

export interface WSAgentEventMessage {
  type:
    | "AGENT_STARTED"
    | "INTENT_DETECTED"
    | "TOOL_STARTED"
    | "TOOL_RESULT"
    | "TOOL_FAILED"
    | "VERIFYING"
    | "AGENT_STEP_STARTED"
    | "AGENT_STEP_COMPLETED"
    | "AGENT_COMPLETED"
    | "AGENT_ABORTED"
    | "AGENT_FAILED"
    | "AGENT_CANCELLED"
    | "AGENT_RESUMED"
    | "AGENT_WAITING_CONFIRMATION";
  agent_run_id?: string;
  task_id?: string;
  step_id?: string;
  tool_name?: string;
  summary?: string;
  reason?: string;
  description?: string;
  completed_steps?: number;
  total_steps?: number;
  [key: string]: any;
}

export interface WSErrorMessage {
  type: "ERROR";
  request_id: string;
  error: {
    code: string;
    message: string;
  };
}

export type WSServerMessage =
  | WSResponseStartMessage
  | WSTextDeltaMessage
  | WSResponseCompleteMessage
  | WSConfirmationRequestedMessage
  | WSConfirmationResolvedMessage
  | WSAgentEventMessage
  | WSErrorMessage;
