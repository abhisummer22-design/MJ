import { useEffect, useRef } from "react";
import { useBackendStatus } from "./hooks/useBackendStatus";
import { useWebSocket } from "./hooks/useWebSocket";
import { useChatStore } from "./state/chatStore";
import { api } from "./services/api";
import { AppShell } from "./components/layout/AppShell";
import { ChatArea } from "./components/chat/ChatArea";
import { InputBar } from "./components/chat/InputBar";
import "./App.css";

export function App() {
  const { connectionStatus, backendInfo, lastError, checkStatus } = useBackendStatus();
  const { sendStreamingMessage, isStreaming, isLoading } = useWebSocket();

  const messages = useChatStore((s) => s.messages);
  const loadMessages = useChatStore((s) => s.loadMessages);
  const setError = useChatStore((s) => s.setError);

  const hasLoadedHistory = useRef(false);

  useEffect(() => {
    if (connectionStatus === "CONNECTED" && !hasLoadedHistory.current) {
      hasLoadedHistory.current = true;
      api
        .getConversationHistory("default-session")
        .then((history) => {
          if (history && history.length > 0) {
            loadMessages(history);
          }
        })
        .catch(() => {
          // Ignore background history fetch errors
        });
    }
  }, [connectionStatus, loadMessages]);

  const handleSendMessage = (content: string) => {
    if (!content.trim() || isLoading || isStreaming) return;
    sendStreamingMessage(content);
  };

  const handleDismissError = () => {
    setError(null);
  };

  const isBusy = isLoading || isStreaming;

  return (
    <AppShell
      connectionStatus={connectionStatus}
      backendInfo={backendInfo}
      lastError={lastError}
      onRefreshStatus={checkStatus}
      onDismissError={handleDismissError}
      footer={
        <InputBar
          onSendMessage={handleSendMessage}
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
      }
    >
      <ChatArea messages={messages} isLoading={isLoading && !isStreaming} />
    </AppShell>
  );
}

export default App;
