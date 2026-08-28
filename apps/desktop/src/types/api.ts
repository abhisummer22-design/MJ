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
}

export interface ApiErrorDetail {
  code: string;
  message: string;
  request_id?: string;
}

export interface ApiErrorResponse {
  error: ApiErrorDetail;
}
