/**
 * MJ Shared Types
 * Baseline data contracts and interfaces shared across desktop and engine clients.
 */

export type ServiceStatus = "ok" | "degraded" | "error";

export interface HealthResponse {
  status: ServiceStatus;
  service: string;
  version?: string;
}

export interface EngineConfig {
  aiBaseUrl?: string;
  aiModel?: string;
  aiTimeout?: number;
  aiMaxRetries?: number;
}
