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

  loadMessages: (messages: ChatMessage[]) => {
    set({ messages });
  },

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
    set((state) => ({
      messages: state.messages.map((msg) =>
        msg.id === id ? { ...msg, isStreaming: false, truncated } : msg
      ),
      isStreaming: false,
      streamingMessageId: null,
      isLoading: false,
    }));
  },

  finishStreamingWithError: (id: string, errorMessage: string) => {
    set((state) => ({
      // If some text already streamed in before the error, keep it as-is - only an
      // empty bubble (error hit before any token arrived) gets the error text, so a
      // partially-completed answer is never overwritten with the error message.
      messages: state.messages.map((msg) =>
        msg.id === id ? { ...msg, content: msg.content || `⚠️ ${errorMessage}`, isStreaming: false } : msg
      ),
      isStreaming: false,
      streamingMessageId: null,
      isLoading: false,
    }));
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
