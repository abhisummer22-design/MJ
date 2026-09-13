import * as THREE from 'three';
import { ColorThemeId } from '../types';

// Fast 3D Simplex-like noise implementation for vertex displacement
const F3 = 1.0 / 3.0;
const G3 = 1.0 / 6.0;

const p = new Uint8Array(512);
const perm = new Uint8Array(512);
const permMod12 = new Uint8Array(512);

const grad3 = new Float32Array([
  1, 1, 0, -1, 1, 0, 1, -1, 0, -1, -1, 0,
  1, 0, 1, -1, 0, 1, 1, 0, -1, -1, 0, -1,
  0, 1, 1, 0, -1, 1, 0, 1, -1, 0, -1, -1
]);

// Initialize permutation table
(function seedNoise() {
  const source = [
    151,160,137,91,90,15,131,13,201,95,96,53,194,233,7,225,140,36,103,30,69,142,
    8,99,37,240,21,10,23,190,6,148,247,120,234,75,0,26,197,62,94,252,219,203,117,
    35,11,32,57,177,33,88,237,149,56,87,174,20,125,136,171,168,68,175,74,165,71,
    134,139,48,27,166,77,146,158,231,83,111,229,122,60,211,133,230,220,105,92,41,
    55,46,245,40,244,102,143,54,65,25,63,161,1,216,80,73,209,76,132,187,208,89,
    18,169,200,196,135,130,116,188,159,86,164,100,109,198,173,186,3,64,52,217,226,
    250,124,123,5,202,38,147,118,126,255,82,85,212,207,206,59,227,47,16,58,17,182,
    189,28,42,223,183,170,213,119,248,152,2,44,154,163,70,221,153,101,155,167,43,
    172,9,129,22,39,253,19,98,108,110,79,113,224,232,178,185,112,104,218,246,97,
    228,251,34,242,193,238,210,144,12,191,179,162,241,81,51,145,235,249,14,239,
    107,49,192,214,31,181,199,106,157,184,84,204,176,115,121,50,45,127,4,150,254,
    138,236,205,93,222,114,67,29,24,72,243,141,128,195,78,66,215,61,156,180
  ];
  for (let i = 0; i < 256; i++) {
    p[i] = source[i];
    perm[i] = p[i];
    perm[i + 256] = p[i];
    permMod12[i] = (p[i] % 12);
    permMod12[i + 256] = (p[i] % 12);
  }
})();

export function simplexNoise3D(xin: number, yin: number, zin: number): number {
  let n0 = 0, n1 = 0, n2 = 0, n3 = 0;
  const s = (xin + yin + zin) * F3;
  const i = Math.floor(xin + s);
  const j = Math.floor(yin + s);
  const k = Math.floor(zin + s);
  const t = (i + j + k) * G3;
  const X0 = i - t;
  const Y0 = j - t;
  const Z0 = k - t;
  const x0 = xin - X0;
  const y0 = yin - Y0;
  const z0 = zin - Z0;

  let i1 = 0, j1 = 0, k1 = 0;
  let i2 = 0, j2 = 0, k2 = 0;
  if (x0 >= y0) {
    if (y0 >= z0) { i1 = 1; j1 = 0; k1 = 0; i2 = 1; j2 = 1; k2 = 0; }
    else if (x0 >= z0) { i1 = 1; j1 = 0; k1 = 0; i2 = 1; j2 = 0; k2 = 1; }
    else { i1 = 0; j1 = 0; k1 = 1; i2 = 1; j2 = 0; k2 = 1; }
  } else {
    if (y0 < z0) { i1 = 0; j1 = 0; k1 = 1; i2 = 0; j2 = 1; k2 = 1; }
    else if (x0 < z0) { i1 = 0; j1 = 1; k1 = 0; i2 = 0; j2 = 1; k2 = 1; }
    else { i1 = 0; j1 = 1; k1 = 0; i2 = 1; j2 = 1; k2 = 0; }
  }

  const x1 = x0 - i1 + G3;
  const y1 = y0 - j1 + G3;
  const z1 = z0 - k1 + G3;
  const x2 = x0 - i2 + 2.0 * G3;
  const y2 = y0 - j2 + 2.0 * G3;
  const z2 = z0 - k2 + 2.0 * G3;
  const x3 = x0 - 1.0 + 3.0 * G3;
  const y3 = y0 - 1.0 + 3.0 * G3;
  const z3 = z0 - 1.0 + 3.0 * G3;

  const ii = i & 255;
  const jj = j & 255;
  const kk = k & 255;

  let t0 = 0.6 - x0 * x0 - y0 * y0 - z0 * z0;
  if (t0 > 0) {
    const gi0 = permMod12[ii + perm[jj + perm[kk]]] * 3;
    t0 *= t0;
    n0 = t0 * t0 * (grad3[gi0] * x0 + grad3[gi0 + 1] * y0 + grad3[gi0 + 2] * z0);
  }

  let t1 = 0.6 - x1 * x1 - y1 * y1 - z1 * z1;
  if (t1 > 0) {
    const gi1 = permMod12[ii + i1 + perm[jj + j1 + perm[kk + k1]]] * 3;
    t1 *= t1;
    n1 = t1 * t1 * (grad3[gi1] * x1 + grad3[gi1 + 1] * y1 + grad3[gi1 + 2] * z1);
  }

  let t2 = 0.6 - x2 * x2 - y2 * y2 - z2 * z2;
  if (t2 > 0) {
    const gi2 = permMod12[ii + i2 + perm[jj + j2 + perm[kk + k2]]] * 3;
    t2 *= t2;
    n2 = t2 * t2 * (grad3[gi2] * x2 + grad3[gi2 + 1] * y2 + grad3[gi2 + 2] * z2);
  }

  let t3 = 0.6 - x3 * x3 - y3 * y3 - z3 * z3;
  if (t3 > 0) {
    const gi3 = permMod12[ii + 1 + perm[jj + 1 + perm[kk + 1]]] * 3;
    t3 *= t3;
    n3 = t3 * t3 * (grad3[gi3] * x3 + grad3[gi3 + 1] * y3 + grad3[gi3 + 2] * z3);
  }

  return 32.0 * (n0 + n1 + n2 + n3);
}

