import { useState, useRef, useEffect, useCallback, useMemo, type FC } from 'react';
import { ParticleSphereCanvas, ParticleSphereCanvasHandle } from './ParticleSphereCanvas';
import { ControlsPanel } from './ControlsPanel';
import { AudioReactor } from './AudioReactor';
import { ParticleConfig } from './types';
import { PRESETS } from './presets';
import { useOrbitalStore } from '../../state/orbitalStore';
import './simulator.css';

interface OrbitalSimulatorViewProps {
  onClose?: () => void;
}

export const OrbitalSimulatorView: FC<OrbitalSimulatorViewProps> = ({ onClose }) => {
  const canvasRef = useRef<ParticleSphereCanvasHandle>(null);
  const audioReactor = useMemo(() => new AudioReactor(), []);

  // Shared persistent store
  const committedConfig = useOrbitalStore((s) => s.config);
  const saveCommittedConfig = useOrbitalStore((s) => s.saveConfig);

  // Cleanup audio on unmount
  useEffect(() => {
    return () => {
      audioReactor.dispose();
    };
  }, [audioReactor]);

  // Working draft config initialized from committed store config
  const [config, setConfig] = useState<ParticleConfig>(() => ({ ...committedConfig }));

  const [isMicActive, setIsMicActive] = useState(false);
  const [isControlsVisible, setIsControlsVisible] = useState(true);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [toastMessage, setToastMessage] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToastMessage(msg);
    setTimeout(() => {
      setToastMessage((current) => (current === msg ? null : current));
    }, 2800);
  }, []);

  // Save / Commit configuration back to shared store and return to Dashboard
  const handleSave = useCallback(() => {
    const success = saveCommittedConfig(config);
    if (success) {
      showToast('Orbital configuration saved');
      if (onClose) {
        setTimeout(() => {
          onClose();
        }, 400);
      }
    } else {
      showToast('Unable to save Orbital configuration');
    }
  }, [config, saveCommittedConfig, showToast, onClose]);

  // Trigger Shockwave
  const handleTriggerShockwave = useCallback(() => {
    if (canvasRef.current) {
      canvasRef.current.triggerShockwave();
    }
  }, []);

  // Apply Preset
  const handleApplyPreset = useCallback((presetId: string) => {
    const preset = PRESETS.find((p) => p.id === presetId);
    if (!preset) return;
    setConfig((prev) => ({
      ...prev,
      ...preset.config,
    }));
    showToast(`Applied preset: ${preset.name}`);
  }, [showToast]);

  // Export Screenshot
  const handleExportImage = useCallback(() => {
    if (!canvasRef.current) return;
    const dataUrl = canvasRef.current.exportImage();
    if (dataUrl) {
      const link = document.createElement('a');
      link.download = `particle-sphere-${Date.now()}.png`;
      link.href = dataUrl;
      link.click();
      showToast('High-res snapshot exported!');
    }
  }, [showToast]);

  // Reset Camera View
  const handleResetView = useCallback(() => {
    if (canvasRef.current) {
      canvasRef.current.resetView();
      showToast('Camera orientation reset');
    }
  }, [showToast]);

  // Toggle Microphone Audio Reactivity
  const handleToggleMic = useCallback(async () => {
    if (audioReactor.isListening) {
      audioReactor.stopMicrophone();
      setIsMicActive(false);
      setConfig((p) => ({ ...p, audioReactive: false }));
      showToast('Audio input disabled');
    } else {
      const success = await audioReactor.startMicrophone();
      if (success) {
        setIsMicActive(true);
        setConfig((p) => ({ ...p, audioReactive: true }));
        showToast('Microphone reactive mode active!');
      } else {
        showToast('Microphone access denied or unavailable');
      }
    }
  }, [audioReactor, showToast]);

  // Toggle Fullscreen
  const handleToggleFullscreen = useCallback(() => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(() => {});
      setIsFullscreen(true);
    } else {
      document.exitFullscreen().catch(() => {});
      setIsFullscreen(false);
    }
  }, []);

  // Keyboard Shortcuts Handler
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Ignore when typing inside an input
      if (['INPUT', 'TEXTAREA'].includes((e.target as HTMLElement)?.tagName)) {
        return;
      }

      if (e.code === 'Space') {
        e.preventDefault();
        handleTriggerShockwave();
      } else if (e.key === 'h' || e.key === 'H') {
        setIsControlsVisible((prev) => !prev);
      } else if (e.key === 'f' || e.key === 'F') {
        handleToggleFullscreen();
      } else if (e.key === 'r' || e.key === 'R') {
        handleResetView();
      } else if (e.key === 'Escape' && onClose) {
        onClose();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [handleTriggerShockwave, handleToggleFullscreen, handleResetView, onClose]);

  return (
    <div
      id="app-root"
      data-testid="orbital-studio-view"
      className="orbital-studio-root"
    >
      {/* Controls Header, Sidebar & HUD */}
      <ControlsPanel
        config={config}
        onChange={setConfig}
        onApplyPreset={handleApplyPreset}
        onTriggerShockwave={handleTriggerShockwave}
        onExportImage={handleExportImage}
        onResetView={handleResetView}
        onSave={handleSave}
        onToggleMic={handleToggleMic}
        isMicActive={isMicActive}
        isControlsVisible={isControlsVisible}
        onToggleControlsVisible={() => setIsControlsVisible((p) => !p)}
        isFullscreen={isFullscreen}
        onToggleFullscreen={handleToggleFullscreen}
        onClose={onClose}
      />

      {/* Main Simulation Viewport */}
      <main style={{ flex: 1, position: 'relative', background: '#000000', display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
        <ParticleSphereCanvas
          ref={canvasRef}
          config={config}
          audioReactor={audioReactor}
        />
      </main>

      {/* Toast Notification Banner */}
      {toastMessage && (
        <div id="toast-notification" className="orbital-toast">
          <span className="orbital-pulse-dot" style={{ background: '#60a5fa' }} />
          <span>{toastMessage}</span>
        </div>
      )}
    </div>
  );
};

export default OrbitalSimulatorView;
