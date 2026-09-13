import React, { useEffect, useRef } from "react";
import * as THREE from "three";
import { ACTIVITY_PROFILES, lerpProfile, type ActivityProfile, type MJActivity } from "./activityProfiles";
import { createGlowTexture, getSpherePoints, simplexNoise3D, writeParticleColors } from "./sphereMath";
import { useOrbitalStore } from "../../state/orbitalStore";
import type { ParticleConfig } from "../simulator/types";
import {
  getTorusPoints,
  getSpiralPoints,
  getHelixPoints,
  getCubePoints,
  COLOR_THEMES,
} from "../simulator/utils/math";

/**
 * The particle sphere that shows what MJ is doing.
 *
 * Consumes the shared OrbitalConfig from useOrbitalStore so user-selected
 * formations (Sphere, Torus, Spiral, Helix, Cube), celestial palettes,
 * radius, noise, spin, physics mode, and starfield are seamlessly reflected
 * in the ambient Assistant Dashboard in real time without page reload.
 */

const CAMERA_DISTANCE = 9;
export const PARTICLE_COUNT = 6000;
const TRANSITION_SECONDS = 0.9;

interface Props {
  activity: MJActivity;
  /** Set false to tear the renderer down entirely (panel closed). */
  active?: boolean;
  /** Optional override or directly passed orbital config from store */
  config?: ParticleConfig;
}

function generateFormationPoints(shape: string, count: number, radius: number): Float32Array {
  switch (shape) {
    case "torus":
      return getTorusPoints(count, radius * 1.1, radius * 0.45);
    case "spiral":
      return getSpiralPoints(count, radius * 1.15, radius * 2.2);
    case "helix":
      return getHelixPoints(count, radius * 0.85, radius * 2.5);
    case "cube":
      return getCubePoints(count, radius * 1.5);
    case "sphere":
    default:
      return getSpherePoints(count, radius);
  }
}

