/**
 * Global Chat and Application State Store (Zustand)
 */

import { create } from "zustand";
import type {
  ChatMessage,
  ConnectionStatus,
  MessageRole,
  BackendStatusResponse,
} from "../types/api";

interface ChatState {
  messages: ChatMessage[];
  connectionStatus: ConnectionStatus;
  isLoading: boolean;
  isStreaming: boolean;
  streamingMessageId: string | null;
  lastError: string | null;
  backendInfo: BackendStatusResponse | null;

  // Actions
  addMessage: (role: MessageRole, content: string, id?: string) => ChatMessage;
  loadMessages: (messages: ChatMessage[]) => void;
  startStreamingAssistantMessage: (id: string) => ChatMessage;
  appendStreamingDelta: (id: string, delta: string) => void;
  finishStreaming: (id: string) => void;
  setLoading: (loading: boolean) => void;
  setError: (error: string | null) => void;
  setConnectionStatus: (status: ConnectionStatus) => void;
  setBackendInfo: (info: BackendStatusResponse | null) => void;
  clearMessages: () => void;
}

export const useChatStore = create<ChatState>((set, get) => ({
  messages: [],
  connectionStatus: "CONNECTING",
  isLoading: false,
  isStreaming: false,
  streamingMessageId: null,
  lastError: null,
  backendInfo: null,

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

  finishStreaming: (id: string) => {
    set((state) => ({
      messages: state.messages.map((msg) =>
        msg.id === id ? { ...msg, isStreaming: false } : msg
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

  clearMessages: () =>
    set({
      messages: [],
      isStreaming: false,
      streamingMessageId: null,
    }),
}));