/**
 * Generate uniformly distributed points on a sphere using Fibonacci distribution
 */
export function getSpherePoints(count: number, radius: number): Float32Array {
  const points = new Float32Array(count * 3);
  const phi = Math.PI * (Math.sqrt(5) - 1); // golden angle in radians

  for (let i = 0; i < count; i++) {
    const y = 1 - (i / (count - 1)) * 2; // y goes from 1 to -1
    const r = Math.sqrt(1 - y * y); // radius at y
    const theta = phi * i;

    const x = Math.cos(theta) * r;
    const z = Math.sin(theta) * r;

    points[i * 3] = x * radius;
    points[i * 3 + 1] = y * radius;
    points[i * 3 + 2] = z * radius;
  }

  return points;
}

/**
 * Generate Torus points for shape morphing
 */
export function getTorusPoints(count: number, R = 3.2, r = 1.2): Float32Array {
  const points = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    const u = Math.random() * Math.PI * 2;
    const v = Math.random() * Math.PI * 2;
    points[i * 3] = (R + r * Math.cos(v)) * Math.cos(u);
    points[i * 3 + 1] = (R + r * Math.cos(v)) * Math.sin(u);
    points[i * 3 + 2] = r * Math.sin(v);
  }
  return points;
}

/**
 * Generate Double Helix / Galaxy spiral points
 */
export function getSpiralPoints(count: number, radius = 3.5, height = 7): Float32Array {
  const points = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    const t = (i / count) * Math.PI * 8;
    const arm = i % 2 === 0 ? 0 : Math.PI;
    const r = ((i / count) * 0.7 + 0.3) * radius;
    points[i * 3] = Math.cos(t + arm) * r + (Math.random() - 0.5) * 0.4;
    points[i * 3 + 1] = ((i / count) - 0.5) * height + (Math.random() - 0.5) * 0.3;
    points[i * 3 + 2] = Math.sin(t + arm) * r + (Math.random() - 0.5) * 0.4;
  }
  return points;
}

/**
 * Generate Double DNA Helix points
 */
export function getHelixPoints(count: number, radius = 2.2, height = 7.5): Float32Array {
  const points = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    const strand = i % 2 === 0 ? 0 : Math.PI;
    const progress = (i / count);
    const angle = progress * Math.PI * 10 + strand;
    const y = (progress - 0.5) * height;
    
    // Some bridging particles in between
    const isBridge = (i % 7 === 0);
    const bridgeFactor = isBridge ? Math.random() : 1.0;

    points[i * 3] = Math.cos(angle) * radius * bridgeFactor;
    points[i * 3 + 1] = y;
    points[i * 3 + 2] = Math.sin(angle) * radius * bridgeFactor;
  }
  return points;
}

/**
 * Generate Cube boundary points
 */
export function getCubePoints(count: number, size = 4.2): Float32Array {
  const points = new Float32Array(count * 3);
  const half = size / 2;
  for (let i = 0; i < count; i++) {
    const face = Math.floor(Math.random() * 6);
    const u = (Math.random() - 0.5) * size;
    const v = (Math.random() - 0.5) * size;

    let x = 0, y = 0, z = 0;
    switch (face) {
      case 0: x = half; y = u; z = v; break;
      case 1: x = -half; y = u; z = v; break;
      case 2: y = half; x = u; z = v; break;
      case 3: y = -half; x = u; z = v; break;
      case 4: z = half; x = u; y = v; break;
      case 5: z = -half; x = u; y = v; break;
    }
    points[i * 3] = x;
    points[i * 3 + 1] = y;
    points[i * 3 + 2] = z;
  }
  return points;
}

