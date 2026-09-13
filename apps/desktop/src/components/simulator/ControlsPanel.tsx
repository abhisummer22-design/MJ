import { useState, useEffect, type FC, type ReactNode } from 'react';
import {
  Sparkles,
  Sliders,
  Palette,
  Layers,
  Zap,
  Volume2,
  Camera,
  RotateCcw,
  Maximize2,
  Minimize2,
  PanelLeftClose,
  PanelLeftOpen,
  Activity,
  Flame,
  Globe,
  CircleDot,
  Dna,
  Box,
  Disc,
  Radio,
  Cpu,
  X,
  Save,
} from 'lucide-react';
import { ParticleConfig, ShapeMorph, ColorThemeId, InteractionMode } from './types';
import { PRESETS } from './presets';
import { COLOR_THEMES } from './utils/math';
import './simulator.css';

interface Props {
  config: ParticleConfig;
  onChange: (updater: (prev: ParticleConfig) => ParticleConfig) => void;
  onApplyPreset: (presetId: string) => void;
  onTriggerShockwave: () => void;
  onExportImage: () => void;
  onResetView: () => void;
  onSave?: () => void;
  onToggleMic: () => Promise<void>;
  isMicActive: boolean;
  isControlsVisible: boolean;
  onToggleControlsVisible: () => void;
  isFullscreen: boolean;
  onToggleFullscreen: () => void;
  onClose?: () => void;
}

