import React, { useCallback, useEffect, useState } from "react";
import { api } from "../../services/api";
import { getErrorMessage } from "../../utils/errors";
import type {
  AIKeysStatusResponse,
  PreferencesResponse,
  ProviderKeyInfo,
  UpdateAIKeysPayload,
  UpdatePreferencesPayload,
} from "../../types/api";

interface SettingsPanelProps {
  open: boolean;
  onClose: () => void;
}

type ProviderKey = "primary" | "groq" | "gemini";

const PROVIDER_LABELS: Record<ProviderKey, string> = {
  primary: "Local Gateway (Primary)",
  groq: "Groq",
  gemini: "Google Gemini",
};

function buildPayload(provider: ProviderKey, value: string): UpdateAIKeysPayload {
  switch (provider) {
    case "primary":
      return { primary_api_key: value };
    case "groq":
      return { groq_api_key: value };
    case "gemini":
      return { gemini_api_key: value };
  }
}

const ORDER_PRESETS: { value: string; label: string }[] = [
  { value: "primary,groq,gemini", label: "My PC first, then cloud (default)" },
  { value: "gemini,primary,groq", label: "Gemini first, then my PC" },
];

const SHORT_PROVIDER_NAMES: Record<string, string> = {
  primary: "Local Gateway",
  groq: "Groq",
  gemini: "Gemini",
};

function describeOrder(order: string | undefined): string {
  const names = (order || "primary,groq,gemini")
    .split(",")
    .map((name) => SHORT_PROVIDER_NAMES[name.trim()] ?? name.trim())
    .filter(Boolean);
  return names.join(" → ");
}

const PREFERENCE_LABELS: Record<string, string> = {
  reply_language: "Reply language",
  reply_style: "Reply style",
  voice_name: "Voice",
  wake_word: "Wake phrase",
};

