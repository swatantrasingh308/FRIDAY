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
  mic = false,
  busy = false,
  enabled = true,
  scan = true,
  reduceMotion = false,
  lightIntensity = 1.0,
}) {
  const host = useRef(null);
  const live = useRef({ mic, busy, enabled, scan, reduceMotion, lightIntensity });
  const [fallback, setFallback] = useState(false);
  live.current = { mic, busy, enabled, scan, reduceMotion, lightIntensity };

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let renderer, texture, material, geometry, ro, raf = 0, disposed = false;
    let pausedAt = 0, pausedTotal = 0, prevNow = 0;
    const start = performance.now();
    let blinkAt = start + 2200 + Math.random() * 1400;
    let blinkStart = -1000;
    let gazeAt = start + 900;
    let gazeGoalX = 0, gazeGoalY = 0, gazeX = 0, gazeY = 0;
    let sListen = 0, sThink = 0, sBrow = 0, sSmile = 0, sNod = 0, sTilt = 0;
    let emoBias = { smile: 0, brow: 0, tilt: 0, nod: 0 }, emoUntil = 0;
    const onEmotion = (e) => {
      const d = e.detail || {};
      const ex = d.expression || {};
      const w = Math.max(0, Math.min(1, Number(d.intensity) || 0.6));
      emoBias = d.emotion && d.emotion !== 'calm'
        ? { smile: (Number(ex.smile) || 0) * w, brow: (Number(ex.brow) || 0) * w, tilt: (Number(ex.tilt) || 0) * w, nod: (Number(ex.nod) || 0) * w }
        : { smile: 0, brow: 0, tilt: 0, nod: 0 };
      emoUntil = performance.now() + 14000;
    };
    window.addEventListener('friday:emotion', onEmotion);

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
        uGaze: { value: new THREE.Vector2(0, 0) },
        uTime: { value: 0 },
        uOpen: { value: 0 },
        uWidth: { value: 0 },
        uRound: { value: 0 },
        uClosure: { value: 0 },
        uEnergy: { value: 0 },
        uBlink: { value: 0 },
        uBrow: { value: 0 },
        uSmile: { value: 0 },
        uListen: { value: 0 },
        uThink: { value: 0 },
        uNod: { value: 0 },
        uTilt: { value: 0 },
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

        const dt = prevNow ? Math.min(0.05, Math.max(0.001, (now - prevNow) / 1000)) : 1 / 60;
        prevNow = now;
        const f = engine.current?.frame || {};
        const s = live.current;
        const activeNow = now - pausedTotal;
        const t = (activeNow - start) / 1000;
        const energy = f.energy || 0;
        const speaking = !!f.speaking;
        const listenTarget = s.mic && !speaking && !s.busy ? 1 : 0;
        const thinkTarget = s.busy && !speaking ? 1 : 0;
        const sm = (cur, tgt, spd) => cur + (tgt - cur) * (1 - Math.exp(-spd * dt));

        sListen = sm(sListen, listenTarget, 4.5);
        sThink = sm(sThink, thinkTarget, 4.0);
        if (now > emoUntil) emoBias = { smile: 0, brow: 0, tilt: 0, nod: 0 };
        sBrow = sm(sBrow, s.reduceMotion ? 0 : Math.max(-0.28, Math.min(1, sListen * 0.45 + energy * 0.72 + emoBias.brow)), 8.0);
        sSmile = sm(sSmile, s.reduceMotion ? 0 : Math.max(0, Math.min(1, 0.12 + sListen * 0.35 + emoBias.smile + Math.max(0, f.width || 0) * 0.7 + energy * 0.25)), 6.0);
        sNod = sm(sNod, s.reduceMotion ? 0 : (energy * 0.65 + emoBias.nod + (speaking ? 0.18 * Math.sin(t * 2.4) : 0) + (listenTarget ? 0.22 * Math.max(0, Math.sin(t * 1.15)) : 0)), 7.5);
        sTilt = sm(sTilt, s.reduceMotion ? 0 : (emoBias.tilt + sListen * 0.42 + sThink * -0.55 + Math.sin(t * 0.52) * 0.25), 3.0);

        // Irregular natural blink with occasional realistic double-blink
        if (!s.reduceMotion && now >= blinkAt) {
          blinkStart = now;
          blinkAt = now + (Math.random() < 0.14 ? 300 : 2500 + Math.random() * 2900);
        }
        const phase = (now - blinkStart) / 170;
        const blink = phase >= 0 && phase <= 1 ? Math.sin(Math.PI * phase) : 0;

        if (!s.reduceMotion && now >= gazeAt) {
          gazeAt = now + 1100 + Math.random() * 2400;
          gazeGoalX = sThink > 0.3 ? -1.2 : (Math.random() - 0.5) * (sListen > 0.3 ? 0.7 : 1.6);
          gazeGoalY = sThink > 0.3 ? -0.8 : (Math.random() - 0.5) * 0.8;
        }
        gazeX = sm(gazeX, s.reduceMotion ? 0 : gazeGoalX, 12);
        gazeY = sm(gazeY, s.reduceMotion ? 0 : gazeGoalY, 12);

        uniforms.uTime.value = s.reduceMotion ? 0 : t;
        uniforms.uOpen.value = f.open || 0;
        uniforms.uWidth.value = f.width || 0;
        uniforms.uRound.value = f.round || 0;
        uniforms.uClosure.value = f.closure || 0;
        uniforms.uEnergy.value = energy;
        uniforms.uBlink.value = s.reduceMotion ? 0 : blink;
        uniforms.uBrow.value = sBrow;
        uniforms.uSmile.value = sSmile;
        uniforms.uListen.value = sListen;
        uniforms.uThink.value = sThink;
        uniforms.uNod.value = sNod;
        uniforms.uTilt.value = sTilt;
        uniforms.uGaze.value.set(gazeX, gazeY);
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
        window.removeEventListener('friday:emotion', onEmotion);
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
