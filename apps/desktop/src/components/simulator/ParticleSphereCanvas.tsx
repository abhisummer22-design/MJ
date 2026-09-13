import { useEffect, useRef, useImperativeHandle, forwardRef } from 'react';
import * as THREE from 'three';
import { ParticleConfig } from './types';
import {
  simplexNoise3D,
  getSpherePoints,
  getTorusPoints,
  getSpiralPoints,
  getHelixPoints,
  getCubePoints,
  createGlowParticleTexture,
  generateParticleColors,
  COLOR_THEMES,
} from './utils/math';
import { AudioReactor } from './AudioReactor';

export interface ParticleSphereCanvasHandle {
  triggerShockwave: () => void;
  exportImage: () => string | null;
  resetView: () => void;
}

interface Props {
  config: ParticleConfig;
  audioReactor: AudioReactor;
}

export const ParticleSphereCanvas = forwardRef<ParticleSphereCanvasHandle, Props>(
  ({ config, audioReactor }, ref) => {
    const containerRef = useRef<HTMLDivElement>(null);
    const canvasRef = useRef<HTMLCanvasElement>(null);

    // Live config mirror: the animation loop is created once, so it reads
    // settings through this ref instead of a stale closure value.
    const configRef = useRef(config);
    configRef.current = config;

    // Three.js instances ref
    const sceneRef = useRef<THREE.Scene | null>(null);
    const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
    const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
    const particlesRef = useRef<THREE.Points | null>(null);
    const geometryRef = useRef<THREE.BufferGeometry | null>(null);
    const starfieldRef = useRef<THREE.Points | null>(null);
    const particleTextureRef = useRef<THREE.Texture | null>(null);
    const starGeometryRef = useRef<THREE.BufferGeometry | null>(null);
    const starMaterialRef = useRef<THREE.PointsMaterial | null>(null);

    // Physics & buffers
    const basePositionsRef = useRef<Float32Array | null>(null);
    const startPositionsRef = useRef<Float32Array | null>(null);
    const targetPositionsRef = useRef<Float32Array | null>(null);
    const velocitiesRef = useRef<Float32Array | null>(null);
    const morphProgressRef = useRef<number>(1.0);

    // Interaction & Animation state
    const pointerRef = useRef<{
      x: number;
      y: number;
      isDown: boolean;
      lastX: number;
      lastY: number;
      worldPos: THREE.Vector3;
      hasMoved: boolean;
    }>({
      x: 0,
      y: 0,
      isDown: false,
      lastX: 0,
      lastY: 0,
      worldPos: new THREE.Vector3(0, 0, 0),
      hasMoved: false,
    });

    const rotationStateRef = useRef({
      x: 0,
      y: 0,
      targetX: 0,
      targetY: 0,
      autoRotateY: 0,
    });

    const shockwaveRef = useRef<{
      active: boolean;
      origin: THREE.Vector3;
      radius: number;
      maxRadius: number;
      speed: number;
      strength: number;
    }>({
      active: false,
      origin: new THREE.Vector3(0, 0, 0),
      radius: 0,
      maxRadius: 10,
      speed: 12,
      strength: 3.5,
    });

    const cameraDistanceRef = useRef<number>(7.5);
    const targetCameraDistRef = useRef<number>(7.5);

    // Helper to generate points for a given shape
    const generateShapePoints = (shape: string, count: number, radius: number): Float32Array => {
      switch (shape) {
        case 'torus':
          return getTorusPoints(count, radius * 1.1, radius * 0.45);
        case 'spiral':
          return getSpiralPoints(count, radius * 1.15, radius * 2.2);
        case 'helix':
          return getHelixPoints(count, radius * 0.85, radius * 2.5);
        case 'cube':
          return getCubePoints(count, radius * 1.5);
        case 'sphere':
        default:
          return getSpherePoints(count, radius);
      }
    };

    // Imperative Handles
    useImperativeHandle(ref, () => ({
      triggerShockwave: () => {
        shockwaveRef.current.active = true;
        shockwaveRef.current.radius = 0;
        shockwaveRef.current.origin.set(0, 0, 0);

        // Apply impulse to all particles
        if (velocitiesRef.current && basePositionsRef.current) {
          const count = configRef.current.particleCount;
          for (let i = 0; i < count; i++) {
            const i3 = i * 3;
            const x = basePositionsRef.current[i3];
            const y = basePositionsRef.current[i3 + 1];
            const z = basePositionsRef.current[i3 + 2];
            const len = Math.sqrt(x * x + y * y + z * z) || 1;

            const force = (Math.random() * 0.4 + 0.8) * 4.5;
            velocitiesRef.current[i3] += (x / len) * force;
            velocitiesRef.current[i3 + 1] += (y / len) * force;
            velocitiesRef.current[i3 + 2] += (z / len) * force;
          }
        }
      },
      exportImage: () => {
        if (!rendererRef.current || !sceneRef.current || !cameraRef.current) return null;
        try {
          rendererRef.current.render(sceneRef.current, cameraRef.current);
          return rendererRef.current.domElement.toDataURL('image/png');
        } catch {
          return null;
        }
      },
      resetView: () => {
        rotationStateRef.current.targetX = 0;
        rotationStateRef.current.targetY = 0;
        targetCameraDistRef.current = 7.5;
      },
    }));

    // Initialize or re-create particles when count changes
    useEffect(() => {
      const count = config.particleCount;
      const radius = config.radius;

      const basePos = generateShapePoints(config.shapeMorph, count, radius);
      basePositionsRef.current = new Float32Array(basePos);
      startPositionsRef.current = new Float32Array(basePos);
      targetPositionsRef.current = new Float32Array(basePos);
      velocitiesRef.current = new Float32Array(count * 3);

      const positions = new Float32Array(basePos);
      const colors = generateParticleColors(positions, count, config.colorTheme, radius);

      if (geometryRef.current) {
        geometryRef.current.dispose();
      }

      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
      geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
      geometryRef.current = geometry;

      if (particlesRef.current) {
        particlesRef.current.geometry = geometry;
      }
    }, [config.particleCount]);

    // Handle shape morph change
    useEffect(() => {
      if (!basePositionsRef.current) return;
      const count = config.particleCount;
      const radius = config.radius;
      if (!startPositionsRef.current || startPositionsRef.current.length !== count * 3) {
        startPositionsRef.current = new Float32Array(count * 3);
      }
      startPositionsRef.current.set(basePositionsRef.current);
      const newTarget = generateShapePoints(config.shapeMorph, count, radius);
      targetPositionsRef.current = new Float32Array(newTarget);
      morphProgressRef.current = 0.0;
    }, [config.shapeMorph, config.radius]);

    // Handle color theme updates
    useEffect(() => {
      if (!geometryRef.current || !basePositionsRef.current) return;
      const colors = generateParticleColors(
        targetPositionsRef.current ?? basePositionsRef.current,
        config.particleCount,
        config.colorTheme,
        config.radius
      );
      geometryRef.current.setAttribute('color', new THREE.BufferAttribute(colors, 3));
      geometryRef.current.attributes.color.needsUpdate = true;
    }, [config.colorTheme, config.radius, config.particleCount]);

    // Handle particle size & glow updates
    useEffect(() => {
      if (particlesRef.current && particlesRef.current.material) {
        const mat = particlesRef.current.material as THREE.PointsMaterial;
        mat.size = config.particleSize * (typeof window !== 'undefined' && window.devicePixelRatio > 1 ? 1.2 : 1.0);
        mat.opacity = Math.min(1.0, 0.85 * config.glowIntensity);
        mat.needsUpdate = true;
      }
    }, [config.particleSize, config.glowIntensity]);

    // Main Three.js Lifecycle
    useEffect(() => {
      if (!containerRef.current || !canvasRef.current) return;

      const container = containerRef.current;
      const canvas = canvasRef.current;
      const width = Math.max(1, container.clientWidth || 800);
      const height = Math.max(1, container.clientHeight || 600);

      // 1. Scene
      const scene = new THREE.Scene();
      sceneRef.current = scene;

      // 2. Camera
      const camera = new THREE.PerspectiveCamera(50, width / height, 0.1, 1000);
      camera.position.set(0, 0, cameraDistanceRef.current);
      cameraRef.current = camera;

      // 3. Renderer with safe WebGL fallback check
      let renderer: THREE.WebGLRenderer;
      try {
        renderer = new THREE.WebGLRenderer({
          canvas,
          antialias: true,
          alpha: true,
          preserveDrawingBuffer: true,
          powerPreference: 'high-performance',
        });
      } catch {
        // Degrade gracefully if WebGL context is unavailable (e.g. headless jsdom)
        return;
      }

      renderer.setSize(width, height);
      renderer.setPixelRatio(Math.min(typeof window !== 'undefined' ? window.devicePixelRatio : 1, 2));
      renderer.setClearColor(0x000000, 0);
      rendererRef.current = renderer;

      // 4. Glow Particle Material
      const particleTexture = createGlowParticleTexture();
      particleTextureRef.current = particleTexture;
      const particleMaterial = new THREE.PointsMaterial({
        size: config.particleSize,
        map: particleTexture,
        transparent: true,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
        vertexColors: true,
        opacity: 0.9,
      });

      // 5. Initial Geometry
      const count = config.particleCount;
      const basePos = generateShapePoints(config.shapeMorph, count, config.radius);
      basePositionsRef.current = new Float32Array(basePos);
      startPositionsRef.current = new Float32Array(basePos);
      targetPositionsRef.current = new Float32Array(basePos);
      velocitiesRef.current = new Float32Array(count * 3);

      const positions = new Float32Array(basePos);
      const colors = generateParticleColors(positions, count, config.colorTheme, config.radius);

      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
      geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
      geometryRef.current = geometry;

      const particleSystem = new THREE.Points(geometry, particleMaterial);
      scene.add(particleSystem);
      particlesRef.current = particleSystem;

      // 6. Background Starfield
      const starCount = 1200;
      const starGeometry = new THREE.BufferGeometry();
      const starPositions = new Float32Array(starCount * 3);
      for (let i = 0; i < starCount; i++) {
        const r = 25 + Math.random() * 45;
        const theta = Math.random() * Math.PI * 2;
        const phi = Math.acos(Math.random() * 2 - 1);
        starPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
        starPositions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
        starPositions[i * 3 + 2] = r * Math.cos(phi);
      }
      starGeometry.setAttribute('position', new THREE.BufferAttribute(starPositions, 3));
      starGeometryRef.current = starGeometry;

      const starMaterial = new THREE.PointsMaterial({
        size: 0.04,
        color: 0x93c5fd,
        transparent: true,
        opacity: 0.45,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      starMaterialRef.current = starMaterial;

      const starfield = new THREE.Points(starGeometry, starMaterial);
      scene.add(starfield);
      starfieldRef.current = starfield;

      // 7. Raycaster & Plane for mouse world position projection
      const raycaster = new THREE.Raycaster();
      const plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
      const planeIntersect = new THREE.Vector3();

      // 8. Event Listeners
      const handlePointerDown = (e: PointerEvent) => {
        pointerRef.current.isDown = true;
        pointerRef.current.lastX = e.clientX;
        pointerRef.current.lastY = e.clientY;
      };

      const handlePointerMove = (e: PointerEvent) => {
        const rect = canvas.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) return;
        const normX = ((e.clientX - rect.left) / rect.width) * 2 - 1;
        const normY = -((e.clientY - rect.top) / rect.height) * 2 + 1;

        pointerRef.current.x = normX;
        pointerRef.current.y = normY;
        pointerRef.current.hasMoved = true;

        if (pointerRef.current.isDown) {
          const deltaX = e.clientX - pointerRef.current.lastX;
          const deltaY = e.clientY - pointerRef.current.lastY;

          rotationStateRef.current.targetY += deltaX * 0.006;
          rotationStateRef.current.targetX += deltaY * 0.006;

          // Clamp vertical tilt
          rotationStateRef.current.targetX = Math.max(
            -Math.PI / 2.2,
            Math.min(Math.PI / 2.2, rotationStateRef.current.targetX)
          );

          pointerRef.current.lastX = e.clientX;
          pointerRef.current.lastY = e.clientY;
        }

        // Project mouse to 3D world plane
        raycaster.setFromCamera(new THREE.Vector2(normX, normY), camera);
        raycaster.ray.intersectPlane(plane, planeIntersect);
        pointerRef.current.worldPos.copy(planeIntersect);
      };

      const handlePointerUp = () => {
        pointerRef.current.isDown = false;
      };

      const handlePointerLeave = () => {
        pointerRef.current.isDown = false;
        pointerRef.current.hasMoved = false;
      };

      const handleWheel = (e: WheelEvent) => {
        e.preventDefault();
        targetCameraDistRef.current += e.deltaY * 0.005;
        targetCameraDistRef.current = Math.max(3.0, Math.min(18.0, targetCameraDistRef.current));
      };

      canvas.addEventListener('pointerdown', handlePointerDown);
      window.addEventListener('pointermove', handlePointerMove);
      window.addEventListener('pointerup', handlePointerUp);
      canvas.addEventListener('pointerleave', handlePointerLeave);
      canvas.addEventListener('wheel', handleWheel, { passive: false });

      // 9. Resize Observer
      const resizeObserver = new ResizeObserver((entries) => {
        for (const entry of entries) {
          const { width: newW, height: newH } = entry.contentRect;
          if (newW > 0 && newH > 0) {
            camera.aspect = newW / newH;
            camera.updateProjectionMatrix();
            renderer.setSize(newW, newH);
          }
        }
      });
      resizeObserver.observe(container);

      // 10. Animation Loop
      let animationFrameId: number;
      const clock = new THREE.Clock();

      const animate = () => {
        animationFrameId = requestAnimationFrame(animate);

        const cfg = configRef.current;
        const delta = clock.getDelta();
        const elapsedTime = clock.getElapsedTime();

        // Audio reactivity analysis
        const audio = audioReactor.getAudioData(elapsedTime);
        const audioBoost = cfg.audioReactive ? audio.bass * 1.5 : 0;
        const audioMidBoost = cfg.audioReactive ? audio.mid * 1.2 : 0;

        // Smooth camera distance zoom
        cameraDistanceRef.current += (targetCameraDistRef.current - cameraDistanceRef.current) * 0.1;
        camera.position.z = cameraDistanceRef.current;

        // Smooth rotation damping
        rotationStateRef.current.x += (rotationStateRef.current.targetX - rotationStateRef.current.x) * 0.08;
        rotationStateRef.current.y += (rotationStateRef.current.targetY - rotationStateRef.current.y) * 0.08;

        // Auto rotation
        rotationStateRef.current.autoRotateY += cfg.rotationSpeed * delta * 0.5;

        // Update starfield visibility & slow orbit
        if (starfieldRef.current) {
          starfieldRef.current.visible = cfg.backgroundStarfield;
          starfieldRef.current.rotation.y = elapsedTime * 0.02;
          starfieldRef.current.rotation.x = Math.sin(elapsedTime * 0.01) * 0.1;
        }

        // Particle Physics & Noise computation
        if (
          geometryRef.current &&
          basePositionsRef.current &&
          targetPositionsRef.current &&
          velocitiesRef.current &&
          particlesRef.current
        ) {
          const posAttr = geometryRef.current.attributes.position as THREE.BufferAttribute;
          const posArray = posAttr.array as Float32Array;
          const baseArray = basePositionsRef.current;
          const targetArray = targetPositionsRef.current;
          const velArray = velocitiesRef.current;
          const currentCount = cfg.particleCount;

          // Morph progress transition interpolation
          if (morphProgressRef.current < 1.0) {
            morphProgressRef.current = Math.min(1.0, morphProgressRef.current + delta * 2.2);
            const t = morphProgressRef.current;
            const easeT = t * t * (3 - 2 * t); // smoothstep
            const startArray = startPositionsRef.current ?? baseArray;
            for (let i = 0; i < currentCount * 3; i++) {
              baseArray[i] = THREE.MathUtils.lerp(startArray[i], targetArray[i], easeT);
            }
            if (morphProgressRef.current >= 1.0) {
              baseArray.set(targetArray);
            }
          }

          // Shockwave update
          if (shockwaveRef.current.active) {
            shockwaveRef.current.radius += shockwaveRef.current.speed * delta;
            if (shockwaveRef.current.radius > shockwaveRef.current.maxRadius) {
              shockwaveRef.current.active = false;
            }
          }

          const noiseTime = elapsedTime * cfg.noiseSpeed;
          const pulse = 1.0 + Math.sin(elapsedTime * cfg.pulseSpeed * 2.0) * 0.05 + audioBoost * 0.25;
          const mousePos = pointerRef.current.worldPos;
          const hasMouse = pointerRef.current.hasMoved && !pointerRef.current.isDown;
          const mode = cfg.interactionMode;
          const strength = cfg.interactionStrength;

          for (let i = 0; i < currentCount; i++) {
            const i3 = i * 3;
            const bx = baseArray[i3];
            const by = baseArray[i3 + 1];
            const bz = baseArray[i3 + 2];

            // 1. Noise displacement
            const noise =
              simplexNoise3D(
                bx * 0.5 + noiseTime * 0.2,
                by * 0.5 + noiseTime * 0.2,
                bz * 0.5 + noiseTime * 0.2
              ) * (cfg.noiseIntensity + audioMidBoost * 0.5);

            // Compute ideal resting position with noise & harmonic pulse
            const restRadiusFactor = pulse + noise;
            const idealX = bx * restRadiusFactor;
            const idealY = by * restRadiusFactor;
            const idealZ = bz * restRadiusFactor;

            // 2. Interactive physics (Mouse Repel / Attract / Vortex)
            if (hasMouse && mode !== 'none') {
              const dx = posArray[i3] - mousePos.x;
              const dy = posArray[i3 + 1] - mousePos.y;
              const dz = posArray[i3 + 2] - mousePos.z;
              const distSq = dx * dx + dy * dy + dz * dz;
              const dist = Math.sqrt(distSq);

              const interactRadius = cfg.interactionRadius;
              if (dist < interactRadius && dist > 0.01) {
                const force = (1 - dist / interactRadius) * strength * 0.45;
                if (mode === 'repel') {
                  velArray[i3] += (dx / dist) * force;
                  velArray[i3 + 1] += (dy / dist) * force;
                  velArray[i3 + 2] += (dz / dist) * force;
                } else if (mode === 'attract') {
                  velArray[i3] -= (dx / dist) * force;
                  velArray[i3 + 1] -= (dy / dist) * force;
                  velArray[i3 + 2] -= (dz / dist) * force;
                } else if (mode === 'vortex') {
                  // Perpendicular cyclone vector
                  velArray[i3] += -dy * force * 1.5;
                  velArray[i3 + 1] += dx * force * 1.5;
                  velArray[i3 + 2] += Math.sin(elapsedTime * 4) * force * 0.5;
                }
              }
            }

            // 3. Shockwave force
            if (shockwaveRef.current.active) {
              const swDist = Math.sqrt(
                posArray[i3] * posArray[i3] +
                posArray[i3 + 1] * posArray[i3 + 1] +
                posArray[i3 + 2] * posArray[i3 + 2]
              );
              const diff = Math.abs(swDist - shockwaveRef.current.radius);
              if (diff < 1.0) {
                const swForce = (1.0 - diff) * shockwaveRef.current.strength * 0.6;
                const len = swDist || 1;
                velArray[i3] += (posArray[i3] / len) * swForce;
                velArray[i3 + 1] += (posArray[i3 + 1] / len) * swForce;
                velArray[i3 + 2] += (posArray[i3 + 2] / len) * swForce;
              }
            }

            // 4. Spring return force towards ideal position
            const springK = 0.08;
            const damping = 0.88;

            velArray[i3] += (idealX - posArray[i3]) * springK;
            velArray[i3 + 1] += (idealY - posArray[i3 + 1]) * springK;
            velArray[i3 + 2] += (idealZ - posArray[i3 + 2]) * springK;

            velArray[i3] *= damping;
            velArray[i3 + 1] *= damping;
            velArray[i3 + 2] *= damping;

            posArray[i3] += velArray[i3];
            posArray[i3 + 1] += velArray[i3 + 1];
            posArray[i3 + 2] += velArray[i3 + 2];
          }

          posAttr.needsUpdate = true;

          // Apply rotation matrix
          particlesRef.current.rotation.x = rotationStateRef.current.x;
          particlesRef.current.rotation.y =
            rotationStateRef.current.y + rotationStateRef.current.autoRotateY;
        }

        renderer.render(scene, camera);
      };

      animate();

      // Complete Resource Cleanup on Unmount
      return () => {
        cancelAnimationFrame(animationFrameId);
        resizeObserver.disconnect();
        canvas.removeEventListener('pointerdown', handlePointerDown);
        window.removeEventListener('pointermove', handlePointerMove);
        window.removeEventListener('pointerup', handlePointerUp);
        canvas.removeEventListener('pointerleave', handlePointerLeave);
        canvas.removeEventListener('wheel', handleWheel);

        // Explicit GPU disposals
        if (geometryRef.current) {
          geometryRef.current.dispose();
          geometryRef.current = null;
        }
        if (particlesRef.current) {
          if (particlesRef.current.material) {
            (particlesRef.current.material as THREE.Material).dispose();
          }
          scene.remove(particlesRef.current);
          particlesRef.current = null;
        }
        if (starGeometryRef.current) {
          starGeometryRef.current.dispose();
          starGeometryRef.current = null;
        }
        if (starMaterialRef.current) {
          starMaterialRef.current.dispose();
          starMaterialRef.current = null;
        }
        if (starfieldRef.current) {
          scene.remove(starfieldRef.current);
          starfieldRef.current = null;
        }
        if (particleTextureRef.current) {
          particleTextureRef.current.dispose();
          particleTextureRef.current = null;
        }
        if (rendererRef.current) {
          rendererRef.current.dispose();
          rendererRef.current = null;
        }
      };
    }, []);

    const currentTheme = COLOR_THEMES[config.colorTheme] || COLOR_THEMES.cyan;

    return (
      <div
        ref={containerRef}
        className="relative w-full h-full overflow-hidden flex items-center justify-center simulator-viewport"
        style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden' }}
      >
        {/* Subtle radial ambient atmosphere behind particle sphere */}
        <div
          className="absolute inset-0 pointer-events-none transition-all duration-700"
          style={{
            position: 'absolute',
            inset: 0,
            pointerEvents: 'none',
            background: `radial-gradient(circle at 50% 50%, ${currentTheme.bgGlow} 0%, rgba(3, 7, 18, 0.4) 45%, rgba(0, 0, 0, 0.95) 100%)`,
          }}
        />

        <canvas
          ref={canvasRef}
          data-testid="orbital-simulator-canvas"
          className="relative z-10 w-full h-full block cursor-grab active:cursor-grabbing outline-none"
          style={{ position: 'relative', zIndex: 10, width: '100%', height: '100%', display: 'block', outline: 'none' }}
        />
      </div>
    );
  }
);

ParticleSphereCanvas.displayName = 'ParticleSphereCanvas';
