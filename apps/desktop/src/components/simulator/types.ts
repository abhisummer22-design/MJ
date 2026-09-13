export type ShapeMorph = 'sphere' | 'torus' | 'spiral' | 'helix' | 'cube';

export type InteractionMode = 'repel' | 'attract' | 'vortex' | 'none';

export type ColorThemeId = 
  | 'orbital'
  | 'cyan' 
  | 'nebula' 
  | 'solar' 
  | 'emerald' 
  | 'cyberpunk' 
  | 'opal' 
  | 'fire_ice' 
  | 'spectrum';

export interface ColorTheme {
  id: ColorThemeId;
  name: string;
  primary: string;
  secondary: string;
  accent: string;
  bgGrad: string;
}

export interface ParticleConfig {
  particleCount: number;
  particleSize: number;
  radius: number;
  noiseIntensity: number;
  noiseSpeed: number;
  rotationSpeed: number;
  colorTheme: ColorThemeId;
  shapeMorph: ShapeMorph;
  interactionMode: InteractionMode;
  interactionStrength: number;
  interactionRadius: number;
  connectLines: boolean;
  maxDistance: number;
  pulseSpeed: number;
  audioReactive: boolean;
  glowIntensity: number;
  bloom: boolean;
  backgroundStarfield: boolean;
}

export interface Preset {
  id: string;
  name: string;
  tagline: string;
  config: Partial<ParticleConfig>;
}
