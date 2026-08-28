import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { StatusIndicator } from "../components/common/StatusIndicator";

describe("StatusIndicator Component", () => {
  it("renders CONNECTED state with meta information", () => {
    render(
      <StatusIndicator
        status="CONNECTED"
        backendInfo={{
          service: "mj-engine",
          environment: "development",
          status: "ready",
          ai_configured: false,
        }}
      />
    );
    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.getByText("development")).toBeInTheDocument();
  });

  it("renders CONNECTING state", () => {
    render(<StatusIndicator status="CONNECTING" />);
    expect(screen.getByText("Connecting")).toBeInTheDocument();
  });

  it("renders DISCONNECTED state", () => {
    render(<StatusIndicator status="DISCONNECTED" />);
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });

  it("renders ERROR state", () => {
    render(<StatusIndicator status="ERROR" />);
    expect(screen.getByText("Error")).toBeInTheDocument();
  });

  it("triggers refresh callback on refresh button click", () => {
    const handleRefresh = vi.fn();
    render(<StatusIndicator status="DISCONNECTED" onRefresh={handleRefresh} />);

    const refreshBtn = screen.getByRole("button", { name: "Refresh connection" });
    fireEvent.click(refreshBtn);
    expect(handleRefresh).toHaveBeenCalledTimes(1);
  });
});
