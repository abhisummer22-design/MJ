import React from "react";
import { useChatStore } from "../../state/chatStore";

const PHASE_LABELS: Record<string, string> = {
  AGENT_STARTED: "Working on it",
  AGENT_STEP_STARTED: "Running",
  TOOL_STARTED: "Running",
  VERIFYING: "Checking the result",
  AGENT_STEP_COMPLETED: "Step done",
};

const TERMINAL_STATUSES = new Set([
  "AGENT_COMPLETED",
  "AGENT_ABORTED",
  "AGENT_FAILED",
  "AGENT_CANCELLED",
  "COMPLETED",
]);

/**
 * Shows what MJ is doing right now, step by step.
 *
 * The engine has been emitting these events all along and the store has been keeping
 * them - nothing rendered them, so a multi-step task looked identical to a hung one.
 *
 * A run that has ended renders nothing here. The card is only cleared when a terminal event arrives,
 * and some paths - a turn stopped for confirmation, for instance - never send one, so the card can
 * outlive the work. It used to render those as "Working on it", which contradicted the state panel
 * beside it saying there was no active task. There is no progress to report about a finished run, and
 * the outcome is already in the transcript.
 */
export const TaskProgress: React.FC = () => {
  const task = useChatStore((s) => s.activeAgentTask);
  if (!task) return null;
  if (TERMINAL_STATUSES.has(String(task.status))) return null;

  const total = task.totalSteps ?? 0;
  // completedSteps counts finished steps, so the one running is the next one along.
  const current = Math.min((task.completedSteps ?? 0) + 1, total || (task.completedSteps ?? 0) + 1);
  const phase = PHASE_LABELS[task.status || ""] || "Working on it";
  const percent = total > 0 ? Math.round(((task.completedSteps ?? 0) / total) * 100) : 0;

  return (
    <div className="task-progress" role="status" aria-label="Task progress">
      <div className="task-progress-head">
        <span className="task-progress-phase">{phase}</span>
        {total > 0 && (
          <span className="task-progress-count">
            step {current} of {total}
          </span>
        )}
      </div>

      <div className="task-progress-detail">
        {task.description || task.toolName || task.summary || "Preparing..."}
        {task.toolName && task.description && <span className="task-progress-tool"> · {task.toolName}</span>}
      </div>

      {total > 0 && (
        <div className="task-progress-bar" aria-hidden="true">
          <div className="task-progress-fill" style={{ width: `${percent}%` }} />
        </div>
      )}
    </div>
  );
};
