import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../services/api";
import type { MemoryItem } from "../../types/api";
import { getErrorMessage } from "../../utils/errors";

interface MemoryPanelProps {
  open: boolean;
  onClose: () => void;
}

/**
 * Shows what MJ remembers, and lets the user take any of it back.
 *
 * MJ has been storing facts since memory was wired in, with no way to see or remove
 * them. Forgetting is the soft kind by default - the memory stops being used - with a
 * permanent delete for when the user wants the record gone rather than ignored.
 */
export const MemoryPanel: React.FC<MemoryPanelProps> = ({ open, onClose }) => {
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      setMemories((await api.getMemories()).memories);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to load memories."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) load();
  }, [open, load]);

  if (!open) return null;

  const forget = async (memory: MemoryItem, permanent: boolean) => {
    try {
      setBusyId(memory.memory_id);
      setError(null);
      await api.forgetMemory(memory.memory_id, permanent);
      setMemories((prev) => prev.filter((m) => m.memory_id !== memory.memory_id));
    } catch (err) {
      setError(getErrorMessage(err, "Failed to forget this memory."));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="memory-overlay" role="dialog" aria-modal="true" aria-labelledby="memory-title">
      <div className="memory-card">
        <div className="memory-header">
          <h2 id="memory-title" className="memory-title">
            What MJ Remembers
          </h2>
          <button type="button" className="memory-close-btn" onClick={onClose} aria-label="Close memories">
            ×
          </button>
        </div>

        <div className="memory-body">
          <p className="memory-hint">
            Facts you asked MJ to remember. Forgetting one stops MJ using it; deleting removes the
            record entirely.
          </p>

          {error && <div className="memory-error">{error}</div>}

          {loading && memories.length === 0 && <div className="memory-empty">Loading...</div>}

          {!loading && memories.length === 0 && !error && (
            <div className="memory-empty">
              Nothing remembered yet. Tell MJ &ldquo;remember that...&rdquo; and it will show up here.
            </div>
          )}

          {memories.map((memory) => (
            <div className="memory-row" key={memory.memory_id}>
              <div className="memory-row-text">
                <span className="memory-content">{memory.content}</span>
                <span className="memory-meta">
                  {memory.category} · importance {memory.importance.toFixed(2)}
                </span>
              </div>
              <div className="memory-row-actions">
                <button
                  type="button"
                  className="memory-forget-btn"
                  onClick={() => forget(memory, false)}
                  disabled={busyId === memory.memory_id}
                >
                  Forget
                </button>
                <button
                  type="button"
                  className="memory-delete-btn"
                  onClick={() => forget(memory, true)}
                  disabled={busyId === memory.memory_id}
                  title="Delete the record permanently"
                >
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
