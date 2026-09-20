import { useEffect, useRef, useState } from "react";
import { useBackendStatus } from "./hooks/useBackendStatus";
import { useWebSocket } from "./hooks/useWebSocket";
import { useChatStore } from "./state/chatStore";
import { api } from "./services/api";
import { wsService } from "./services/websocket";
import { AppShell } from "./components/layout/AppShell";
import { ChatArea } from "./components/chat/ChatArea";
import { InputBar } from "./components/chat/InputBar";
import { ConfirmationModal } from "./components/confirmation/ConfirmationModal";
import { SettingsPanel } from "./components/settings/SettingsPanel";
import { VoicePanel } from "./components/voice/VoicePanel";
import { LogsPanel } from "./components/logviewer/LogsPanel";
import { SuggestionsStrip } from "./components/proactive/SuggestionsStrip";
import { useWakeWord } from "./hooks/useWakeWord";
import { TaskProgress } from "./components/task/TaskProgress";
import { MemoryPanel } from "./components/memory/MemoryPanel";
import { DashboardPanel } from "./components/dashboard/DashboardPanel";
import { PanelErrorBoundary } from "./components/common/PanelErrorBoundary";
import { OrbitalSimulatorView } from "./components/simulator/OrbitalSimulatorView";
import { detectLocalCommand } from "./utils/commandRouter";
import "./App.css";


export function App() {
  const { connectionStatus, backendInfo, lastError, checkStatus } = useBackendStatus();
  const { sendStreamingMessage, interrupt, isStreaming, isLoading } = useWebSocket();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [logsOpen, setLogsOpen] = useState(false);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [orbitalStudioOpen, setOrbitalStudioOpen] = useState(false);
  // Hearing the wake word opens the voice panel; it never starts talking on its own.
  const { listening: wakeListening } = useWakeWord(() => setVoiceOpen(true));

  const messages = useChatStore((s) => s.messages);
  const loadMessages = useChatStore((s) => s.loadMessages);
  const pendingConfirmations = useChatStore((s) => s.pendingConfirmations);
  const reconcilePendingConfirmations = useChatStore((s) => s.reconcilePendingConfirmations);
  const setError = useChatStore((s) => s.setError);
  const clearMessages = useChatStore((s) => s.clearMessages);
  const triggerTaskRefresh = useChatStore((s) => s.triggerTaskRefresh);
  const addMessage = useChatStore((s) => s.addMessage);

  const hasLoadedHistory = useRef(false);

  useEffect(() => {
    if (connectionStatus !== "CONNECTED") return undefined;

    // The conversation is read once per launch: after that the socket keeps it current.
    if (!hasLoadedHistory.current) {
      hasLoadedHistory.current = true;
      api
        .getConversationHistory("default-session")
        .then((history) => {
          loadMessages(history || []);
        })
        .catch(() => {
          // Ignore background history fetch errors
        });
    }

    // What is waiting for an answer is read every time the engine appears or comes back. A question can be
    // raised, answered or run out of time while the app cannot hear the engine, and this list is all the app has
    // to go on. It is applied even when empty: that is how a question that is gone stops being shown.
    const shownBefore = new Set(useChatStore.getState().pendingConfirmations.map((c) => c.confirmation_id));
    let superseded = false;
    api
      .getPendingConfirmations()
      .then((confirmations) => {
        if (!superseded) {
          reconcilePendingConfirmations(confirmations, shownBefore);
        }
      })
      .catch(() => {
        // Ignore background confirmation fetch errors
      });
    return () => {
      superseded = true;
    };
  }, [connectionStatus, loadMessages, reconcilePendingConfirmations]);

  const handleSendMessage = async (content: string) => {
    const trimmed = content.trim();
    if (!trimmed || isLoading || isStreaming) return;

    // 1. Intercept system and local commands before AI provider
    const localCommand = detectLocalCommand(trimmed);
    if (localCommand === "CLEAR_CHAT") {
      try {
        setError(null);
        await api.clearConversationHistory("default-session");
        clearMessages();
        addMessage("assistant", "Chat history cleared.");
        triggerTaskRefresh();
      } catch {
        setError("Unable to clear chat history.");
      }
      return;
    }

    // 2. Standard message forwarding to streaming AI pipeline
    sendStreamingMessage(trimmed);
  };


  const handleDismissError = () => {
    setError(null);
  };

  // The error banner's "Retry" and the header's refresh button. They re-check the engine, and also
  // bring the WebSocket back if it is down: it used to be left dead until the app was restarted.
  const handleRefreshStatus = () => {
    wsService.ensureConnected();
    void checkStatus();
  };

  const isBusy = isLoading || isStreaming;

  return (
    <>
      <AppShell
        connectionStatus={connectionStatus}
        backendInfo={backendInfo}
        lastError={lastError}
        onRefreshStatus={handleRefreshStatus}
        onDismissError={handleDismissError}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenVoice={() => setVoiceOpen((prev) => !prev)}
        onOpenLogs={() => setLogsOpen(true)}
        onOpenMemory={() => setMemoryOpen(true)}
        onOpenOrbitalStudio={() => setOrbitalStudioOpen(true)}
        wakeListening={wakeListening}
        voiceActive={voiceOpen}
      >
        {/* The dashboard is the app's one screen now, not a panel over the chat: the
            chat renders inside it (as children) instead of behind it, so there is
            nothing left to close back to. A panel that throws while rendering would
            otherwise show nothing at all, which looks exactly like a broken screen. */}
        <PanelErrorBoundary label="The activity dashboard could not open">
          <DashboardPanel
            chatInput={
              voiceOpen ? (
                <VoicePanel open={voiceOpen} onClose={() => setVoiceOpen(false)} />
              ) : (
                <InputBar
                  onSendMessage={handleSendMessage}
                  onInterrupt={interrupt}
                  disabled={connectionStatus === "DISCONNECTED"}
                  isLoading={isBusy}
                  placeholder={
                    connectionStatus === "DISCONNECTED"
                      ? "Backend engine offline. Start mj-engine to chat..."
                      : isBusy
                      ? "MJ is responding in real-time..."
                      : "Type a message to MJ..."
                  }
                />
              )
            }
          >
            <SuggestionsStrip />
            <TaskProgress />
            <ChatArea messages={messages} isLoading={isLoading && !isStreaming} />
          </DashboardPanel>
        </PanelErrorBoundary>
      </AppShell>
      <ConfirmationModal confirmations={pendingConfirmations} />
      <SettingsPanel open={settingsOpen} onClose={() => setSettingsOpen(false)} />
      <LogsPanel open={logsOpen} onClose={() => setLogsOpen(false)} />
      <MemoryPanel open={memoryOpen} onClose={() => setMemoryOpen(false)} />
      {orbitalStudioOpen && (
        <OrbitalSimulatorView onClose={() => setOrbitalStudioOpen(false)} />
      )}
    </>
  );
}

export default App;
