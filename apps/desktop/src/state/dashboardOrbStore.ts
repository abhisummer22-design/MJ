import { create } from "zustand";

/**
 * Which orb the dashboard's centre stage shows.
 *
 * Kept apart from `orbitalStore` on purpose: that one holds the classic sphere's look (edited in
 * Orbital Studio). Choosing a different orb here never touches it, so switching back finds the
 * classic settings exactly as they were left.
 */
export const ORB_STYLE_STORAGE_KEY = "mj_dashboard_orb_v1";

export type DashboardOrbStyle = "classic" | "voice-core";

/** Classic stays the default, so nothing about the dashboard changes until someone switches. */
export const DEFAULT_ORB_STYLE: DashboardOrbStyle = "classic";

function isOrbStyle(value: unknown): value is DashboardOrbStyle {
  return value === "classic" || value === "voice-core";
}

export function loadSavedOrbStyle(): DashboardOrbStyle {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      const saved = window.localStorage.getItem(ORB_STYLE_STORAGE_KEY);
      if (isOrbStyle(saved)) return saved;
    }
  } catch (err) {
    console.warn("Failed to load dashboard orb style from localStorage:", err);
  }
  return DEFAULT_ORB_STYLE;
}

function persistOrbStyle(style: DashboardOrbStyle): void {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      window.localStorage.setItem(ORB_STYLE_STORAGE_KEY, style);
    }
  } catch (err) {
    console.warn("Failed to persist dashboard orb style to localStorage:", err);
  }
}

interface DashboardOrbState {
  style: DashboardOrbStyle;
  setStyle: (style: DashboardOrbStyle) => void;
}

export const useDashboardOrbStore = create<DashboardOrbState>((set) => ({
  style: loadSavedOrbStyle(),
  // The switch still works when storage is unavailable; it just will not survive a restart.
  setStyle: (style) => {
    persistOrbStyle(style);
    set({ style });
  },
}));
