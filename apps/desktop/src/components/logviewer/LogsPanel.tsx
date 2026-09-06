import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../services/api";

interface LogsPanelProps {
  open: boolean;
  onClose: () => void;
}

const REFRESH_INTERVAL_MS = 2000;
const LINE_COUNT_OPTIONS = [100, 300, 1000];

// Values are comma-separated terms, OR-matched by the backend. "Errors" needs both
// spellings: a failed tool step logs status=FAILED, a failed subsystem logs *_ERROR.
const QUICK_FILTERS: { label: string; value: string }[] = [
  { label: "All", value: "" },
  { label: "Voice", value: "VOICE_" },
  { label: "Tools", value: "TOOL_" },
  { label: "Errors", value: "ERROR,FAILED" },
];

/** Classify a line for coloring, using the event= field the session logger writes. */
function lineKind(line: string): string {
  if (/ERROR|FAILED|Traceback/i.test(line)) return "error";
  if (/event=VOICE_TOOL_|event=TOOL_/.test(line)) return "tool";
  if (/event=VOICE_/.test(line)) return "voice";
  return "plain";
}

export const LogsPanel: React.FC<LogsPanelProps> = ({ open, onClose }) => {
  const [lines, setLines] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [lineCount, setLineCount] = useState(300);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [logPath, setLogPath] = useState("");

  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stickToBottom = useRef(true);
  const inFlight = useRef(false);

  const fetchLogs = useCallback(async () => {
    // A slow read must not stack up behind the 2s poll and fire a burst of requests.
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const res = await api.getSessionLogs(lineCount, filter);
      setLines(res.lines);
      setLogPath(res.path);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to read the session log.");
    } finally {
      inFlight.current = false;
    }
  }, [lineCount, filter]);

  useEffect(() => {
    if (!open) return;
    fetchLogs();
  }, [open, fetchLogs]);

  useEffect(() => {
    if (!open || !autoRefresh) return;
    const id = setInterval(fetchLogs, REFRESH_INTERVAL_MS);
    return () => clearInterval(id);
  }, [open, autoRefresh, fetchLogs]);

  useEffect(() => {
    // Only follow new output when the user is already reading the newest lines -
    // yanking them back down while they scroll through history would be useless.
    if (stickToBottom.current && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [lines]);

  if (!open) return null;

  const handleScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  };

  return (
    <div className="logs-overlay" role="dialog" aria-modal="true" aria-labelledby="logs-title">
      <div className="logs-card">
        <div className="logs-header">
          <h2 id="logs-title" className="logs-title">
            Engine Logs
          </h2>
          <button type="button" className="logs-close-btn" onClick={onClose} aria-label="Close logs">
            ×
          </button>
        </div>

        <div className="logs-toolbar">
          <input
            type="text"
            className="logs-filter-input"
            placeholder="Filter — comma-separated terms match any (e.g. ERROR,FAILED)"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            aria-label="Filter log lines"
          />
          <select
            className="logs-count-select"
            value={lineCount}
            onChange={(e) => setLineCount(Number(e.target.value))}
            aria-label="Number of lines"
          >
            {LINE_COUNT_OPTIONS.map((n) => (
              <option key={n} value={n}>
                {n} lines
              </option>
            ))}
          </select>
          <label className="logs-auto-toggle">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
            />
            Live
          </label>
          <button type="button" className="logs-refresh-btn" onClick={fetchLogs}>
            Refresh
          </button>
        </div>

        <div className="logs-chips">
          {QUICK_FILTERS.map((chip) => (
            <button
              key={chip.label}
              type="button"
              className={`logs-chip${filter === chip.value ? " logs-chip-active" : ""}`}
              onClick={() => setFilter(chip.value)}
            >
              {chip.label}
            </button>
          ))}
        </div>

        {error && <div className="logs-error">{error}</div>}

        <div className="logs-body" ref={scrollRef} onScroll={handleScroll}>
          {lines.length === 0 ? (
            <div className="logs-empty">
              {error ? "Could not read the log." : "No matching log lines yet."}
            </div>
          ) : (
            lines.map((line, i) => (
              <div key={`${i}-${line.slice(0, 32)}`} className={`logs-line logs-line-${lineKind(line)}`}>
                {line}
              </div>
            ))
          )}
        </div>

        <div className="logs-footer">
          <span className="logs-path" title={logPath}>
            {logPath}
          </span>
          <span className="logs-count">{lines.length} lines</span>
        </div>
      </div>
    </div>
  );
};
