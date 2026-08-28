import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { StatusIndicator } from "../components/common/StatusIndicator";

describe("StatusIndicator Component", () => {
  it("renders CONNECTED state with AI Online badge when ai_reachable is true", () => {
    render(
      <StatusIndicator
        status="CONNECTED"
        backendInfo={{
          service: "mj-engine",
          environment: "development",
          status: "ready",
          ai_configured: true,
          ai_reachable: true,
        }}
      />
    );
    expect(screen.getByText("Engine Online")).toBeInTheDocument();
    expect(screen.getByText("AI Online")).toBeInTheDocument();
  });

  it("renders CONNECTED state with AI Offline badge when ai_reachable is false", () => {
    render(
      <StatusIndicator
        status="CONNECTED"
        backendInfo={{
          service: "mj-engine",
          environment: "development",
          status: "ready",
          ai_configured: true,
          ai_reachable: false,
        }}
      />
    );
    expect(screen.getByText("Engine Online")).toBeInTheDocument();
    expect(screen.getByText("AI Offline")).toBeInTheDocument();
  });

  it("renders CONNECTING state", () => {
    render(<StatusIndicator status="CONNECTING" />);
    expect(screen.getByText("Connecting...")).toBeInTheDocument();
  });

  it("renders DISCONNECTED state", () => {
    render(<StatusIndicator status="DISCONNECTED" />);
    expect(screen.getByText("Engine Offline")).toBeInTheDocument();
  });

  it("renders ERROR state", () => {
    render(<StatusIndicator status="ERROR" />);
    expect(screen.getByText("Engine Error")).toBeInTheDocument();
  });

  it("triggers refresh callback on refresh button click", () => {
    const handleRefresh = vi.fn();
    render(<StatusIndicator status="DISCONNECTED" onRefresh={handleRefresh} />);

    const refreshBtn = screen.getByRole("button", { name: "Refresh connection" });
    fireEvent.click(refreshBtn);
    expect(handleRefresh).toHaveBeenCalledTimes(1);
  });
});
