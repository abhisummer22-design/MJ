import { create } from 'zustand';
import { ParticleConfig } from '../components/simulator/types';

export const STORAGE_KEY = 'mj_orbital_config_v1';

export const DEFAULT_ORBITAL_CONFIG: ParticleConfig = {
  particleCount: 16000,
  particleSize: 0.044,
  radius: 3.0,
  noiseIntensity: 0.28,
  noiseSpeed: 0.7,
  rotationSpeed: 0.6,
  colorTheme: 'orbital',
  shapeMorph: 'sphere',
  interactionMode: 'repel',
  interactionStrength: 1.3,
  interactionRadius: 3.0,
  connectLines: false,
  maxDistance: 0.4,
  pulseSpeed: 0.9,
  audioReactive: false,
  glowIntensity: 1.1,
  bloom: true,
  backgroundStarfield: true,
};

export type PersistentOrbitalConfig = Pick<
  ParticleConfig,
  | 'particleCount'
  | 'particleSize'
  | 'radius'
  | 'noiseIntensity'
  | 'noiseSpeed'
  | 'rotationSpeed'
  | 'colorTheme'
  | 'shapeMorph'
  | 'interactionMode'
  | 'interactionStrength'
  | 'interactionRadius'
  | 'connectLines'
  | 'maxDistance'
  | 'pulseSpeed'
  | 'audioReactive'
  | 'glowIntensity'
  | 'bloom'
  | 'backgroundStarfield'
>;

export function loadSavedOrbitalConfig(): ParticleConfig {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      const saved = window.localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        return {
          ...DEFAULT_ORBITAL_CONFIG,
          ...parsed,
        };
      }
    }
  } catch (err) {
    console.warn('Failed to load orbital config from localStorage:', err);
  }
  return { ...DEFAULT_ORBITAL_CONFIG };
}

export function persistOrbitalConfig(config: ParticleConfig): boolean {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      const persistentData: PersistentOrbitalConfig = {
        particleCount: config.particleCount,
        particleSize: config.particleSize,
        radius: config.radius,
        noiseIntensity: config.noiseIntensity,
        noiseSpeed: config.noiseSpeed,
        rotationSpeed: config.rotationSpeed,
        colorTheme: config.colorTheme,
        shapeMorph: config.shapeMorph,
        interactionMode: config.interactionMode,
        interactionStrength: config.interactionStrength,
        interactionRadius: config.interactionRadius,
        connectLines: config.connectLines,
        maxDistance: config.maxDistance,
        pulseSpeed: config.pulseSpeed,
        audioReactive: config.audioReactive,
        glowIntensity: config.glowIntensity,
        bloom: config.bloom,
        backgroundStarfield: config.backgroundStarfield,
      };
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(persistentData));
      return true;
    }
  } catch (err) {
    console.warn('Failed to persist orbital config to localStorage:', err);
  }
  return false;
}

interface OrbitalStoreState {
  config: ParticleConfig;
  saveConfig: (newConfig: ParticleConfig) => boolean;
  setConfig: (newConfig: ParticleConfig) => void;
  resetConfig: () => void;
}

export const useOrbitalStore = create<OrbitalStoreState>((set) => ({
  config: loadSavedOrbitalConfig(),
  saveConfig: (newConfig: ParticleConfig) => {
    const success = persistOrbitalConfig(newConfig);
    if (success) {
      set({ config: { ...newConfig } });
    }
    return success;
  },
  setConfig: (newConfig: ParticleConfig) => {
    set({ config: { ...newConfig } });
  },
  resetConfig: () => {
    persistOrbitalConfig(DEFAULT_ORBITAL_CONFIG);
    set({ config: { ...DEFAULT_ORBITAL_CONFIG } });
  },
}));
