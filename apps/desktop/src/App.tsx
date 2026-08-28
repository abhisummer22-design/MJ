import { useState, useEffect } from "react";
import type { HealthResponse } from "@mj/shared-types";
import "./App.css";

function App() {
  const [engineStatus, setEngineStatus] = useState<string>("Checking engine...");

  useEffect(() => {
    // Check if MJ backend engine is reachable
    fetch("http://127.0.0.1:8000/health")
      .then((res) => res.json())
      .then((data: HealthResponse) => {
        setEngineStatus(`Connected (${data.service}: ${data.status})`);
      })
      .catch(() => {
        setEngineStatus("Engine offline (Start mj-engine on :8000)");
      });
  }, []);

  return (
    <main className="container">
      <h1>MJ</h1>
      <p className="subtitle">Voice-First AI Operating Assistant</p>
      <div className="status-card">
        <p>
          <strong>Phase:</strong> Phase 0 / Step 0.1 (Repository Bootstrap)
        </p>
        <p>
          <strong>Engine Status:</strong>{" "}
          <span className="status-indicator">{engineStatus}</span>
        </p>
      </div>
      <p className="note">
        Baseline shell initialized. Features will be implemented in subsequent phases.
      </p>
    </main>
  );
}

export default App;