export const SettingsPanel: React.FC<SettingsPanelProps> = ({ open, onClose }) => {
  const [status, setStatus] = useState<AIKeysStatusResponse | null>(null);
  const [inputs, setInputs] = useState<Record<ProviderKey, string>>({ primary: "", groq: "", gemini: "" });
  const [busy, setBusy] = useState<ProviderKey | null>(null);
  const [orderBusy, setOrderBusy] = useState(false);
  const [geminiModel, setGeminiModel] = useState("");
  const [modelBusy, setModelBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);
  const [prefs, setPrefs] = useState<PreferencesResponse | null>(null);
  const [prefsBusy, setPrefsBusy] = useState(false);
  const [prefsError, setPrefsError] = useState<string | null>(null);

  const loadStatus = useCallback(async () => {
    try {
      setError(null);
      const res = await api.getAIKeysStatus();
      setStatus(res);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to load AI provider settings."));
    }
  }, []);

  // Preferences report their own failures: they load independently of the API keys, and
  // sharing one error slot meant whichever request failed last hid the other's message.
  const loadPreferences = useCallback(async () => {
    try {
      setPrefsError(null);
      setPrefs(await api.getPreferences());
    } catch (err) {
      setPrefsError(getErrorMessage(err, "Failed to load preferences."));
    }
  }, []);

  const savePreference = async (payload: UpdatePreferencesPayload) => {
    try {
      setPrefsBusy(true);
      setPrefsError(null);
      setSavedMessage(null);
      setPrefs(await api.updatePreferences(payload));
      setSavedMessage("Preference saved.");
    } catch (err) {
      setPrefsError(getErrorMessage(err, "Failed to save preference."));
    } finally {
      setPrefsBusy(false);
    }
  };

  useEffect(() => {
    if (open) {
      loadStatus();
      loadPreferences();
      setInputs({ primary: "", groq: "", gemini: "" });
      setSavedMessage(null);
    }
  }, [open, loadStatus, loadPreferences]);

  // The model field starts from what is saved, and follows it after a save; it is only the user's own
  // typing in between that is kept.
  const savedGeminiModel = status?.gemini.model;
  useEffect(() => {
    setGeminiModel(savedGeminiModel ?? "");
  }, [savedGeminiModel]);

  if (!open) {
    return null;
  }

  const handleOrderChange = async (order: string) => {
    try {
      setOrderBusy(true);
      setError(null);
      setSavedMessage(null);
      setStatus(await api.updateAIKeys({ provider_order: order }));
      setSavedMessage(`Now asking: ${describeOrder(order)}.`);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to change the AI order."));
    } finally {
      setOrderBusy(false);
    }
  };

  const handleModelSave = async () => {
    const model = geminiModel.trim();
    if (!model) return;
    try {
      setModelBusy(true);
      setError(null);
      setSavedMessage(null);
      const res = await api.updateAIKeys({ gemini_model: model });
      setStatus(res);
      setGeminiModel(res.gemini.model); // the backend's normalised id (trimmed, "models/" prefix removed)
      setSavedMessage(`Gemini will use ${res.gemini.model}.`);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to save the Gemini model."));
    } finally {
      setModelBusy(false);
    }
  };

  const handleSave = async (provider: ProviderKey) => {
    const value = inputs[provider].trim();
    if (!value) return;
    try {
      setBusy(provider);
      setError(null);
      setSavedMessage(null);
      const res = await api.updateAIKeys(buildPayload(provider, value));
      setStatus(res);
      setInputs((prev) => ({ ...prev, [provider]: "" }));
      setSavedMessage(`${PROVIDER_LABELS[provider]} key saved.`);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to save key."));
    } finally {
      setBusy(null);
    }
  };

  const handleClear = async (provider: ProviderKey) => {
    try {
      setBusy(provider);
      setError(null);
      setSavedMessage(null);
      const res = await api.updateAIKeys(buildPayload(provider, ""));
      setStatus(res);
      setSavedMessage(`${PROVIDER_LABELS[provider]} key cleared.`);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to clear key."));
    } finally {
      setBusy(null);
    }
  };

  const renderRow = (provider: ProviderKey, info: ProviderKeyInfo | undefined) => (
    <div className="settings-row" key={provider}>
      <div className="settings-row-header">
        <span className="settings-provider-name">{PROVIDER_LABELS[provider]}</span>
        {info?.configured ? (
          <span className="settings-badge settings-badge-on">Configured {info.key_preview}</span>
        ) : (
          <span className="settings-badge settings-badge-off">Not set</span>
        )}
      </div>
      {info?.base_url && <div className="settings-base-url">{info.base_url}</div>}
      <div className="settings-row-controls">
        <input
          type="password"
          className="settings-input"
          placeholder={
            info?.configured ? `Current: ${info.key_preview} — enter new key to replace` : "Enter API key"
          }
          value={inputs[provider]}
          onChange={(e) => setInputs((prev) => ({ ...prev, [provider]: e.target.value }))}
          disabled={busy === provider}
          autoComplete="off"
        />
        <button
          type="button"
          className="settings-save-btn"
          onClick={() => handleSave(provider)}
          disabled={busy === provider || !inputs[provider].trim()}
        >
          {busy === provider ? "Saving..." : "Save"}
        </button>
        <button
          type="button"
          className="settings-clear-btn"
          onClick={() => handleClear(provider)}
          disabled={busy === provider || !info?.configured}
        >
          Clear
        </button>
      </div>
    </div>
  );

  return (
    <div className="settings-overlay" role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <div className="settings-card">
        <div className="settings-header">
          <h2 id="settings-title" className="settings-title">
            AI Provider Settings
          </h2>
          <button type="button" className="settings-close-btn" onClick={onClose} aria-label="Close settings">
            ×
          </button>
        </div>

        <div className="settings-body">
          <p className="settings-hint">
            MJ tries these in order: {describeOrder(status?.provider_order)}. A provider with no key is skipped,
            and if one cannot be reached MJ moves on to the next. Changes apply immediately, no restart needed.
          </p>

          {error && <div className="settings-error">{error}</div>}
          {savedMessage && <div className="settings-success">{savedMessage}</div>}

          {renderRow("primary", status?.primary)}
          {renderRow("groq", status?.groq)}
          {renderRow("gemini", status?.gemini)}

          {status && (
            <>
              <h3 className="settings-section-title">Which AI answers first</h3>
              <p className="settings-hint">
                Put Gemini first to use your Gemini key for everything, and keep your PC as the backup. The
                model decides which PC action to run, so use a current model that supports function calling.
              </p>
              <div className="settings-pref-row">
                <label className="settings-pref-label" htmlFor="ai-order">
                  Ask first
                </label>
                <select
                  id="ai-order"
                  className="settings-pref-select"
                  value={status.provider_order}
                  disabled={orderBusy}
                  onChange={(e) => handleOrderChange(e.target.value)}
                >
                  {!ORDER_PRESETS.some((preset) => preset.value === status.provider_order) && (
                    <option value={status.provider_order}>Custom: {describeOrder(status.provider_order)}</option>
                  )}
                  {ORDER_PRESETS.map((preset) => (
                    <option key={preset.value} value={preset.value}>
                      {preset.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="settings-pref-row">
                <label className="settings-pref-label" htmlFor="ai-gemini-model">
                  Gemini model
                </label>
                <div className="settings-row-controls">
                  <input
                    id="ai-gemini-model"
                    type="text"
                    className="settings-input"
                    placeholder="e.g. gemini-3.6-flash"
                    value={geminiModel}
                    onChange={(e) => setGeminiModel(e.target.value)}
                    disabled={modelBusy}
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <button
                    type="button"
                    className="settings-save-btn"
                    onClick={handleModelSave}
                    disabled={modelBusy || !geminiModel.trim() || geminiModel.trim() === status.gemini.model}
                  >
                    {modelBusy ? "Saving..." : "Save model"}
                  </button>
                </div>
              </div>
            </>
          )}

          <h3 className="settings-section-title">Preferences</h3>
          <p className="settings-hint">
            How MJ talks back, and whether it keeps what you ask it to remember. Applies to the next
            message and the next voice session.
          </p>

          {prefsError && <div className="settings-error">{prefsError}</div>}

          {prefs &&
            (["reply_language", "reply_style", "voice_name", "wake_word"] as const).map((key) => (
              <div className="settings-pref-row" key={key}>
                <label className="settings-pref-label" htmlFor={`pref-${key}`}>
                  {PREFERENCE_LABELS[key]}
                </label>
                <select
                  id={`pref-${key}`}
                  className="settings-pref-select"
                  value={prefs.preferences[key]}
                  disabled={prefsBusy}
                  onChange={(e) => savePreference({ [key]: e.target.value })}
                >
                  {(prefs.options[key] || []).map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </div>
            ))}

          {prefs && (
            <>
              <div className="settings-pref-row">
                <label className="settings-pref-label" htmlFor="pref-memory">
                  Remember what I tell it
                </label>
                <input
                  id="pref-memory"
                  type="checkbox"
                  className="settings-pref-checkbox"
                  checked={prefs.preferences.memory_capture_enabled}
                  disabled={prefsBusy}
                  onChange={(e) => savePreference({ memory_capture_enabled: e.target.checked })}
                />
              </div>
              <div className="settings-pref-row">
                <label className="settings-pref-label" htmlFor="pref-proactive">
                  Point out things without being asked
                </label>
                <input
                  id="pref-proactive"
                  type="checkbox"
                  className="settings-pref-checkbox"
                  checked={prefs.preferences.proactive_enabled}
                  disabled={prefsBusy}
                  onChange={(e) => savePreference({ proactive_enabled: e.target.checked })}
                />
              </div>
              <div className="settings-pref-row">
                <label className="settings-pref-label" htmlFor="pref-wake">
                  Always listen for the wake phrase
                </label>
                <input
                  id="pref-wake"
                  type="checkbox"
                  className="settings-pref-checkbox"
                  checked={prefs.preferences.wake_word_enabled}
                  disabled={prefsBusy}
                  onChange={(e) => savePreference({ wake_word_enabled: e.target.checked })}
                />
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
