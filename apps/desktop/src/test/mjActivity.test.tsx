/**
 * The dashboard must stop saying MJ is working once the work is done.
 *
 * A stuck "running" indicator is not cosmetic: it tells the user their request is still in flight,
 * so they wait, or send it again, or assume something is wedged. The card behind the indicator is
 * cleared by the socket hook, and this derives its activity from that card - so the two have to agree
 * about when a run has ended.
 */

import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useMJActivity } from "../hooks/useMJActivity";
import { useChatStore } from "../state/chatStore";

function idleStore() {
  useChatStore.setState({
    connectionStatus: "CONNECTED",
    isStreaming: false,
    isLoading: false,
    activeAgentTask: null,
    pendingConfirmations: [],
    voiceStatus: null,
  } as never);
}

describe("MJ activity", () => {
  beforeEach(() => {
    useChatStore.getState().clearMessages();
    idleStore();
  });

  it("is idle with nothing in flight", () => {
    const { result } = renderHook(() => useMJActivity());

    expect(result.current.activity).toBe("idle");
    expect(result.current.taskLabel).toBeNull();
  });

  it("is working while a tool is running", () => {
    useChatStore.setState({
      activeAgentTask: { taskId: "t1", toolName: "browser.open", status: "TOOL_STARTED" },
    } as never);

    const { result } = renderHook(() => useMJActivity());

    expect(result.current.activity).toBe("thinking");
    expect(result.current.taskLabel).toBe("browser.open");
  });

  it("stops working when the run's card is cleared", () => {
    useChatStore.setState({
      activeAgentTask: { taskId: "t1", toolName: "browser.open", status: "TOOL_STARTED" },
    } as never);
    renderHook(() => useMJActivity()).result.current.activity === "thinking";

    // This is the normal ending: the socket hook clears the card.
    useChatStore.setState({ activeAgentTask: null } as never);

    const { result } = renderHook(() => useMJActivity());
    expect(result.current.activity).toBe("idle");
  });

  it.each(["AGENT_COMPLETED", "AGENT_ABORTED", "AGENT_FAILED", "AGENT_CANCELLED"])(
    "does not report work in flight once the card says %s",
    (status) => {
      // A terminal status is a fact about the run, independent of whether the card was cleared. It
      // used to be compared against "COMPLETED" - a value the engine never puts in this field, since
      // it holds event type names - so this could never be honoured.
      useChatStore.setState({
        activeAgentTask: { taskId: "t1", toolName: "browser.open", status },
      } as never);

      const { result } = renderHook(() => useMJActivity());

      expect(result.current.activity).toBe("idle");
      expect(result.current.taskLabel).toBeNull();
    },
  );

  it("still reports waiting on the model when a reply is requested but nothing has streamed", () => {
    useChatStore.setState({ isLoading: true } as never);

    const { result } = renderHook(() => useMJActivity());

    expect(result.current.activity).toBe("thinking");
    expect(result.current.reason).toBe("Waiting on the model");
  });

  it("an unreachable engine outranks everything else", () => {
    useChatStore.setState({
      connectionStatus: "DISCONNECTED",
      isLoading: true,
      activeAgentTask: { taskId: "t1", status: "TOOL_STARTED" },
    } as never);

    const { result } = renderHook(() => useMJActivity());

    expect(result.current.activity).toBe("offline");
  });
});