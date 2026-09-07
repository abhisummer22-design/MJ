import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render } from "@testing-library/react";
import { usePolling } from "../hooks/usePolling";

function Harness({ fn, interval, enabled }: { fn: () => void; interval: number; enabled?: boolean }) {
  usePolling(fn, interval, enabled);
  return null;
}

function setVisibility(state: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("usePolling", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("calls the callback on the interval while visible", () => {
    const fn = vi.fn();
    render(<Harness fn={fn} interval={1000} />);

    vi.advanceTimersByTime(3000);

    expect(fn).toHaveBeenCalledTimes(3);
  });

  it("stops polling while the window is hidden", () => {
    const fn = vi.fn();
    render(<Harness fn={fn} interval={1000} />);
    vi.advanceTimersByTime(2000);
    const whileVisible = fn.mock.calls.length;

    setVisibility("hidden");
    vi.advanceTimersByTime(10000);

    expect(fn.mock.calls.length).toBe(whileVisible);
  });

  it("refreshes immediately when the window comes back", () => {
    const fn = vi.fn();
    render(<Harness fn={fn} interval={1000} />);
    setVisibility("hidden");
    vi.advanceTimersByTime(5000);
    const whileHidden = fn.mock.calls.length;

    setVisibility("visible");

    expect(fn.mock.calls.length).toBe(whileHidden + 1);
  });

  it("does nothing at all when disabled", () => {
    const fn = vi.fn();
    render(<Harness fn={fn} interval={1000} enabled={false} />);

    vi.advanceTimersByTime(5000);

    expect(fn).not.toHaveBeenCalled();
  });

  it("stops polling once unmounted", () => {
    const fn = vi.fn();
    const { unmount } = render(<Harness fn={fn} interval={1000} />);
    vi.advanceTimersByTime(1000);
    const before = fn.mock.calls.length;

    unmount();
    vi.advanceTimersByTime(5000);

    expect(fn.mock.calls.length).toBe(before);
  });
});
