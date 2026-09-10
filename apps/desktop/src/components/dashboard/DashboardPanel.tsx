import React, { Suspense, lazy, useEffect, useRef, useState } from "react";
import { ACTIVITY_PROFILES } from "../sphere/activityProfiles";
import { useMJActivity } from "../../hooks/useMJActivity";
import { useChatStore } from "../../state/chatStore";
import { PanelErrorBoundary } from "../common/PanelErrorBoundary";
import "./dashboard.css";

interface DashboardPanelProps {
  open: boolean;
  onClose: () => void;
}

/**
 * Loaded on demand, because three.js is ~520KB of the bundle and most sessions never
 * open this panel. Importing it eagerly pushed the startup bundle from 75KB gzipped to
 * 207KB, which is a cost paid by every launch for a screen that is opened occasionally.
 */
const ParticleSphere = lazy(() =>
  import("../sphere/ParticleSphere").then((module) => ({ default: module.ParticleSphere })),
);

/** Rolling window of recent states, so the strip shows a history rather than one value. */
const HISTORY_LENGTH = 40;

function formatUptime(startedAt: number): string {
  const seconds = Math.floor((Date.now() - startedAt) / 1000);
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return [h, m, s].map((part) => String(part).padStart(2, "0")).join(":");
}

/**
 * Live status dashboard, built around the particle sphere.
 *
 * The sphere carries the state at a glance; everything around it says where that state
 * came from. That pairing is deliberate - a glowing orb on its own is decoration, and the
 * point of this screen is that you can trust what it is telling you about the engine.
 */
export const DashboardPanel: React.FC<DashboardPanelProps> = ({ open, onClose }) => {
  const { activity, reason, taskLabel, taskProgress, pendingConfirmations, messageCount } = useMJActivity();
  const backendInfo = useChatStore((s) => s.backendInfo);
  const lastError = useChatStore((s) => s.lastError);

  const [history, setHistory] = useState<string[]>([]);
  const [uptime, setUptime] = useState("00:00:00");
  const openedAtRef = useRef<number>(Date.now());

  useEffect(() => {
    if (open) openedAtRef.current = Date.now();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    setHistory((prev) => [...prev, activity].slice(-HISTORY_LENGTH));
  }, [activity, open]);

  useEffect(() => {
    if (!open) return;
    const tick = () => setUptime(formatUptime(openedAtRef.current));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [open]);

  if (!open) return null;

  const profile = ACTIVITY_PROFILES[activity];

  return (
    <div className="dashboard-overlay" role="dialog" aria-modal="true" aria-label="MJ activity dashboard">
      <div className="dashboard-shell">
        <div className="dashboard-grid-bg" aria-hidden="true" />
        <div className="dashboard-scanline" aria-hidden="true" />

        <header className="dashboard-header">
          <div className="dashboard-title-group">
            <span className="dashboard-corner" aria-hidden="true" />
            <h2 className="dashboard-title">MJ // ACTIVITY</h2>
            <span className="dashboard-uptime">SESSION {uptime}</span>
          </div>
          <button type="button" className="dashboard-close-btn" onClick={onClose} aria-label="Close dashboard">
            ×
          </button>
        </header>

        <div className="dashboard-body">
          <div className="dashboard-stage">
            {/* The sphere is the decorative half of this screen; the readouts carry the
                same state. If it cannot load - the chunk fails, or the machine has no
                WebGL - say so in its place and keep the panel usable, rather than letting
                it take the dashboard down. */}
            <PanelErrorBoundary
              label="The activity sphere could not start"
              fallback={(message) => (
                <div className="sphere-container sphere-unavailable">
                  <p className="sphere-unavailable-title">Activity sphere unavailable</p>
                  <p className="sphere-unavailable-detail">{message}</p>
                  <p className="sphere-unavailable-note">
                    The readouts on the right are still live.
                  </p>
                </div>
              )}
            >
              <Suspense fallback={<div className="sphere-container" aria-hidden="true" />}>
                <ParticleSphere activity={activity} active={open} />
              </Suspense>
            </PanelErrorBoundary>

            <div className="dashboard-ring" aria-hidden="true">
              <span className="dashboard-ring-arc dashboard-ring-arc-outer" />
              <span className="dashboard-ring-arc dashboard-ring-arc-inner" />
            </div>

            <div className={`dashboard-state dashboard-state-${activity}`} role="status" aria-live="polite">
              <span className="dashboard-state-dot" />
              <span className="dashboard-state-label">{profile.label}</span>
            </div>
            <p className="dashboard-state-caption">{reason}</p>
          </div>

          <aside className="dashboard-readouts">
            <section className="dashboard-card">
              <h3 className="dashboard-card-title">STATE</h3>
              <dl className="dashboard-metrics">
                <div className="dashboard-metric">
                  <dt>Status</dt>
                  <dd className={`dashboard-value dashboard-value-${activity}`}>{profile.label}</dd>
                </div>
                <div className="dashboard-metric">
                  <dt>Detail</dt>
                  <dd className="dashboard-value">{reason}</dd>
                </div>
                <div className="dashboard-metric">
                  <dt>Engine</dt>
                  <dd className="dashboard-value">
                    {backendInfo?.status ?? (activity === "offline" ? "unreachable" : "—")}
                  </dd>
                </div>
              </dl>
            </section>

            <section className="dashboard-card">
              <h3 className="dashboard-card-title">WORK</h3>
              <dl className="dashboard-metrics">
                <div className="dashboard-metric">
                  <dt>Active task</dt>
                  <dd className="dashboard-value">{taskLabel ?? "none"}</dd>
                </div>
                <div className="dashboard-metric">
                  <dt>Steps</dt>
                  <dd className="dashboard-value">
                    {taskProgress ? `${taskProgress.completed}/${taskProgress.total}` : "—"}
                  </dd>
                </div>
                <div className="dashboard-metric">
                  <dt>Awaiting approval</dt>
                  <dd className={pendingConfirmations > 0 ? "dashboard-value dashboard-value-alert" : "dashboard-value"}>
                    {pendingConfirmations}
                  </dd>
                </div>
                <div className="dashboard-metric">
                  <dt>Messages</dt>
                  <dd className="dashboard-value">{messageCount}</dd>
                </div>
              </dl>
              {taskProgress && (
                <div className="dashboard-progress" aria-hidden="true">
                  <span
                    className="dashboard-progress-fill"
                    style={{ width: `${Math.round((taskProgress.completed / taskProgress.total) * 100)}%` }}
                  />
                </div>
              )}
            </section>

            <section className="dashboard-card">
              <h3 className="dashboard-card-title">TIMELINE</h3>
              <div className="dashboard-history" aria-hidden="true">
                {history.map((state, index) => (
                  <span key={`${state}-${index}`} className={`dashboard-history-bar dashboard-history-${state}`} />
                ))}
                {history.length === 0 && <span className="dashboard-history-empty">collecting…</span>}
              </div>
              <p className="dashboard-history-legend">
                <span className="dashboard-legend-item dashboard-history-idle" /> idle
                <span className="dashboard-legend-item dashboard-history-thinking" /> thinking
                <span className="dashboard-legend-item dashboard-history-speaking" /> speaking
                <span className="dashboard-legend-item dashboard-history-offline" /> offline
              </p>
            </section>

            {lastError && (
              <section className="dashboard-card dashboard-card-error">
                <h3 className="dashboard-card-title">LAST ERROR</h3>
                <p className="dashboard-error-text">{lastError}</p>
              </section>
            )}
          </aside>
        </div>
      </div>
    </div>
  );
};
