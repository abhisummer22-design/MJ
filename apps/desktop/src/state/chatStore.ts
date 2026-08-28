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
  lastError: string | null;
  backendInfo: BackendStatusResponse | null;

  // Actions
  addMessage: (role: MessageRole, content: string) => ChatMessage;
  setLoading: (loading: boolean) => void;
  setError: (error: string | null) => void;
  setConnectionStatus: (status: ConnectionStatus) => void;
  setBackendInfo: (info: BackendStatusResponse | null) => void;
  clearMessages: () => void;
}

export const useChatStore = create<ChatState>((set) => ({
  messages: [],
  connectionStatus: "CONNECTING",
  isLoading: false,
  lastError: null,
  backendInfo: null,

  addMessage: (role: MessageRole, content: string) => {
    const newMessage: ChatMessage = {
      id: `msg-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`,
      role,
      content,
      createdAt: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    };

    set((state) => ({
      messages: [...state.messages, newMessage],
    }));

    return newMessage;
  },

  setLoading: (isLoading: boolean) => set({ isLoading }),

  setError: (lastError: string | null) => set({ lastError }),

  setConnectionStatus: (connectionStatus: ConnectionStatus) =>
    set({ connectionStatus }),

  setBackendInfo: (backendInfo: BackendStatusResponse | null) =>
    set({ backendInfo }),

  clearMessages: () => set({ messages: [] }),
}));
