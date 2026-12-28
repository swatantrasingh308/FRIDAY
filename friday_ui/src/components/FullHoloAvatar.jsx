import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';

// Measured pixel landmarks on widescreen 4:3 `public/assets/friday-fullbody-holo.webp` (1152 x 864).
const SRC_W = 1152;
const SRC_H = 864;
const EYE_L = [563, 237];
const EYE_R = [589, 237];
const MOUTH = [576, 264];
const FACE = [576, 240];
const PROJECTOR = [576, 725];

const VERTEX = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = vec4(position.xy, 0.0, 1.0);
  }
`;

const FRAGMENT = /* glsl */ `
  precision highp float;
  uniform sampler2D uArtwork;
  uniform vec2 uSize;
  uniform vec2 uSourceSize;
  uniform vec2 uMouth;
  uniform vec2 uEyeL;
  uniform vec2 uEyeR;
  uniform vec2 uFace;
  uniform vec2 uProjector;
  uniform float uTime, uOpen, uWidth, uRound, uEnergy, uBlink, uEffects, uScan, uLightIntensity;
  varying vec2 vUv;

  float ellipse(vec2 p, vec2 c, vec2 r) {
    return length((p - c) / max(r, vec2(0.001)));
  }

  vec3 sampleArt(vec2 p) {
    vec2 uv = clamp(vec2(p.x / uSourceSize.x, 1.0 - p.y / uSourceSize.y), 0.001, 0.999);
    return texture2D(uArtwork, uv).rgb;
  }

  void main() {
    // True edge-to-edge COVER framing: zero dark side bars across 1366x768, 1586x992, 1920x1080!
    float scale = max(uSize.x / uSourceSize.x, uSize.y / uSourceSize.y);
    vec2 offset = (uSize - uSourceSize * scale) * 0.5;
    vec2 screen = vec2(vUv.x, 1.0 - vUv.y) * uSize;
    vec2 p = (screen - offset) / scale;

    vec2 src = p;
    float breath = sin(uTime * 1.48) * uEffects;

    // Gentle physiological chest/shoulder breathing (feet stay pinned on the projector ring).
    float torsoMask = smoothstep(540.0, 390.0, p.y) * smoothstep(260.0, 305.0, p.y);
    float bodyHoriz = 1.0 - smoothstep(76.0, 155.0, abs(p.x - uFace.x));
    src.y += torsoMask * bodyHoriz * breath * 1.05;
    src.x -= (p.x - uFace.x) * torsoMask * bodyHoriz * breath * 0.0038;

    // Micro head drift synced lightly with speech cadence.
    float headMask = 1.0 - smoothstep(0.65, 1.08, ellipse(p, uFace, vec2(45.0, 56.0)));
    src.y += headMask * (breath * 0.42 - uEnergy * 0.4);

    // Localized lip-sync deformation (calibrated for 1152x864 face scale).
    vec2 d = p - uMouth;
    float openAmt = clamp(uOpen, 0.0, 1.0);
    float widthAmt = clamp(uWidth, -0.5, 0.5);
    float roundAmt = clamp(uRound, 0.0, 1.0);

    float lipMask = 1.0 - smoothstep(0.32, 1.0, ellipse(p, uMouth, vec2(15.0, 7.8)));
    float centerWeight = exp(-pow(d.x / 8.5, 2.0));
    float lowerLip = smoothstep(-0.15, 2.4, d.y);
    float upperLip = 1.0 - smoothstep(-2.0, 0.25, d.y);
    float jawMask = (1.0 - smoothstep(0.2, 1.0, ellipse(p, uMouth + vec2(0.0, 4.6), vec2(11.5, 5.6))))
                  * smoothstep(0.5, 5.0, d.y);

    src.y -= lipMask * centerWeight * (lowerLip * openAmt * 3.6 - upperLip * openAmt * 0.95);
    src.y -= jawMask * centerWeight * openAmt * 0.85;
    src.x -= d.x * lipMask * (widthAmt * 0.28 - roundAmt * 0.16);

    // Natural upper-eyelid blink while keeping blue irises stable.
    for (int i = 0; i < 2; i++) {
      vec2 eye = i == 0 ? uEyeL : uEyeR;
      vec2 ed = p - eye;
      float upperWeight = smoothstep(2.0, -3.2, ed.y);
      float eMask = (1.0 - smoothstep(0.26, 1.0, ellipse(p, eye, vec2(9.2, 4.4)))) * (0.28 + 0.72 * upperWeight);
      src.y = eye.y + (src.y - eye.y) * (1.0 + uBlink * eMask * 2.45);
    }

    vec3 color = sampleArt(src);

    // Soft shaded mouth cavity + understated upper teeth when speaking.
    float rx = 8.4 * (1.0 + widthAmt * 0.34 - roundAmt * 0.20);
    float halfH = max(0.01, openAmt * 2.75);
    float cavity = ellipse(p, uMouth + vec2(0.0, openAmt * 0.65), vec2(rx, halfH));
    float aperture = (1.0 - smoothstep(0.65, 1.0, cavity)) * smoothstep(0.06, 0.24, openAmt);
    float depthShade = clamp(1.0 - abs(d.y - openAmt * 0.55) / max(halfH, 0.01), 0.0, 1.0);
    vec3 inner = mix(vec3(0.075, 0.024, 0.028), vec3(0.15, 0.052, 0.048), depthShade * 0.65);

    float teethReveal = smoothstep(0.25, 0.56, openAmt);
    float toothBand = (1.0 - smoothstep(0.22, 0.52, abs(d.x) / max(rx, 0.001)))
      * smoothstep(-halfH * 0.88, -halfH * 0.56, d.y)
      * (1.0 - smoothstep(-halfH * 0.30, -halfH * 0.10, d.y));
    inner = mix(inner, vec3(0.66, 0.60, 0.54), toothBand * teethReveal * 0.42);
    color = mix(color, inner, aperture * 0.88);

    // Subtle upper-lid crease shadow at peak blink.
    for (int i = 0; i < 2; i++) {
      vec2 eye = i == 0 ? uEyeL : uEyeR;
      float lidShade = (1.0 - smoothstep(0.24, 0.96, ellipse(p, eye + vec2(0.0, -0.7), vec2(8.8, 3.4)))) * uBlink;
      color *= (1.0 - lidShade * 0.22);
    }

    // Living neural hologram glints along the suit wireframe & projector beam.
    float bodyCol = (1.0 - smoothstep(64.0, 120.0, abs(p.x - uFace.x)))
                  * smoothstep(160.0, 200.0, p.y)
                  * smoothstep(760.0, 695.0, p.y);
    float faceQuiet = 1.0 - 0.85 * (1.0 - smoothstep(0.4, 1.0, ellipse(p, uFace + vec2(0.0, 6.0), vec2(32.0, 42.0))));
    float edgeCyan = clamp((color.b - color.r * 0.65) * 1.4, 0.0, 1.0);
    float wireWave = pow(max(0.0, sin(p.y * 0.055 + p.x * 0.025 - uTime * 2.1)), 7.0);
    float energyRise = pow(max(0.0, sin(p.y * 0.036 + uTime * 2.2)), 6.0) * smoothstep(320.0, 725.0, p.y) * bodyCol;
    float scanY = 175.0 + mod(uTime * 95.0, 560.0);
    float scanLine = exp(-pow((p.y - scanY) / 11.0, 2.0)) * bodyCol;

    // Subtle living ambient glow on the workshop's twin amber column lights & right blueprint monitors.
    float amberBreathe = 0.5 + 0.5 * sin(uTime * 1.2);
    float stripL = exp(-pow((p.x - 455.0) / 18.0, 2.0)) * smoothstep(150.0, 220.0, p.y) * smoothstep(460.0, 380.0, p.y);
    float stripR = exp(-pow((p.x - 796.0) / 18.0, 2.0)) * smoothstep(150.0, 220.0, p.y) * smoothstep(460.0, 380.0, p.y);
    float monGlow = exp(-pow((p.x - 1030.0) / 100.0, 2.0) - pow((p.y - 450.0) / 70.0, 2.0));

    // Floor projector pad breathing + speech loudness pulse.
    float padDist = ellipse(p, uProjector, vec2(175.0, 68.0));
    float padGlow = exp(-padDist * padDist * 2.4) * (0.14 + 0.12 * sin(uTime * 1.9) + 0.45 * uEnergy);

    float li = max(0.0, uLightIntensity);
    color += uEffects * li * (
      vec3(0.06, 0.24, 0.34) * edgeCyan * wireWave * bodyCol * faceQuiet * (0.35 + uEnergy * 0.65) +
      vec3(0.24, 0.14, 0.03) * energyRise * faceQuiet * (0.20 + uEnergy * 0.42) +
      uScan * vec3(0.03, 0.12, 0.18) * scanLine * faceQuiet * 0.55 +
      vec3(0.10, 0.40, 0.54) * padGlow +
      vec3(0.18, 0.09, 0.02) * (stripL + stripR) * (0.12 + 0.12 * amberBreathe) +
      vec3(0.03, 0.14, 0.20) * monGlow * (0.22 + 0.25 * uEnergy)
    );

    gl_FragColor = vec4(clamp(color, 0.0, 1.0), 1.0);
  }
