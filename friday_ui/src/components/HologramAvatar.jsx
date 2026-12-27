import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { avatarVertex, avatarFragment } from '../engine/avatarShaders.js';
import { SOURCE, CROP, LANDMARKS } from '../engine/artGeometry.js';

/**
 * Real-time 2.5D renderer. The original approved artwork is loaded unmodified.
 * All coordinates are supplied from artGeometry.js so resizes never detach lips.
 * Keeps one Three.js renderer stable across settings changes and pauses when hidden.
 */
export default function HologramAvatar({
  engine,
  enabled = true,
  scan = true,
  reduceMotion = false,
  lightIntensity = 1.0,
}) {
  const host = useRef(null);
  const live = useRef({ enabled, scan, reduceMotion, lightIntensity });
  const [fallback, setFallback] = useState(false);
  live.current = { enabled, scan, reduceMotion, lightIntensity };

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let renderer, texture, material, geometry, ro, raf = 0, disposed = false;
    let pausedAt = 0, pausedTotal = 0;
    const start = performance.now();
    let blinkAt = start + 2200 + Math.random() * 1400;
    let blinkStart = -1000;

    try {
      renderer = new THREE.WebGLRenderer({ alpha: false, antialias: false, powerPreference: 'high-performance' });
      renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.6));
      renderer.setClearColor(0x070d14);
      renderer.domElement.setAttribute('aria-label', 'Animated F.R.I.D.A.Y. holographic face');
      renderer.domElement.setAttribute('role', 'img');
      el.append(renderer.domElement);

      const scene = new THREE.Scene();
      const camera = new THREE.Camera();
      texture = new THREE.TextureLoader().load(
        import.meta.env.BASE_URL + 'assets/friday-reference.png',
        () => {},
        undefined,
        () => { if (!disposed) setFallback(true); }
      );
      texture.colorSpace = THREE.NoColorSpace;

      const uniforms = {
        uArtwork: { value: texture },
        uSize: { value: new THREE.Vector2(1, 1) },
        uSourceSize: { value: new THREE.Vector2(SOURCE.width, SOURCE.height) },
        uCrop: { value: new THREE.Vector4(CROP.x, CROP.y, CROP.width, CROP.height) },
        uMouth: { value: new THREE.Vector2(LANDMARKS.mouth[0], LANDMARKS.mouth[1]) },
        uEyeL: { value: new THREE.Vector2(LANDMARKS.eyes[0][0], LANDMARKS.eyes[0][1]) },
        uEyeR: { value: new THREE.Vector2(LANDMARKS.eyes[1][0], LANDMARKS.eyes[1][1]) },
        uFaceCenter: { value: new THREE.Vector2(LANDMARKS.face[0], LANDMARKS.face[1]) },
        uProjector: { value: new THREE.Vector2(742, 760) },
        uTime: { value: 0 },
        uOpen: { value: 0 },
        uWidth: { value: 0 },
        uRound: { value: 0 },
        uEnergy: { value: 0 },
        uBlink: { value: 0 },
        uScan: { value: 1 },
        uEffects: { value: 1 },
        uLightIntensity: { value: 1.0 },
      };

      material = new THREE.ShaderMaterial({
        uniforms,
        vertexShader: avatarVertex,
        fragmentShader: avatarFragment,
        depthTest: false,
        depthWrite: false,
      });
      geometry = new THREE.PlaneGeometry(2, 2);
      const mesh = new THREE.Mesh(geometry, material);
      mesh.frustumCulled = false;
      scene.add(mesh);

      const resize = () => {
        const w = Math.max(1, el.clientWidth);
        const h = Math.max(1, el.clientHeight);
        renderer.setSize(w, h, false);
        uniforms.uSize.value.set(w, h);
      };
      ro = new ResizeObserver(resize);
      ro.observe(el);
      resize();

      const onVisibility = () => {
        if (document.hidden) {
          pausedAt = performance.now();
        } else if (pausedAt) {
          pausedTotal += performance.now() - pausedAt;
          pausedAt = 0;
        }
      };
      document.addEventListener('visibilitychange', onVisibility);

      const frame = (now) => {
        if (disposed) return;
        raf = requestAnimationFrame(frame);
        if (document.hidden) return;

        const f = engine.current?.frame || {};
        const s = live.current;
        const activeNow = now - pausedTotal;

        // Irregular natural blink (~170ms duration, 2.6–5.4s interval)
        if (!s.reduceMotion && now >= blinkAt) {
          blinkStart = now;
          blinkAt = now + 2600 + Math.random() * 2800;
        }
        const phase = (now - blinkStart) / 170;
        const blink = phase >= 0 && phase <= 1 ? Math.sin(Math.PI * phase) : 0;

        uniforms.uTime.value = s.reduceMotion ? 0 : (activeNow - start) / 1000;
        uniforms.uOpen.value = f.open || 0;
        uniforms.uWidth.value = f.width || 0;
        uniforms.uRound.value = f.round || 0;
        uniforms.uEnergy.value = f.energy || 0;
        uniforms.uBlink.value = s.reduceMotion ? 0 : blink;
        uniforms.uEffects.value = s.enabled && !s.reduceMotion ? 1 : 0;
        uniforms.uScan.value = s.scan ? 1 : 0;
        uniforms.uLightIntensity.value = s.lightIntensity ?? 1.0;

        renderer.render(scene, camera);
      };

      const onLost = (e) => {
        e.preventDefault();
        cancelAnimationFrame(raf);
        if (!disposed) setFallback(true);
      };
      renderer.domElement.addEventListener('webglcontextlost', onLost);
      raf = requestAnimationFrame(frame);

      return () => {
        disposed = true;
        cancelAnimationFrame(raf);
        document.removeEventListener('visibilitychange', onVisibility);
        renderer.domElement.removeEventListener('webglcontextlost', onLost);
        ro?.disconnect();
        geometry?.dispose();
        material?.dispose();
        texture?.dispose();
        renderer?.dispose();
        renderer?.domElement?.remove();
      };
    } catch {
      setFallback(true);
    }
  }, [engine]);

  return (
    <div className="hologram-layer" ref={host}>
      {fallback && (
        <div className="art-fallback" role="img" aria-label="Static original F.R.I.D.A.Y. artwork">
          <div className="art-fallback-image" />
          <span>STATIC ART · WEBGL UNAVAILABLE</span>
        </div>
      )}
    </div>
  );
}
