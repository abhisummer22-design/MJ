import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../services/api";
import { usePolling } from "../../hooks/usePolling";
import { useChatStore } from "../../state/chatStore";
import type { Suggestion } from "../../types/api";
import { getErrorMessage } from "../../utils/errors";

const REFRESH_INTERVAL_MS = 60000;

/**
 * Shows what MJ noticed. Nothing here acts on its own - the only side effect is the
 * user pressing Resume, which calls the same permission-checked endpoint any other
 * resume would.
 */
export const SuggestionsStrip: React.FC = () => {
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});

  const taskRefreshTrigger = useChatStore((s) => s.taskRefreshTrigger);

  const refresh = useCallback(async () => {
    try {
      const res = await api.getSuggestions();
      const fresh = res.enabled ? res.suggestions : [];
      setSuggestions(fresh);
      setDismissed((prev) => {
        if (prev.size === 0) return prev;
        const freshIds = new Set(fresh.map((s) => s.id));
        const next = new Set<string>();
        for (const id of prev) {
          if (freshIds.has(id)) {
            next.add(id);
          }
        }
        return next;
      });
    } catch {
      // A suggestion strip that cannot load is not worth interrupting the user about.
      setSuggestions([]);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh, taskRefreshTrigger]);

  useEffect(() => {
    const handleRefreshEvent = () => {
      refresh();
    };
    window.addEventListener("mj:refresh-tasks", handleRefreshEvent);
    return () => {
      window.removeEventListener("mj:refresh-tasks", handleRefreshEvent);
    };
  }, [refresh]);

  usePolling(refresh, REFRESH_INTERVAL_MS);

  const handleResume = async (suggestion: Suggestion) => {
    if (!suggestion.action_target) return;
    try {
      setBusyId(`${suggestion.id}:resume`);
      setErrors((prev) => {
        const next = { ...prev };
        delete next[suggestion.id];
        return next;
      });
      await api.resumeTask(suggestion.action_target);
      setDismissed((prev) => new Set(prev).add(suggestion.id));
      refresh();
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [suggestion.id]: getErrorMessage(err, "Could not resume this task."),
      }));
    } finally {
      setBusyId(null);
    }
  };

  const handleRetry = async (suggestion: Suggestion) => {
    if (!suggestion.action_target) return;
    try {
      setBusyId(`${suggestion.id}:retry`);
      setErrors((prev) => {
        const next = { ...prev };
        delete next[suggestion.id];
        return next;
      });
      await api.retryTask(suggestion.action_target);
      setDismissed((prev) => new Set(prev).add(suggestion.id));
      refresh();
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [suggestion.id]: getErrorMessage(err, "Could not retry this task."),
      }));
    } finally {
      setBusyId(null);
    }
  };

  const handleCancel = async (suggestion: Suggestion) => {
    if (!suggestion.action_target) return;
    try {
      setBusyId(`${suggestion.id}:cancel`);
      setErrors((prev) => {
        const next = { ...prev };
        delete next[suggestion.id];
        return next;
      });
      await api.cancelTask(suggestion.action_target);
      setDismissed((prev) => new Set(prev).add(suggestion.id));
      refresh();
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [suggestion.id]: getErrorMessage(err, "Could not cancel this task."),
      }));
    } finally {
      setBusyId(null);
    }
  };

  const handleDismiss = async (suggestion: Suggestion) => {
    setDismissed((prev) => new Set(prev).add(suggestion.id));
    if (suggestion.action_target) {
      try {
        setBusyId(`${suggestion.id}:dismiss`);
        setErrors((prev) => {
          const next = { ...prev };
          delete next[suggestion.id];
          return next;
        });
        await api.dismissTask(suggestion.action_target);
        refresh();
      } catch (err) {
        setDismissed((prev) => {
          const next = new Set(prev);
          next.delete(suggestion.id);
          return next;
        });
        setErrors((prev) => ({
          ...prev,
          [suggestion.id]: getErrorMessage(err, "Could not dismiss this task."),
        }));
      } finally {
        setBusyId(null);
      }
    }
  };

  const visible = suggestions.filter((s) => !dismissed.has(s.id));
  if (visible.length === 0) return null;

  return (
    <div className="suggestions-strip" role="status" aria-label="Suggestions">
      {visible.map((suggestion) => {
        const isResumable =
          suggestion.action === "resume_task" || suggestion.kind === "resumable_task";
        const isFailed =
          suggestion.action === "retry_task" || suggestion.kind === "failed_task";

        return (
          <div key={suggestion.id} className={`suggestion suggestion-${suggestion.severity}`}>
            <div className="suggestion-text">
              <span className="suggestion-title">{suggestion.title}</span>
              {suggestion.detail && <span className="suggestion-detail">{suggestion.detail}</span>}
              {errors[suggestion.id] && <span className="suggestion-error">{errors[suggestion.id]}</span>}
            </div>
            <div className="suggestion-actions">
              {isResumable && (
                <>
                  <button
                    type="button"
                    className="suggestion-action-btn"
                    onClick={() => handleResume(suggestion)}
                    disabled={busyId?.startsWith(suggestion.id)}
                  >
                    {busyId === `${suggestion.id}:resume` ? "Resuming..." : "Resume"}
                  </button>
                  <button
                    type="button"
                    className="suggestion-cancel-btn"
                    onClick={() => handleCancel(suggestion)}
                    disabled={busyId?.startsWith(suggestion.id)}
                  >
                    {busyId === `${suggestion.id}:cancel` ? "Cancelling..." : "Cancel"}
                  </button>
                </>
              )}
              {isFailed && (
                <>
                  <button
                    type="button"
                    className="suggestion-action-btn suggestion-retry-btn"
                    onClick={() => handleRetry(suggestion)}
                    disabled={busyId?.startsWith(suggestion.id)}
                  >
                    {busyId === `${suggestion.id}:retry` ? "Retrying..." : "Retry"}
                  </button>
                  <button
                    type="button"
                    className="suggestion-secondary-btn"
                    onClick={() => handleDismiss(suggestion)}
                    disabled={busyId?.startsWith(suggestion.id)}
                  >
                    {busyId === `${suggestion.id}:dismiss` ? "Dismissing..." : "Dismiss"}
                  </button>
                </>
              )}
              <button
                type="button"
                className="suggestion-dismiss-btn"
                onClick={() => handleDismiss(suggestion)}
                aria-label={`Dismiss: ${suggestion.title}`}
              >
                ×
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
};