/**
 * Creates soft circular particle texture with glowing core
 */
export function createGlowParticleTexture(): THREE.Texture {
  if (typeof document === 'undefined') {
    return new THREE.Texture();
  }
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (!ctx) return new THREE.Texture();

  const centerX = 64;
  const centerY = 64;

  const gradient = ctx.createRadialGradient(centerX, centerY, 0, centerX, centerY, 64);
  gradient.addColorStop(0, 'rgba(255, 255, 255, 1.0)');
  gradient.addColorStop(0.2, 'rgba(255, 255, 255, 0.85)');
  gradient.addColorStop(0.5, 'rgba(255, 255, 255, 0.35)');
  gradient.addColorStop(0.85, 'rgba(255, 255, 255, 0.08)');
  gradient.addColorStop(1, 'rgba(255, 255, 255, 0)');

  ctx.fillStyle = gradient;
  ctx.beginPath();
  ctx.arc(centerX, centerY, 64, 0, Math.PI * 2);
  ctx.fill();

  const texture = new THREE.CanvasTexture(canvas);
  texture.needsUpdate = true;
  return texture;
}

/**
 * Color Themes Palette Data
 */
export const COLOR_THEMES: Record<ColorThemeId, {
  name: string;
  colors: [string, string, string]; // Top, Mid, Bottom/Accent
  bgGlow: string;
}> = {
  orbital: {
    name: 'Orbital Cobalt',
    colors: ['#60a5fa', '#2563eb', '#ffffff'],
    bgGlow: 'rgba(59, 130, 246, 0.22)',
  },
  cyan: {
    name: 'Quantum Cyan',
    colors: ['#00f7ff', '#0077ff', '#ffffff'],
    bgGlow: 'rgba(0, 247, 255, 0.15)',
  },
  nebula: {
    name: 'Cosmic Nebula',
    colors: ['#ec4899', '#8b5cf6', '#38bdf8'],
    bgGlow: 'rgba(168, 85, 247, 0.18)',
  },
  solar: {
    name: 'Solar Flare',
    colors: ['#f59e0b', '#ef4444', '#fef08a'],
    bgGlow: 'rgba(245, 158, 11, 0.18)',
  },
  emerald: {
    name: 'Aurora Emerald',
    colors: ['#10b981', '#06b6d4', '#a7f3d0'],
    bgGlow: 'rgba(16, 185, 129, 0.18)',
  },
  cyberpunk: {
    name: 'Cyberpunk Neon',
    colors: ['#f43f5e', '#a855f7', '#06e6ff'],
    bgGlow: 'rgba(244, 63, 94, 0.2)',
  },
  opal: {
    name: 'Monochrome Opal',
    colors: ['#ffffff', '#cbd5e1', '#64748b'],
    bgGlow: 'rgba(255, 255, 255, 0.12)',
  },
  fire_ice: {
    name: 'Fire & Ice',
    colors: ['#ff4500', '#00bfff', '#fffafa'],
    bgGlow: 'rgba(255, 69, 0, 0.16)',
  },
  spectrum: {
    name: 'Holo Spectrum',
    colors: ['#ff007f', '#7928ca', '#00dfd8'],
    bgGlow: 'rgba(121, 40, 202, 0.22)',
  },
};

/**
 * Computes color attributes for vertex buffer based on spatial position and theme
 */
export function generateParticleColors(
  positions: Float32Array,
  count: number,
  themeId: ColorThemeId,
  radius: number
): Float32Array {
  const colors = new Float32Array(count * 3);
  const theme = COLOR_THEMES[themeId] || COLOR_THEMES.cyan;

  const c1 = new THREE.Color(theme.colors[0]);
  const c2 = new THREE.Color(theme.colors[1]);
  const c3 = new THREE.Color(theme.colors[2]);

  const tempColor = new THREE.Color();

  for (let i = 0; i < count; i++) {
    const x = positions[i * 3];
    const y = positions[i * 3 + 1];
    const z = positions[i * 3 + 2];

    const normY = (y / (radius || 1) + 1) * 0.5; // 0 to 1 along vertical axis
    const angle = (Math.atan2(z, x) / Math.PI + 1) * 0.5; // 0 to 1 around circle

    // Blend between top/bottom and radial angle
    if (normY > 0.5) {
      const factor = (normY - 0.5) * 2;
      tempColor.copy(c2).lerp(c1, factor);
    } else {
      const factor = normY * 2;
      tempColor.copy(c3).lerp(c2, factor);
    }

    // Add subtle accent variation based on radial angle
    if (Math.sin(angle * Math.PI * 4) > 0.7) {
      tempColor.lerp(c3, 0.25);
    }

    colors[i * 3] = tempColor.r;
    colors[i * 3 + 1] = tempColor.g;
    colors[i * 3 + 2] = tempColor.b;
  }

  return colors;
}
