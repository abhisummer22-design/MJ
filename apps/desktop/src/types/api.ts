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
  | WSErrorMessage;
