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

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id?: string;
}

export interface ApiErrorResponse {
  error: ApiErrorDetail;
}
