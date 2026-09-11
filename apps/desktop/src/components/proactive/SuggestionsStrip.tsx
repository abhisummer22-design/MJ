import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../services/api";
import { usePolling } from "../../hooks/usePolling";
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

  const refresh = useCallback(async () => {
    try {
      const res = await api.getSuggestions();
      setSuggestions(res.enabled ? res.suggestions : []);
    } catch {
      // A suggestion strip that cannot load is not worth interrupting the user about.
      setSuggestions([]);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  usePolling(refresh, REFRESH_INTERVAL_MS);

  const handleResume = async (suggestion: Suggestion) => {
    if (!suggestion.action_target) return;
    try {
      setBusyId(suggestion.id);
      setErrors((prev) => {
        const next = { ...prev };
        delete next[suggestion.id];
        return next;
      });
      await api.resumeTask(suggestion.action_target);
      setDismissed((prev) => new Set(prev).add(suggestion.id));
      refresh();
    } catch (err) {
      // Without this the failure was invisible: the suggestion just sat there looking
      // untouched, with nothing telling the user the resume had not happened.
      setErrors((prev) => ({
        ...prev,
        [suggestion.id]: getErrorMessage(err, "Could not resume this task."),
      }));
    } finally {
      setBusyId(null);
    }
  };

  const visible = suggestions.filter((s) => !dismissed.has(s.id));
  if (visible.length === 0) return null;

  return (
    <div className="suggestions-strip" role="status" aria-label="Suggestions">
      {visible.map((suggestion) => (
        <div key={suggestion.id} className={`suggestion suggestion-${suggestion.severity}`}>
          <div className="suggestion-text">
            <span className="suggestion-title">{suggestion.title}</span>
            {suggestion.detail && <span className="suggestion-detail">{suggestion.detail}</span>}
            {errors[suggestion.id] && <span className="suggestion-error">{errors[suggestion.id]}</span>}
          </div>
          <div className="suggestion-actions">
            {suggestion.action === "resume_task" && (
              <button
                type="button"
                className="suggestion-action-btn"
                onClick={() => handleResume(suggestion)}
                disabled={busyId === suggestion.id}
              >
                {busyId === suggestion.id ? "Resuming..." : "Resume"}
              </button>
            )}
            <button
              type="button"
              className="suggestion-dismiss-btn"
              onClick={() => setDismissed((prev) => new Set(prev).add(suggestion.id))}
              aria-label={`Dismiss: ${suggestion.title}`}
            >
              ×
            </button>
          </div>
        </div>
      ))}
    </div>
  );
};
