/**
 * Global Chat and Application State Store (Zustand)
 */

import { create } from "zustand";
import type {
  ChatMessage,
  ConnectionStatus,
  MessageRole,
  BackendStatusResponse,
  ConfirmationItem,
} from "../types/api";

/** What the app says when a reload of the conversation lands on a turn that was still streaming. */
const RELOAD_CUT_ANSWER_SHORT =
  "MJ's reply was cut short when the conversation was re-read from the engine. Send the question again for a full answer.";

interface ChatState {
  messages: ChatMessage[];
  connectionStatus: ConnectionStatus;
  isLoading: boolean;
  isStreaming: boolean;
  streamingMessageId: string | null;
  lastError: string | null;
  backendInfo: BackendStatusResponse | null;
  pendingConfirmations: ConfirmationItem[];
  activeAgentTask: {
    taskId?: string;
    stepId?: string;
    toolName?: string;
    status?: string;
    summary?: string;
    description?: string;
    completedSteps?: number;
    totalSteps?: number;
  } | null;
  voiceStatus: string | null;
  taskRefreshTrigger: number;

  // Actions
  addMessage: (role: MessageRole, content: string, id?: string) => ChatMessage;
  loadMessages: (messages: ChatMessage[]) => void;
  startStreamingAssistantMessage: (id: string) => ChatMessage;
  appendStreamingDelta: (id: string, delta: string) => void;
  finishStreaming: (id: string, truncated?: boolean) => void;
  finishStreamingWithError: (id: string, errorMessage: string) => void;
  setLoading: (loading: boolean) => void;
  setError: (error: string | null) => void;
  setConnectionStatus: (status: ConnectionStatus) => void;
  setBackendInfo: (info: BackendStatusResponse | null) => void;
  addConfirmation: (item: ConfirmationItem) => void;
  removeConfirmation: (confirmationId: string) => void;
  setPendingConfirmations: (items: ConfirmationItem[]) => void;
  reconcilePendingConfirmations: (fromEngine: ConfirmationItem[], shownBefore?: ReadonlySet<string>) => void;
  setActiveAgentTask: (task: any) => void;
  setVoiceStatus: (status: string | null) => void;
  clearMessages: () => void;
  triggerTaskRefresh: () => void;
}