export const ControlsPanel: FC<Props> = ({
  config,
  onChange,
  onApplyPreset,
  onTriggerShockwave,
  onExportImage,
  onResetView,
  onSave,
  onToggleMic,
  isMicActive,
  isControlsVisible,
  onToggleControlsVisible,
  isFullscreen,
  onToggleFullscreen,
  onClose,
}) => {
  const [activeNavTab, setActiveNavTab] = useState<'parameters' | 'formations' | 'physics' | 'palettes' | 'presets'>('parameters');
  const [uptimeSeconds, setUptimeSeconds] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => {
      setUptimeSeconds((s) => s + 1);
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const formatUptime = (sec: number) => {
    const h = Math.floor(sec / 3600).toString().padStart(2, '0');
    const m = Math.floor((sec % 3600) / 60).toString().padStart(2, '0');
    const s = (sec % 60).toString().padStart(2, '0');
    return `${h}:${m}:${s}`;
  };

  const shapes: { id: ShapeMorph; label: string; icon: ReactNode }[] = [
    { id: 'sphere', label: 'Sphere', icon: <Globe style={{ width: 14, height: 14 }} /> },
    { id: 'torus', label: 'Torus', icon: <Disc style={{ width: 14, height: 14 }} /> },
    { id: 'spiral', label: 'Spiral', icon: <CircleDot style={{ width: 14, height: 14 }} /> },
    { id: 'helix', label: 'Helix', icon: <Dna style={{ width: 14, height: 14 }} /> },
    { id: 'cube', label: 'Cube', icon: <Box style={{ width: 14, height: 14 }} /> },
  ];

  const interactions: { id: InteractionMode; label: string; icon: React.ReactNode }[] = [
    { id: 'repel', label: 'Repel', icon: <Zap style={{ width: 14, height: 14, color: '#60a5fa' }} /> },
    { id: 'attract', label: 'Attract', icon: <Activity style={{ width: 14, height: 14, color: '#818cf8' }} /> },
    { id: 'vortex', label: 'Vortex', icon: <Flame style={{ width: 14, height: 14, color: '#38bdf8' }} /> },
    { id: 'none', label: 'Off', icon: <span style={{ color: '#64748b', fontFamily: 'monospace', fontSize: 10 }}>OFF</span> },
  ];

  const colorThemesList = Object.entries(COLOR_THEMES) as [ColorThemeId, typeof COLOR_THEMES[ColorThemeId]][];

  return (
    <>
      {/* Top Header */}
      <header id="app-header" className="orbital-header">
        {/* Brand Logo & Title */}
        <div className="orbital-logo-group">
          <div className="orbital-logo-icon">
            <div className="orbital-logo-ring">
              <div className="orbital-logo-dot" />
            </div>
          </div>
          <div className="orbital-title-wrap">
            <span className="orbital-title">
              ORBITAL<span className="orbital-title-accent">.IO</span>
            </span>
            <span className="orbital-subtitle">3D Particle Simulator</span>
          </div>
        </div>

        {/* Center Navigation / Category Switcher */}
        <nav className="orbital-nav">
          {[
            { id: 'parameters', label: 'SIMULATOR', icon: <Sliders style={{ width: 12, height: 12 }} /> },
            { id: 'formations', label: 'FORMATIONS', icon: <Layers style={{ width: 12, height: 12 }} /> },
            { id: 'physics', label: 'PHYSICS', icon: <Zap style={{ width: 12, height: 12 }} /> },
            { id: 'palettes', label: 'PALETTES', icon: <Palette style={{ width: 12, height: 12 }} /> },
            { id: 'presets', label: 'PRESETS', icon: <Sparkles style={{ width: 12, height: 12 }} /> },
          ].map((tab) => {
            const isActive = activeNavTab === tab.id;
            return (
              <button
                key={tab.id}
                id={`nav-${tab.id}`}
                onClick={() => {
                  setActiveNavTab(tab.id as typeof activeNavTab);
                  if (!isControlsVisible) onToggleControlsVisible();
                }}
                className={`orbital-nav-btn ${isActive ? 'active' : ''}`}
              >
                {tab.icon}
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Right Telemetry & Quick Header Controls */}
        <div className="orbital-header-right">
          <div className="orbital-header-telemetry">
            <span className="orbital-telemetry-vsync">V-SYNC ENABLED</span>
            <span className="orbital-telemetry-latency">0.42ms Latency</span>
          </div>

          <div className="orbital-header-actions">
            <button
              id="btn-toggle-sidebar"
              onClick={onToggleControlsVisible}
              title={isControlsVisible ? 'Collapse Sidebar Panel' : 'Expand Sidebar Panel'}
              className={`orbital-icon-btn ${isControlsVisible ? 'active' : ''}`}
            >
              {isControlsVisible ? <PanelLeftClose style={{ width: 16, height: 16 }} /> : <PanelLeftOpen style={{ width: 16, height: 16 }} />}
            </button>

            <button
              id="btn-toggle-fullscreen"
              onClick={onToggleFullscreen}
              title={isFullscreen ? 'Exit Fullscreen (F)' : 'Fullscreen (F)'}
              className="orbital-icon-btn"
            >
              {isFullscreen ? <Minimize2 style={{ width: 16, height: 16 }} /> : <Maximize2 style={{ width: 16, height: 16 }} />}
            </button>

            {onClose && (
              <button
                id="btn-close-studio"
                onClick={onClose}
                title="Return to Assistant (Esc)"
                className="orbital-icon-btn orbital-close-btn"
              >
                <X style={{ width: 16, height: 16 }} />
              </button>
            )}

            <div className="orbital-gpu-avatar" title="WebGL2 Shader Engine">
              <Cpu style={{ width: 16, height: 16 }} />
            </div>
          </div>
        </div>
      </header>

      {/* Main Workstation Sidebar */}
      {isControlsVisible && (
        <aside id="controls-sidebar" className="orbital-sidebar">
          {/* SECTION 1: SYSTEM PARAMETERS */}
          {(activeNavTab === 'parameters' || activeNavTab === 'formations') && (
            <div>
              <h3 className="orbital-section-title">
                <span>System Parameters</span>
                <span className="orbital-section-badge">GLSL 3.0</span>
              </h3>

              <div className="orbital-control-stack">
                {/* Particle Density */}
                <div className="orbital-control-row">
                  <div className="orbital-control-label-wrap">
                    <label className="orbital-control-label" htmlFor="input-particle-density">PARTICLE DENSITY</label>
                    <span className="orbital-control-val">{config.particleCount.toLocaleString()}</span>
                  </div>
                  <input
                    id="input-particle-density"
                    type="range"
                    min={3000}
                    max={35000}
                    step={1000}
                    value={config.particleCount}
                    onChange={(e) => onChange((p) => ({ ...p, particleCount: parseInt(e.target.value, 10) }))}
                    className="orbital-range"
                  />
                  <div className="orbital-range-bounds">
                    <span>3,000</span>
                    <span>18,000</span>
                    <span>35,000</span>
                  </div>
                </div>

                {/* Sphere Radius */}
                <div className="orbital-control-row">
                  <div className="orbital-control-label-wrap">
                    <label className="orbital-control-label" htmlFor="input-sphere-radius">SPHERE RADIUS</label>
                    <span className="orbital-control-val">{config.radius.toFixed(1)}u</span>
                  </div>
                  <input
                    id="input-sphere-radius"
                    type="range"
                    min={1.8}
                    max={4.2}
                    step={0.1}
                    value={config.radius}
                    onChange={(e) => onChange((p) => ({ ...p, radius: parseFloat(e.target.value) }))}
                    className="orbital-range"
                  />
                </div>

                {/* Particle Point Size */}
                <div className="orbital-control-row">
                  <div className="orbital-control-label-wrap">
                    <label className="orbital-control-label" htmlFor="input-particle-size">POINT SIZE</label>
                    <span className="orbital-control-val">{(config.particleSize * 100).toFixed(1)}px</span>
                  </div>
                  <input
                    id="input-particle-size"
                    type="range"
                    min={0.015}
                    max={0.09}
                    step={0.005}
                    value={config.particleSize}
                    onChange={(e) => onChange((p) => ({ ...p, particleSize: parseFloat(e.target.value) }))}
                    className="orbital-range"
                  />
                </div>

                {/* Noise Amplitude */}
                <div className="orbital-control-row">
                  <div className="orbital-control-label-wrap">
                    <label className="orbital-control-label" htmlFor="input-noise-amplitude">NOISE AMPLITUDE</label>
                    <span className="orbital-control-val">{config.noiseIntensity.toFixed(2)}</span>
                  </div>
                  <input
                    id="input-noise-amplitude"
                    type="range"
                    min={0.0}
                    max={1.5}
                    step={0.05}
                    value={config.noiseIntensity}
                    onChange={(e) => onChange((p) => ({ ...p, noiseIntensity: parseFloat(e.target.value) }))}
                    className="orbital-range"
                  />
                </div>

                {/* Wave Speed */}
                <div className="orbital-control-row">
                  <div className="orbital-control-label-wrap">
                    <label className="orbital-control-label" htmlFor="input-wave-speed">WAVE EVOLUTION</label>
                    <span className="orbital-control-val">{config.noiseSpeed.toFixed(1)}x</span>
                  </div>
                  <input
                    id="input-wave-speed"
                    type="range"
                    min={0.1}
                    max={3.0}
                    step={0.1}
                    value={config.noiseSpeed}
                    onChange={(e) => onChange((p) => ({ ...p, noiseSpeed: parseFloat(e.target.value) }))}
                    className="orbital-range"
                  />
                </div>

                {/* Orbital Spin Speed */}
                <div className="orbital-control-row">
                  <div className="orbital-control-label-wrap">
                    <label className="orbital-control-label" htmlFor="input-spin-speed">ORBITAL SPIN</label>
                    <span className="orbital-control-val">{config.rotationSpeed.toFixed(1)}</span>
                  </div>
                  <input
                    id="input-spin-speed"
                    type="range"
                    min={0.0}
                    max={2.5}
                    step={0.1}
                    value={config.rotationSpeed}
                    onChange={(e) => onChange((p) => ({ ...p, rotationSpeed: parseFloat(e.target.value) }))}
                    className="orbital-range"
                  />
                </div>
              </div>
            </div>
          )}

          {/* SECTION 2: MORPH TARGET FORMATIONS */}
          {(activeNavTab === 'formations' || activeNavTab === 'parameters') && (
            <div>
              <h3 className="orbital-section-title">Morph Target Formations</h3>
              <div className="orbital-shape-grid">
                {shapes.map((s) => {
                  const isSelected = config.shapeMorph === s.id;
                  return (
                    <button
                      key={s.id}
                      id={`shape-${s.id}`}
                      onClick={() => onChange((p) => ({ ...p, shapeMorph: s.id }))}
                      className={`orbital-shape-btn ${isSelected ? 'active' : ''}`}
                    >
                      {s.icon}
                      <span>{s.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* SECTION 3: GLOBAL PHYSICS & INTERACTION */}
          {(activeNavTab === 'physics' || activeNavTab === 'parameters') && (
            <div>
              <h3 className="orbital-section-title">Global Physics</h3>
              <div className="orbital-control-stack">
                {/* Cursor Mode Selector */}
                <div className="orbital-card">
                  <div className="orbital-card-row">
                    <span>Cursor Vector Field</span>
                    <span className="orbital-control-val" style={{ textTransform: 'capitalize' }}>
                      {config.interactionMode}
                    </span>
                  </div>
                  <div className="orbital-mode-grid">
                    {interactions.map((mode) => (
                      <button
                        key={mode.id}
                        id={`mode-${mode.id}`}
                        onClick={() => onChange((p) => ({ ...p, interactionMode: mode.id }))}
                        className={`orbital-mode-btn ${config.interactionMode === mode.id ? 'active' : ''}`}
                      >
                        {mode.icon}
                        <span>{mode.label}</span>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Cursor Influence Radius */}
                <div className="orbital-card">
                  <div className="orbital-control-label-wrap">
                    <label className="orbital-control-label" htmlFor="input-interaction-radius">CURSOR INFLUENCE SIZE</label>
                    <span className="orbital-control-val">{config.interactionRadius.toFixed(1)}</span>
                  </div>
                  <input
                    id="input-interaction-radius"
                    type="range"
                    min={0}
                    max={6}
                    step={0.1}
                    value={config.interactionRadius}
                    onChange={(e) => onChange((p) => ({ ...p, interactionRadius: parseFloat(e.target.value) }))}
                    className="orbital-range"
                  />
                  <div className="orbital-range-bounds">
                    <span>0.0 (off)</span>
                    <span>3.0</span>
                    <span>6.0</span>
                  </div>
                </div>

                {/* Physics Toggle 1: Gravitational Starfield */}
                <div className="orbital-card">
                  <div className="orbital-card-row">
                    <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <Radio style={{ width: 14, height: 14, color: '#60a5fa' }} />
                      Gravitational Starfield
                    </span>
                    <button
                      id="toggle-gravitational-pull"
                      onClick={() => onChange((p) => ({ ...p, backgroundStarfield: !p.backgroundStarfield }))}
                      className={`orbital-switch ${config.backgroundStarfield ? 'active' : ''}`}
                      aria-label="Toggle Starfield"
                    >
                      <div className="orbital-switch-thumb" />
                    </button>
                  </div>
                </div>

                {/* Physics Toggle 2: Audio Reactivity */}
                <div className="orbital-card">
                  <div className="orbital-card-row">
                    <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <Volume2 style={{ width: 14, height: 14, color: '#60a5fa' }} />
                      Brownian Audio React
                    </span>
                    <button
                      id="toggle-brownian-motion"
                      onClick={onToggleMic}
                      className={`orbital-switch ${isMicActive ? 'active' : ''}`}
                      aria-label="Toggle Audio Reactivity"
                    >
                      <div className="orbital-switch-thumb" />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* SECTION 4: COLOR PALETTES */}
          {(activeNavTab === 'palettes' || activeNavTab === 'parameters') && (
            <div>
              <h3 className="orbital-section-title">Celestial Palettes</h3>
              <div className="orbital-palette-grid">
                {colorThemesList.map(([id, theme]) => {
                  const isSelected = config.colorTheme === id;
                  return (
                    <button
                      key={id}
                      id={`theme-${id}`}
                      onClick={() => onChange((p) => ({ ...p, colorTheme: id }))}
                      className={`orbital-palette-btn ${isSelected ? 'active' : ''}`}
                    >
                      <div className="orbital-swatches">
                        {theme.colors.map((c, i) => (
                          <span
                            key={i}
                            className="orbital-swatch"
                            style={{ backgroundColor: c }}
                          />
                        ))}
                      </div>
                      <span className="orbital-palette-name">{theme.name}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* SECTION 5: CURATED PRESETS */}
          {(activeNavTab === 'presets' || activeNavTab === 'parameters') && (
            <div>
              <h3 className="orbital-section-title">Curated Presets</h3>
              <div className="orbital-preset-list">
                {PRESETS.map((preset) => (
                  <button
                    key={preset.id}
                    id={`preset-${preset.id}`}
                    onClick={() => onApplyPreset(preset.id)}
                    className="orbital-preset-btn"
                  >
                    <div>
                      <div className="orbital-preset-title">{preset.name}</div>
                      <div className="orbital-preset-tagline">{preset.tagline}</div>
                    </div>
                    <span className="orbital-preset-pip" />
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* GPU Kernel Status Widget */}
          <div className="orbital-kernel-widget">
            <div className="orbital-kernel-header">
              <span>GPU KERNEL ACTIVE</span>
              <span className="orbital-pulse-dot" style={{ background: '#3b82f6' }} />
            </div>
            <div className="orbital-kernel-version">v3.4.12-stable</div>
            <div className="orbital-kernel-note">RENDER: WEBGL2 • SIMD HARMONIC</div>
          </div>
        </aside>
      )}

      {/* Floating Canvas Overlays (Resolution / Perspective badges) */}
      <div className="orbital-floating-badges">
        <div className="orbital-badge">Perspective: 3D Spherical</div>
        <div className="orbital-badge">Density: {config.particleCount.toLocaleString()} P</div>
        <div className="orbital-badge accent">Field: {config.interactionMode.toUpperCase()}</div>
      </div>

      {/* Floating Bottom Center Action Pill Bar */}
      <div className="orbital-action-bar">
        {onSave && (
          <button
            id="btn-save-orbital-config"
            data-testid="btn-save-orbital-config"
            onClick={onSave}
            className="orbital-action-btn save"
            title="Save & Apply to Dashboard"
          >
            <Save style={{ width: 14, height: 14 }} />
            <span>SAVE</span>
          </button>
        )}

        <button
          id="btn-capture-frame"
          onClick={onExportImage}
          className="orbital-action-btn primary"
        >
          <Camera style={{ width: 14, height: 14 }} />
          <span>CAPTURE FRAME</span>
        </button>

        <button
          id="btn-detonate-shockwave"
          onClick={onTriggerShockwave}
          className="orbital-action-btn secondary"
        >
          <Zap style={{ width: 14, height: 14, color: '#60a5fa' }} />
          <span>DETONATE WAVE</span>
        </button>

        <button
          id="btn-reset-orientation"
          onClick={onResetView}
          title="Reset Camera (R)"
          className="orbital-action-icon-btn"
        >
          <RotateCcw style={{ width: 14, height: 14 }} />
        </button>
      </div>

      {/* Technical Status Footer Bar */}
      <footer id="app-footer" className="orbital-footer">
        <div className="orbital-footer-group">
          <span className="orbital-status-indicator">
            <span className="orbital-pulse-dot" />
            STATUS: OPERATIONAL
          </span>
          <span>NODE_ID: 0X92FF1A</span>
          <span>UPTIME: {formatUptime(uptimeSeconds)}</span>
        </div>
        <div className="orbital-footer-group">
          <span>MEM: 1.2GB / 8GB</span>
          <span>TEMP: 42°C</span>
          <span style={{ color: '#94a3b8' }}>API: v2.4</span>
        </div>
      </footer>
    </>
  );
};
