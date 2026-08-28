import React from "react";

interface LoadingStateProps {
  label?: string;
}

export const LoadingState: React.FC<LoadingStateProps> = ({ label = "MJ is thinking..." }) => {
  return (
    <div className="loading-container" role="status" aria-live="polite">
      <div className="loading-dots">
        <span className="dot dot-1" />
        <span className="dot dot-2" />
        <span className="dot dot-3" />
      </div>
      <span className="loading-label">{label}</span>
    </div>
  );
};
