/**
 * MJ API Contracts
 * Specifications for communication between Desktop UI and MJ Engine.
 */

import type { HealthResponse } from "@mj/shared-types";

export const API_ENDPOINTS = {
  HEALTH: "/health",
} as const;

export interface EngineApiRoutes {
  getHealth: () => Promise<HealthResponse>;
}
