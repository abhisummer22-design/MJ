import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../services/api";
import { usePolling } from "../../hooks/usePolling";
import type { MemoryItem } from "../../types/api";

const REFRESH_INTERVAL_MS = 45000;
const SNIPPET_COUNT = 4;

/**
 * A glance at what MJ remembers, right on the screen the user is already looking at -
 * the full list with forget/delete still lives in the Memory panel (🧠 in the header).
 * Failing to load is not worth interrupting the dashboard for, so it degrades to an
 * empty card rather than surfacing an error like the panel does.
 */
export const MemorySnippetsCard: React.FC = () => {
  const [memories, setMemories] = useState<MemoryItem[]>([]);

  const refresh = useCallback(async () => {
    try {
      const res = await api.getMemories();
      setMemories(
        [...res.memories].sort((a, b) => b.importance - a.importance).slice(0, SNIPPET_COUNT),
      );
    } catch {
      setMemories([]);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  usePolling(refresh, REFRESH_INTERVAL_MS);

  return (
    <section className="dashboard-card">
      <h3 className="dashboard-card-title">MEMORY</h3>
      {memories.length === 0 ? (
        <p className="dashboard-memory-empty">Nothing remembered yet.</p>
      ) : (
        <ul className="dashboard-memory-list">
          {memories.map((memory) => (
            <li className="dashboard-memory-item" key={memory.memory_id}>
              <span className="dashboard-memory-content">{memory.content}</span>
              <span className="dashboard-memory-category">{memory.category}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
};