export const useChatStore = create<ChatState>((set, get) => ({
  messages: [],
  connectionStatus: "CONNECTING",
  isLoading: false,
  isStreaming: false,
  streamingMessageId: null,
  lastError: null,
  backendInfo: null,
  pendingConfirmations: [],
  activeAgentTask: null,
  voiceStatus: null,
  taskRefreshTrigger: 0,

  addMessage: (role: MessageRole, content: string, id?: string) => {
    const newMessage: ChatMessage = {
      id: id || `msg-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`,
      role,
      content,
      createdAt: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      isStreaming: false,
    };

    set((state) => ({
      messages: [...state.messages, newMessage],
    }));

    return newMessage;
  },

  /**
   * Takes the engine's own copy of the conversation, which is what the app re-reads whenever the
   * engine appears or comes back.
   *
   * A turn that is still streaming is the one thing that copy cannot have: the engine writes a reply
   * only once it has finished writing it (`ws.py:194-220`), so mid-answer its list holds the question
   * and nothing else. Replacing the list with it used to throw the half-answer away and leave
   * `isStreaming` set - the bubble gone, every later delta for that request landing on nothing and
   * discarded, and the composer locked on a turn that could never finish.
   *
   * So the reload ends the turn instead of splitting from it: what the person had already read stays
   * on screen, marked no longer streaming, and the flags agree with what is on screen again. A turn
   * still waiting for its first token (`isLoading`, no bubble yet) is left alone - the reload says
   * nothing about a turn that has not begun, and the engine is still working on it.
   */
  loadMessages: (messages: ChatMessage[]) =>
    set((state) => {
      const streamingId = state.isStreaming ? state.streamingMessageId : null;
      if (streamingId === null) {
        return { messages };
      }
      // The engine's finished answer is the better copy when it happens to carry the same id.
      const carried = messages.some((m) => m.id === streamingId)
        ? null
        : state.messages.find((m) => m.id === streamingId) ?? null;
      return {
        messages: carried ? [...messages, { ...carried, isStreaming: false }] : messages,
        isStreaming: false,
        streamingMessageId: null,
        lastError: RELOAD_CUT_ANSWER_SHORT,
      };
    }),

  startStreamingAssistantMessage: (id: string) => {
    const existing = get().messages.find((m) => m.id === id);
    if (existing) {
      set({ isStreaming: true, streamingMessageId: id });
      return existing;
    }

    const newMessage: ChatMessage = {
      id,
      role: "assistant",
      content: "",
      createdAt: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      isStreaming: true,
    };

    set((state) => ({
      messages: [...state.messages, newMessage],
      isStreaming: true,
      streamingMessageId: id,
    }));

    return newMessage;
  },

  appendStreamingDelta: (id: string, delta: string) => {
    set((state) => ({
      messages: state.messages.map((msg) =>
        msg.id === id ? { ...msg, content: msg.content + delta, isStreaming: true } : msg
      ),
    }));
  },

  finishStreaming: (id: string, truncated: boolean = false) => {
    set((state) => {
      const closesTheActiveStream = state.streamingMessageId === id;
      return {
        messages: state.messages.map((msg) =>
          msg.id === id ? { ...msg, isStreaming: false, truncated } : msg
        ),
        // A completion for some other answer closes only its own bubble. Releasing the global
        // streaming flags here used to freeze the answer the user is actually watching - its
        // bubble stayed marked streaming forever while the app reported itself idle - because a
        // background turn (an expired-confirmation notice, say) finished alongside a live one.
        ...(closesTheActiveStream
          ? { isStreaming: false, streamingMessageId: null, isLoading: false }
          : {}),
      };
    });
  },

  finishStreamingWithError: (id: string, errorMessage: string) => {
    set((state) => {
      const closesTheActiveStream = state.streamingMessageId === id;
      return {
        // If some text already streamed in before the error, keep it as-is - only an
        // empty bubble (error hit before any token arrived) gets the error text, so a
        // partially-completed answer is never overwritten with the error message.
        messages: state.messages.map((msg) =>
          msg.id === id ? { ...msg, content: msg.content || `⚠️ ${errorMessage}`, isStreaming: false } : msg
        ),
        // Same rule as finishStreaming: an error on a background turn must not end the answer
        // the user is reading, or report the app idle while that answer is still streaming.
        ...(closesTheActiveStream
          ? { isStreaming: false, streamingMessageId: null, isLoading: false }
          : {}),
      };
    });
  },

  setLoading: (isLoading: boolean) => set({ isLoading }),

  setError: (lastError: string | null) => set({ lastError }),

  setConnectionStatus: (connectionStatus: ConnectionStatus) =>
    set({ connectionStatus }),

  setBackendInfo: (backendInfo: BackendStatusResponse | null) =>
    set({ backendInfo }),

  addConfirmation: (item: ConfirmationItem) =>
    set((state) => {
      const exists = state.pendingConfirmations.some((c) => c.confirmation_id === item.confirmation_id);
      if (exists) {
        return {
          pendingConfirmations: state.pendingConfirmations.map((c) =>
            c.confirmation_id === item.confirmation_id ? { ...c, ...item } : c
          ),
        };
      }
      return {
        pendingConfirmations: [...state.pendingConfirmations, item],
      };
    }),

  removeConfirmation: (confirmationId: string) =>
    set((state) => ({
      pendingConfirmations: state.pendingConfirmations.filter((c) => c.confirmation_id !== confirmationId),
    })),

  setPendingConfirmations: (pendingConfirmations: ConfirmationItem[]) =>
    set({ pendingConfirmations }),

  // Brings the waiting questions in line with the engine's own list, which the app fetches whenever the engine
  // (re)appears: a question can be raised, answered or run out of time while the app cannot hear the engine.
  //  - what the engine lists is shown (over what the app already knew of it);
  //  - what the app was showing before it asked, and the engine no longer lists, has been answered or has
  //    expired, so it goes;
  //  - what reached the app over the socket while the request was in flight is newer than the reply, so it stays.
  // The oldest question comes first: it is the one that runs out of time first, and the modal shows the first.
  reconcilePendingConfirmations: (fromEngine: ConfirmationItem[], shownBefore: ReadonlySet<string> = new Set()) =>
    set((state) => {
      const known = new Map(state.pendingConfirmations.map((c) => [c.confirmation_id, c]));
      const listed = new Set(fromEngine.map((c) => c.confirmation_id));
      const fromReply = fromEngine.map((c) => ({ ...known.get(c.confirmation_id), ...c }));
      const arrivedMeanwhile = state.pendingConfirmations.filter(
        (c) => !listed.has(c.confirmation_id) && !shownBefore.has(c.confirmation_id)
      );
      const asked = (c: ConfirmationItem) => Date.parse(c.created_at) || 0;
      return {
        pendingConfirmations: [...fromReply, ...arrivedMeanwhile].sort((a, b) => asked(a) - asked(b)),
      };
    }),

  // Accepts an updater so callers can merge into the current task: progress arrives
  // across several events and no single one carries every field.
  setActiveAgentTask: (activeAgentTask: any) =>
    set((state) => ({
      activeAgentTask:
        typeof activeAgentTask === "function" ? activeAgentTask(state.activeAgentTask) : activeAgentTask,
    })),

  setVoiceStatus: (voiceStatus: string | null) => set({ voiceStatus }),

  clearMessages: () => {
    set((state) => ({
      messages: [],
      isStreaming: false,
      streamingMessageId: null,
      taskRefreshTrigger: state.taskRefreshTrigger + 1,
    }));
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("mj:refresh-tasks"));
    }
  },

  triggerTaskRefresh: () => {
    set((state) => ({
      taskRefreshTrigger: state.taskRefreshTrigger + 1,
    }));
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("mj:refresh-tasks"));
    }
  },
}));
