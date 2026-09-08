import React, { useEffect, useRef } from "react";
import * as THREE from "three";
import { ACTIVITY_PROFILES, lerpProfile, type ActivityProfile, type MJActivity } from "./activityProfiles";
import { createGlowTexture, getSpherePoints, simplexNoise3D, writeParticleColors } from "./sphereMath";

/**
 * The particle sphere that shows what MJ is doing.
 *
 * Ported from a standalone prototype and reshaped for a resident assistant, which mostly
 * meant taking things out. Three constraints drove the changes:
 *
 * 1. It must not burn CPU when nobody is looking. The animation is a per-particle loop
 *    with a noise evaluation each, so it runs only while the dashboard is open *and* the
 *    window is visible - the same rule the pollers follow after Phase 6.10.
 * 2. It must not leak. The prototype disposed the renderer but not its geometry,
 *    material or texture; this panel is opened and closed repeatedly, so everything it
 *    allocates is disposed on unmount.
 * 3. It reacts to MJ, not to the microphone. The prototype's audio reactor asked for mic
 *    access to animate; taking a permission like that for decoration is not a fair trade.
 */

const RADIUS = 3.0;
const CAMERA_DISTANCE = 9;

export const PARTICLE_COUNT = 6000;
/** Well below the prototype's 15-18k. Measured on this machine, 6k holds 60fps with the
 * whole per-particle noise loop on the CPU while leaving the engine room to work; the
 * visual difference at this sphere size is not worth the cost of more. */

const TRANSITION_SECONDS = 0.9;
/** How long the sphere takes to become its new state. Long enough to read as a
 * transformation, short enough that it is finished before the user looks away. */

interface Props {
  activity: MJActivity;
  /** Set false to tear the renderer down entirely (panel closed). */
  active?: boolean;
}

export const ParticleSphere: React.FC<Props> = ({ activity, active = true }) => {
  const containerRef = useRef<HTMLDivElement>(null);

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
    //
    // Caught by opening the panel twice: a WebGL canvas cannot hand out a second context,
    // so reusing one React-owned <canvas> meant the renderer built on the second mount
    // inherited the disposed one and drew nothing at all - a blank stage in dev (where
    // StrictMode mounts twice) and after every close-and-reopen in production. Owning the
    // element here means each renderer gets a canvas nothing has touched.
    const canvas = document.createElement("canvas");
    canvas.className = "sphere-canvas";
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

    const basePositions = getSpherePoints(PARTICLE_COUNT, RADIUS);
    const positions = new Float32Array(basePositions);
    const velocities = new Float32Array(PARTICLE_COUNT * 3);
    const colors = new Float32Array(PARTICLE_COUNT * 3);
    const targetColors = new Float32Array(PARTICLE_COUNT * 3);

    const startProfile = ACTIVITY_PROFILES[activityRef.current];
    writeParticleColors(colors, basePositions, PARTICLE_COUNT, startProfile.palette, RADIUS);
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
    let paletteSource: [string, string, string] = startProfile.palette;

    const animate = () => {
      if (!running) return;
      frameId = requestAnimationFrame(animate);

      const delta = Math.min(clock.getDelta(), 0.05);
      const elapsed = clock.getElapsedTime();

      if (transitionRef.current < 1) {
        transitionRef.current = Math.min(1, transitionRef.current + delta / TRANSITION_SECONDS);
      }
      const profile: ActivityProfile = lerpProfile(
        ACTIVITY_PROFILES[previousActivityRef.current],
        ACTIVITY_PROFILES[activityRef.current],
        transitionRef.current,
      );

      if (profile.palette !== paletteSource) {
        paletteSource = profile.palette;
        writeParticleColors(targetColors, basePositions, PARTICLE_COUNT, profile.palette, RADIUS);
      }

      material.size = profile.particleSize;
      material.opacity = profile.opacity;

      const noiseTime = elapsed * profile.noiseSpeed;
      const pulse = 1 + Math.sin(elapsed * profile.pulseSpeed) * profile.pulseAmount;
      const colorAttr = geometry.attributes.color as THREE.BufferAttribute;
      const positionAttr = geometry.attributes.position as THREE.BufferAttribute;

      for (let i = 0; i < PARTICLE_COUNT; i++) {
        const i3 = i * 3;
        const bx = basePositions[i3];
        const by = basePositions[i3 + 1];
        const bz = basePositions[i3 + 2];

        const noise =
          simplexNoise3D(bx * 0.5 + noiseTime * 0.2, by * 0.5 + noiseTime * 0.2, bz * 0.5 + noiseTime * 0.2) *
          profile.noiseIntensity;

        const factor = pulse + noise;
        // A spring toward the target rather than a jump to it: the lag is what gives the
        // particles weight instead of making the sphere look like it is flickering.
        velocities[i3] += (bx * factor - positions[i3]) * 0.06;
        velocities[i3 + 1] += (by * factor - positions[i3 + 1]) * 0.06;
        velocities[i3 + 2] += (bz * factor - positions[i3 + 2]) * 0.06;

        velocities[i3] *= 0.86;
        velocities[i3 + 1] *= 0.86;
        velocities[i3 + 2] *= 0.86;

        positions[i3] += velocities[i3];
        positions[i3 + 1] += velocities[i3 + 1];
        positions[i3 + 2] += velocities[i3 + 2];

        colors[i3] += (targetColors[i3] - colors[i3]) * 0.05;
        colors[i3 + 1] += (targetColors[i3 + 1] - colors[i3 + 1]) * 0.05;
        colors[i3 + 2] += (targetColors[i3 + 2] - colors[i3 + 2]) * 0.05;
      }

      positionAttr.needsUpdate = true;
      colorAttr.needsUpdate = true;

      points.rotation.y += profile.rotationSpeed * delta;
      points.rotation.x = Math.sin(elapsed * 0.15) * 0.12;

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
      resizeObserver.disconnect();
      // Everything allocated above is released here. The prototype disposed only the
      // renderer, which leaks GPU memory every time a panel like this is reopened.
      geometry.dispose();
      material.dispose();
      texture.dispose();
      renderer.dispose();
      canvas.remove();
    };
  }, [active]);

  const profile = ACTIVITY_PROFILES[activity];

  return (
    <div ref={containerRef} className="sphere-container">
      <div
        className="sphere-glow"
        style={{
          background: `radial-gradient(circle at 50% 50%, ${profile.glow} 0%, rgba(3, 7, 18, 0.5) 45%, rgba(0, 0, 0, 0.92) 100%)`,
        }}
      />
      {/* The canvas is appended by the effect above, not rendered here - see the comment
          on why each mount needs a canvas of its own. */}
    </div>
  );
};
