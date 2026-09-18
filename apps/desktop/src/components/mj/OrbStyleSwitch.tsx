import React from "react";
import { useDashboardOrbStore, type DashboardOrbStyle } from "../../state/dashboardOrbStore";
import "./mj-orb.css";

const OPTIONS: { style: DashboardOrbStyle; label: string }[] = [
  { style: "classic", label: "CLASSIC" },
  { style: "voice-core", label: "VOICE CORE" },
];

/** Picks which orb the dashboard shows. The choice is remembered across restarts. */
export const OrbStyleSwitch: React.FC = () => {
  const style = useDashboardOrbStore((s) => s.style);
  const setStyle = useDashboardOrbStore((s) => s.setStyle);

  return (
    <div className="orb-style-switch" role="group" aria-label="Orb style" data-testid="orb-style-switch">
      <span className="orb-style-label" aria-hidden="true">
        ORB
      </span>
      {OPTIONS.map((option) => (
        <button
          key={option.style}
          type="button"
          className={`orb-style-btn${style === option.style ? " is-active" : ""}`}
          aria-pressed={style === option.style}
          data-testid={`orb-style-${option.style}`}
          onClick={() => setStyle(option.style)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
};