`;

/**
 * Edge-to-edge 4:3 widescreen full-body holographic F.R.I.D.A.Y. renderer.
 * Zero dark side bars, natural blinking, Devanagari/Hinglish/English lip-sync,
 * subtle breathing, and living Iron Man workshop lighting.
 */
export default function FullHoloAvatar({
  engine,
  enabled = true,
  scan = true,
  reduceMotion = false,
  lightIntensity = 1.0,
  onError,
}) {
  const host = useRef(null);
  const live = useRef({ enabled, scan, reduceMotion, lightIntensity, onError });
  const [fallback, setFallback] = useState(false);
  live.current = { enabled, scan, reduceMotion, lightIntensity, onError };

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let renderer, texture, material, geometry, ro;
    let raf = 0;
    let disposed = false;
    let pausedAt = 0;
    let pausedTotal = 0;
    const start = performance.now();
    let blinkAt = start + 1900 + Math.random() * 1800;
    let blinkStart = -1000;

    try {
      renderer = new THREE.WebGLRenderer({ alpha: false, antialias: false, powerPreference: 'high-performance' });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      renderer.setClearColor(0x070d14);
      const canvas = renderer.domElement;
      canvas.setAttribute('aria-label', 'Animated full-body F.R.I.D.A.Y. hologram inside workshop');
      canvas.setAttribute('role', 'img');
      el.append(canvas);

      const scene = new THREE.Scene();
      const camera = new THREE.Camera();
      const uniforms = {
        uArtwork: { value: null },
        uSize: { value: new THREE.Vector2(1, 1) },
        uSourceSize: { value: new THREE.Vector2(SRC_W, SRC_H) },
        uMouth: { value: new THREE.Vector2(...MOUTH) },
        uEyeL: { value: new THREE.Vector2(...EYE_L) },
        uEyeR: { value: new THREE.Vector2(...EYE_R) },
        uFace: { value: new THREE.Vector2(...FACE) },
        uProjector: { value: new THREE.Vector2(...PROJECTOR) },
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

      const loader = new THREE.TextureLoader();
      texture = loader.load(
        import.meta.env.BASE_URL + 'assets/friday-fullbody-holo.webp',
        (tex) => {
          if (disposed) {
            tex.dispose();
            return;
          }
          tex.colorSpace = THREE.NoColorSpace;
          tex.minFilter = THREE.LinearFilter;
          tex.magFilter = THREE.LinearFilter;
          uniforms.uArtwork.value = tex;
          canvas.dataset.ready = 'true';
        },
        undefined,
        () => {
          if (!disposed) {
            setFallback(true);
            live.current.onError?.();
          }
        }
      );

      material = new THREE.ShaderMaterial({
        uniforms,
        vertexShader: VERTEX,
        fragmentShader: FRAGMENT,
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

      const onVis = () => {
        if (document.hidden) pausedAt = performance.now();
        else if (pausedAt) {
          pausedTotal += performance.now() - pausedAt;
          pausedAt = 0;
        }
      };
      document.addEventListener('visibilitychange', onVis);

      const frame = (now) => {
        if (disposed) return;
        raf = requestAnimationFrame(frame);
        if (document.hidden || !uniforms.uArtwork.value) return;

        const f = engine.current?.frame || {};
        const s = live.current;
        const activeNow = now - pausedTotal;

        if (!s.reduceMotion && now >= blinkAt) {
          blinkStart = now;
          blinkAt = now + (Math.random() < 0.12 ? 320 : 2500 + Math.random() * 3200);
        }
        const phase = (now - blinkStart) / 168;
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
      canvas.addEventListener('webglcontextlost', onLost);
      raf = requestAnimationFrame(frame);

      return () => {
        disposed = true;
        cancelAnimationFrame(raf);
        document.removeEventListener('visibilitychange', onVis);
        canvas.removeEventListener('webglcontextlost', onLost);
        ro?.disconnect();
        geometry?.dispose();
        material?.dispose();
        texture?.dispose();
        renderer?.dispose();
        canvas.remove();
      };
    } catch {
      setFallback(true);
    }
  }, [engine]);

  return (
    <div className="hologram-layer" ref={host}>
      {fallback && (
        <div className="art-fallback" role="img" aria-label="Static full-body F.R.I.D.A.Y. hologram">
          <img
            src={import.meta.env.BASE_URL + 'assets/friday-fullbody-holo.webp'}
            alt="F.R.I.D.A.Y. full-body hologram"
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
          />
        </div>
      )}
    </div>
  );
}