export const ParticleSphere: React.FC<Props> = ({ activity, active = true, config: propConfig }) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const storeConfig = useOrbitalStore((s) => s.config);
  const orbitalConfig = propConfig ?? storeConfig;
  const orbitalConfigRef = useRef(orbitalConfig);
  orbitalConfigRef.current = orbitalConfig;

  // The animation loop is created once, so it reads the current activity through a ref
  // rather than closing over a value that would be stale a moment later.
  const activityRef = useRef<MJActivity>(activity);
  const previousActivityRef = useRef<MJActivity>(activity);
  const transitionRef = useRef(1);

  useEffect(() => {
    if (activityRef.current !== activity) {
      previousActivityRef.current = activityRef.current;
      activityRef.current = activity;
      transitionRef.current = 0;
    }
  }, [activity]);

  useEffect(() => {
    if (!active) return;

    const container = containerRef.current;
    if (!container) return;

    // A canvas per mount, created here rather than rendered by React.
    const canvas = document.createElement("canvas");
    canvas.className = "sphere-canvas";
    canvas.setAttribute("data-testid", "dashboard-orb-canvas");
    canvas.setAttribute("data-interactive", "true");
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", "Interactive 3D Assistant Orb. Drag to rotate.");
    container.appendChild(canvas);

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
    } catch {
      // No WebGL (software rendering, remote session, locked-down GPU). The dashboard's
      // text readouts still carry the state, so degrade to nothing rather than crash.
      canvas.remove();
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(container.clientWidth, container.clientHeight, false);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      60,
      container.clientWidth / Math.max(1, container.clientHeight),
      0.1,
      100,
    );
    camera.position.z = CAMERA_DISTANCE;

    const orbital = orbitalConfigRef.current;
    let activeShape = orbital.shapeMorph;
    let activeRadius = orbital.radius ?? 3.0;
    let activeThemeId = orbital.colorTheme;

    const initialPoints = generateFormationPoints(activeShape, PARTICLE_COUNT, activeRadius);
    const startPositions = new Float32Array(initialPoints);
    const basePositions = new Float32Array(initialPoints);
    const targetPositions = new Float32Array(initialPoints);
    const positions = new Float32Array(basePositions);
    const velocities = new Float32Array(PARTICLE_COUNT * 3);
    const colors = new Float32Array(PARTICLE_COUNT * 3);
    const targetColors = new Float32Array(PARTICLE_COUNT * 3);

    const themeData = COLOR_THEMES[orbital.colorTheme] || COLOR_THEMES.orbital;
    const startProfile = ACTIVITY_PROFILES[activityRef.current];
    const initialPalette: [string, string, string] =
      activityRef.current === "offline" ? startProfile.palette : themeData.colors;
    writeParticleColors(colors, basePositions, PARTICLE_COUNT, initialPalette, activeRadius);
    targetColors.set(colors);

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));

    const texture = createGlowTexture();
    const material = new THREE.PointsMaterial({
      size: startProfile.particleSize,
      map: texture,
      vertexColors: true,
      transparent: true,
      opacity: startProfile.opacity,
      // Additive blending is what makes overlapping particles read as light rather than
      // as a solid crust, which is the whole look.
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      sizeAttenuation: true,
    });

    const points = new THREE.Points(geometry, material);
    scene.add(points);

    // Background Starfield
    const starCount = 800;
    const starGeometry = new THREE.BufferGeometry();
    const starPositions = new Float32Array(starCount * 3);
    for (let i = 0; i < starCount; i++) {
      const r = 20 + Math.random() * 35;
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(Math.random() * 2 - 1);
      starPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
      starPositions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
      starPositions[i * 3 + 2] = r * Math.cos(phi);
    }
    starGeometry.setAttribute("position", new THREE.BufferAttribute(starPositions, 3));
    const starMaterial = new THREE.PointsMaterial({
      size: 0.035,
      color: 0x93c5fd,
      transparent: true,
      opacity: 0.4,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const starfield = new THREE.Points(starGeometry, starMaterial);
    starfield.visible = orbital.backgroundStarfield !== false;
    scene.add(starfield);

    // Mouse / Pointer Interaction & Orbit Rotation
    const pointer = {
      worldPos: new THREE.Vector3(0, 0, 0),
      hasMoved: false,
      isDown: false,
      pointerId: -1,
      lastX: 0,
      lastY: 0,
    };

    const rotationState = {
      x: 0,
      y: 0,
      targetX: 0,
      targetY: 0,
      autoRotateY: 0,
    };

    const raycaster = new THREE.Raycaster();
    const plane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
    const planeIntersect = new THREE.Vector3();

    const onPointerDown = (e: PointerEvent) => {
      // Left click / primary pointer only
      if (e.button !== 0 && e.buttons !== 1) return;
      e.preventDefault();
      e.stopPropagation();

      pointer.isDown = true;
      pointer.pointerId = e.pointerId;
      pointer.lastX = e.clientX;
      pointer.lastY = e.clientY;

      try {
        canvas.setPointerCapture(e.pointerId);
      } catch {
        // Safe fallback if pointer capture is not supported
      }

      container.classList.add("is-dragging");
      canvas.classList.add("is-dragging");
    };

    const onPointerMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) return;

      const normX = ((e.clientX - rect.left) / rect.width) * 2 - 1;
      const normY = -((e.clientY - rect.top) / rect.height) * 2 + 1;
      pointer.hasMoved = true;

      // Project mouse to 3D world plane
      raycaster.setFromCamera(new THREE.Vector2(normX, normY), camera);
      raycaster.ray.intersectPlane(plane, planeIntersect);
      pointer.worldPos.copy(planeIntersect);

      if (pointer.isDown) {
        e.preventDefault();
        const deltaX = e.clientX - pointer.lastX;
        const deltaY = e.clientY - pointer.lastY;

        // Natural orbit rotation:
        // Dragging horizontally -> rotate around Y
        // Dragging vertically -> rotate around X
        rotationState.targetY += deltaX * 0.007;
        rotationState.targetX += deltaY * 0.007;

        // Clamp vertical tilt to prevent inverting
        const maxTilt = Math.PI / 2.2;
        rotationState.targetX = Math.max(-maxTilt, Math.min(maxTilt, rotationState.targetX));

        pointer.lastX = e.clientX;
        pointer.lastY = e.clientY;
      }
    };

    const onPointerUp = (e: PointerEvent) => {
      if (pointer.isDown && (pointer.pointerId === e.pointerId || pointer.pointerId === -1)) {
        try {
          if (canvas.hasPointerCapture(e.pointerId)) {
            canvas.releasePointerCapture(e.pointerId);
          }
        } catch {
          // Safe ignore
        }
      }
      pointer.isDown = false;
      pointer.pointerId = -1;
      container.classList.remove("is-dragging");
      canvas.classList.remove("is-dragging");
    };

    const onPointerCancel = (e: PointerEvent) => {
      if (pointer.isDown && (pointer.pointerId === e.pointerId || pointer.pointerId === -1)) {
        try {
          if (canvas.hasPointerCapture(e.pointerId)) {
            canvas.releasePointerCapture(e.pointerId);
          }
        } catch {
          // Safe ignore
        }
      }
      pointer.isDown = false;
      pointer.pointerId = -1;
      container.classList.remove("is-dragging");
      canvas.classList.remove("is-dragging");
    };

    const onPointerLeave = () => {
      if (!pointer.isDown) {
        pointer.hasMoved = false;
      }
    };

    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", onPointerUp);
    canvas.addEventListener("pointercancel", onPointerCancel);
    canvas.addEventListener("pointerleave", onPointerLeave);

    const resizeObserver = new ResizeObserver(() => {
      const width = container.clientWidth;
      const height = container.clientHeight;
      if (width === 0 || height === 0) return;
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setSize(width, height, false);
    });
    resizeObserver.observe(container);

    const clock = new THREE.Clock();
    let frameId = 0;
    let running = true;
    let paletteSource: [string, string, string] = initialPalette;
    let morphProgress = 1.0;

    const animate = () => {
      if (!running) return;
      frameId = requestAnimationFrame(animate);

      const currentOrbital = orbitalConfigRef.current;
      const currentRadius = currentOrbital.radius ?? 3.0;

      // Detect live formation or radius change from store
      if (currentOrbital.shapeMorph !== activeShape || Math.abs(currentRadius - activeRadius) > 0.01) {
        activeShape = currentOrbital.shapeMorph;
        activeRadius = currentRadius;
        startPositions.set(basePositions);
        const newFormPoints = generateFormationPoints(activeShape, PARTICLE_COUNT, activeRadius);
        targetPositions.set(newFormPoints);
        morphProgress = 0.0;
      }

      const delta = Math.min(clock.getDelta(), 0.05);
      const elapsed = clock.getElapsedTime();

      // Smoothly and completely morph basePositions from startPositions toward targetPositions
      if (morphProgress < 1.0) {
        morphProgress = Math.min(1.0, morphProgress + delta * 2.2);
        const t = morphProgress;
        const easeT = t * t * (3 - 2 * t);
        for (let i = 0; i < PARTICLE_COUNT * 3; i++) {
          basePositions[i] = THREE.MathUtils.lerp(startPositions[i], targetPositions[i], easeT);
        }
        if (morphProgress >= 1.0) {
          basePositions.set(targetPositions);
        }
      }

      if (transitionRef.current < 1) {
        transitionRef.current = Math.min(1, transitionRef.current + delta / TRANSITION_SECONDS);
      }
      const profile: ActivityProfile = lerpProfile(
        ACTIVITY_PROFILES[previousActivityRef.current],
        ACTIVITY_PROFILES[activityRef.current],
        transitionRef.current,
      );

      const activeTheme = COLOR_THEMES[currentOrbital.colorTheme] || COLOR_THEMES.orbital;
      const targetPal = activityRef.current === "offline" ? profile.palette : activeTheme.colors;

      if (targetPal !== paletteSource || currentOrbital.colorTheme !== activeThemeId) {
        activeThemeId = currentOrbital.colorTheme;
        paletteSource = targetPal;
        writeParticleColors(targetColors, basePositions, PARTICLE_COUNT, targetPal, activeRadius);
      }

      // Configure particle size & opacity with orbital settings
      const configuredSize = currentOrbital.particleSize ?? 0.044;
      const sizeScale = profile.particleSize / 0.045;
      material.size = configuredSize * sizeScale * (typeof window !== "undefined" && window.devicePixelRatio > 1 ? 1.2 : 1.0);
      material.opacity = Math.min(1.0, profile.opacity * (currentOrbital.glowIntensity ?? 1.1) / 1.1);

      // Noise & pulse settings
      const configuredNoiseSpeed = currentOrbital.noiseSpeed ?? 0.7;
      const configuredNoiseIntensity = currentOrbital.noiseIntensity ?? 0.28;
      const configuredPulseSpeed = currentOrbital.pulseSpeed ?? 0.9;
      const noiseTime = elapsed * configuredNoiseSpeed * (profile.noiseSpeed / 0.6);
      const pulse = 1 + Math.sin(elapsed * configuredPulseSpeed * (profile.pulseSpeed / 1.0)) * profile.pulseAmount;
      const effectiveNoiseIntensity = configuredNoiseIntensity * (profile.noiseIntensity / 0.28);

      const colorAttr = geometry.attributes.color as THREE.BufferAttribute;
      const positionAttr = geometry.attributes.position as THREE.BufferAttribute;

      const mode = currentOrbital.interactionMode;
      const hasMouse = pointer.hasMoved && !pointer.isDown;
      const interactRadius = currentOrbital.interactionRadius ?? 3.0;
      const interactStrength = currentOrbital.interactionStrength ?? 1.3;

      for (let i = 0; i < PARTICLE_COUNT; i++) {
        const i3 = i * 3;
        const bx = basePositions[i3];
        const by = basePositions[i3 + 1];
        const bz = basePositions[i3 + 2];

        const noise =
          simplexNoise3D(bx * 0.5 + noiseTime * 0.2, by * 0.5 + noiseTime * 0.2, bz * 0.5 + noiseTime * 0.2) *
          effectiveNoiseIntensity;

        const factor = pulse + noise;
        // A spring toward the target rather than a jump to it
        velocities[i3] += (bx * factor - positions[i3]) * 0.06;
        velocities[i3 + 1] += (by * factor - positions[i3 + 1]) * 0.06;
        velocities[i3 + 2] += (bz * factor - positions[i3 + 2]) * 0.06;

        // Interactive physics (repel / attract / vortex)
        if (hasMouse && mode && mode !== "none") {
          const dx = positions[i3] - pointer.worldPos.x;
          const dy = positions[i3 + 1] - pointer.worldPos.y;
          const dz = positions[i3 + 2] - pointer.worldPos.z;
          const dist = Math.sqrt(dx * dx + dy * dy + dz * dz);

          if (dist < interactRadius && dist > 0.01) {
            const force = (1 - dist / interactRadius) * interactStrength * 0.35;
            if (mode === "repel") {
              velocities[i3] += (dx / dist) * force;
              velocities[i3 + 1] += (dy / dist) * force;
              velocities[i3 + 2] += (dz / dist) * force;
            } else if (mode === "attract") {
              velocities[i3] -= (dx / dist) * force;
              velocities[i3 + 1] -= (dy / dist) * force;
              velocities[i3 + 2] -= (dz / dist) * force;
            } else if (mode === "vortex") {
              velocities[i3] += -dy * force * 1.2;
              velocities[i3 + 1] += dx * force * 1.2;
              velocities[i3 + 2] += Math.sin(elapsed * 4) * force * 0.4;
            }
          }
        }

        velocities[i3] *= 0.86;
        velocities[i3 + 1] *= 0.86;
        velocities[i3 + 2] *= 0.86;

        positions[i3] += velocities[i3];
        positions[i3 + 1] += velocities[i3 + 1];
        positions[i3 + 2] += velocities[i3 + 2];

        colors[i3] += (targetColors[i3] - colors[i3]) * 0.08;
        colors[i3 + 1] += (targetColors[i3 + 1] - colors[i3 + 1]) * 0.08;
        colors[i3 + 2] += (targetColors[i3 + 2] - colors[i3 + 2]) * 0.08;
      }

      positionAttr.needsUpdate = true;
      colorAttr.needsUpdate = true;

      // Smooth rotation damping
      rotationState.x += (rotationState.targetX - rotationState.x) * 0.12;
      rotationState.y += (rotationState.targetY - rotationState.y) * 0.12;

      // Existing automatic idle rotation continues when the user is not interacting
      const configuredRotSpeed = currentOrbital.rotationSpeed ?? 0.6;
      if (!pointer.isDown) {
        rotationState.autoRotateY += configuredRotSpeed * (profile.rotationSpeed / 0.25) * delta;
      }

      // Apply rotation to points: manual X + subtle breathing sway, manual Y + auto spin
      const idleSway = Math.sin(elapsed * 0.15) * 0.12;
      points.rotation.x = rotationState.x + idleSway;
      points.rotation.y = rotationState.y + rotationState.autoRotateY;

      // Starfield animation & visibility
      if (starfield) {
        starfield.visible = currentOrbital.backgroundStarfield !== false;
        starfield.rotation.y = elapsed * 0.02;
        starfield.rotation.x = Math.sin(elapsed * 0.01) * 0.1;
      }

      renderer.render(scene, camera);
    };

    const stop = () => {
      running = false;
      cancelAnimationFrame(frameId);
    };

    const start = () => {
      if (running) return;
      running = true;
      // Reset the clock: without this the delta covers the whole hidden period and every
      // particle lurches on the first frame back.
      clock.getDelta();
      animate();
    };

    const handleVisibility = () => {
      if (document.visibilityState === "hidden") stop();
      else start();
    };

    if (document.visibilityState !== "hidden") {
      animate();
    } else {
      running = false;
    }
    document.addEventListener("visibilitychange", handleVisibility);

    return () => {
      stop();
      document.removeEventListener("visibilitychange", handleVisibility);
      canvas.removeEventListener("pointerdown", onPointerDown);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerup", onPointerUp);
      canvas.removeEventListener("pointercancel", onPointerCancel);
      canvas.removeEventListener("pointerleave", onPointerLeave);
      resizeObserver.disconnect();
      // Everything allocated above is released here.
      geometry.dispose();
      material.dispose();
      texture.dispose();
      starGeometry.dispose();
      starMaterial.dispose();
      renderer.dispose();
      canvas.remove();
    };
  }, [active]);

  const profile = ACTIVITY_PROFILES[activity];
  const activeTheme = COLOR_THEMES[orbitalConfig.colorTheme] || COLOR_THEMES.orbital;

  return (
    <div
      ref={containerRef}
      className="sphere-container"
      data-testid="dashboard-orb-stage"
      data-interactive="true"
      data-shape={orbitalConfig.shapeMorph}
      data-theme={orbitalConfig.colorTheme}
      data-radius={orbitalConfig.radius}
      data-starfield={orbitalConfig.backgroundStarfield !== false ? "true" : "false"}
      data-interaction={orbitalConfig.interactionMode}
    >
      <div
        className="sphere-glow"
        style={{
          background: `radial-gradient(circle at 50% 50%, ${activeTheme.bgGlow || profile.glow} 0%, rgba(3, 7, 18, 0.5) 45%, rgba(0, 0, 0, 0.92) 100%)`,
          opacity: Math.min(1.0, 0.75 * ((orbitalConfig.glowIntensity ?? 1.1) / 1.1)),
        }}
      />
      {/* The canvas is appended by the effect above, not rendered here */}
    </div>
  );
};
