import { useBackendStatus } from "./hooks/useBackendStatus";
import { useChatStore } from "./state/chatStore";
import { api } from "./services/api";
import { AppShell } from "./components/layout/AppShell";
import { ChatArea } from "./components/chat/ChatArea";
import { InputBar } from "./components/chat/InputBar";
import "./App.css";

export function App() {
  const { connectionStatus, backendInfo, lastError, checkStatus } = useBackendStatus();

  const messages = useChatStore((s) => s.messages);
  const isLoading = useChatStore((s) => s.isLoading);
  const addMessage = useChatStore((s) => s.addMessage);
  const setLoading = useChatStore((s) => s.setLoading);
  const setError = useChatStore((s) => s.setError);

  const handleSendMessage = async (content: string) => {
    if (!content.trim() || isLoading) return;

    // 1. Add user message to local state
    addMessage("user", content);
    setLoading(true);
    setError(null);

    try {
      // 2. Call centralized API client
      const responseText = await api.sendChatMessage(content);

      // 3. Add assistant response to local state
      addMessage("assistant", responseText);
    } catch (err: unknown) {
      const errorMsg = err instanceof Error ? err.message : "Failed to communicate with MJ engine.";
      setError(errorMsg);
      addMessage("system", `Error: ${errorMsg}`);
    } finally {
      setLoading(false);
    }
  };

  const handleDismissError = () => {
    setError(null);
  };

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
          isLoading={isLoading}
          placeholder={
            connectionStatus === "DISCONNECTED"
              ? "Backend engine offline. Start mj-engine to chat..."
              : "Type a message to MJ..."
          }
        />
      }
    >
      <ChatArea messages={messages} isLoading={isLoading} />
    </AppShell>
  );
}

export default App;
