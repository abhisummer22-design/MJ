import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { ErrorBanner } from "../components/common/ErrorBanner";

describe("ErrorBanner Component", () => {
  it("renders nothing when message is null", () => {
    const { container } = render(<ErrorBanner message={null} />);
    expect(container.firstChild).toBeNull();
  });

  it("renders error message with retry and dismiss buttons", () => {
    const handleDismiss = vi.fn();
    const handleRetry = vi.fn();

    render(
      <ErrorBanner
        message="Backend offline. Start mj-engine."
        onDismiss={handleDismiss}
        onRetry={handleRetry}
      />
    );

    expect(screen.getByText("Backend offline. Start mj-engine.")).toBeInTheDocument();

    const retryBtn = screen.getByRole("button", { name: "Retry" });
    fireEvent.click(retryBtn);
    expect(handleRetry).toHaveBeenCalledTimes(1);

    const dismissBtn = screen.getByRole("button", { name: "Dismiss error" });
    fireEvent.click(dismissBtn);
    expect(handleDismiss).toHaveBeenCalledTimes(1);
  });
});
