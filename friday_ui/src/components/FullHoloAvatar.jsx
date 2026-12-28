import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GestureDirector, GESTURE_LABELS } from '../engine/gestureEngine.js';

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
  uniform vec2 uGaze;
  uniform vec2 uPan;
  uniform float uZoom;
  uniform float uTime, uOpen, uWidth, uRound, uClosure, uEnergy, uBlink;
  uniform float uBrow, uAsymBrow, uSmile, uSquint, uListen, uThink, uNod, uTilt;
  uniform float uHandL, uHandR, uHandLiftL, uHandLiftR, uRingL, uRingR, uGold, uSpread;
  uniform float uGlyphId, uGlyphAlpha;
  uniform float uEffects, uScan, uLightIntensity;
  varying vec2 vUv;

  float ellipse(vec2 p, vec2 c, vec2 r) {
    return length((p - c) / max(r, vec2(0.001)));
  }

  float sdSegment(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a, ba = b - a;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 0.0001), 0.0, 1.0);
    return length(pa - ba * h);
  }

  float lineMask(float d, float w) {
    return exp(-pow(d / max(w, 0.25), 2.0));
  }

  vec3 sampleArt(vec2 p) {
    vec2 uv = clamp(vec2(p.x / uSourceSize.x, 1.0 - p.y / uSourceSize.y), 0.001, 0.999);
    return texture2D(uArtwork, uv).rgb;
  }

  // Smooth darkened edge extension for zoom < 1.0 (zero hard black cut lines).
  vec3 sampleOuter(vec2 p) {
    vec2 clamped = clamp(p, vec2(2.0), uSourceSize - vec2(2.0));
    float d = length(p - clamped);
    float fade = exp(-d / 160.0);
    vec3 edge = sampleArt(clamped) * 0.48;
    return mix(vec3(0.015, 0.028, 0.042), edge, fade * 0.55);
  }

  // Subtle holographic SDF symbol representing the active communication-guide gesture.
  // Coordinates are local to a palm center (y increases downward).
  float glyphPattern(vec2 q, float id, float t) {
    float g = 0.0;
    if (id > 0.5 && id < 1.5) {
      // Open Palms Up: welcoming upward-curved cup arc
      float r = length(q - vec2(0.0, -3.0));
      float arc = lineMask(abs(r - 12.0), 1.9) * smoothstep(-2.0, 6.0, q.y);
      float arc2 = lineMask(abs(r - 7.5), 1.4) * smoothstep(0.0, 6.0, q.y) * 0.7;
      g = max(arc, arc2);
    } else if (id > 1.5 && id < 2.5) {
      // Thumbs Up: crisp minimal approval chevron/thumb cue
      float s1 = lineMask(sdSegment(q, vec2(-6.0, 5.0), vec2(-0.5, -7.5)), 1.95);
      float s2 = lineMask(sdSegment(q, vec2(-0.5, -7.5), vec2(6.0, 5.0)), 1.95);
      float base = lineMask(sdSegment(q, vec2(-5.4, 8.2), vec2(5.4, 8.2)), 1.6) * 0.85;
      g = max(max(s1, s2), base);
    } else if (id > 2.5 && id < 3.5) {
      // Steepling Hands: geometric apex peak representing confidence & deep thought
      float l = lineMask(sdSegment(q, vec2(-11.0, 7.0), vec2(0.0, -10.5)), 1.9);
      float r = lineMask(sdSegment(q, vec2(11.0, 7.0), vec2(0.0, -10.5)), 1.9);
      float inner = lineMask(sdSegment(q, vec2(-5.0, 4.0), vec2(0.0, -4.0)), 1.4)
                  + lineMask(sdSegment(q, vec2(5.0, 4.0), vec2(0.0, -4.0)), 1.4);
      g = clamp(max(max(l, r), inner * 0.78), 0.0, 1.0);
    } else if (id > 3.5 && id < 4.5) {
      // OK Sign: concentric precision circle + fine confirmation rays
      float ring = lineMask(abs(length(q) - 8.2), 1.8);
      float dotC = exp(-dot(q, q) / 9.5) * 0.9;
      float tick1 = lineMask(sdSegment(q, vec2(5.5, -5.5), vec2(10.5, -11.0)), 1.6);
      float tick2 = lineMask(sdSegment(q, vec2(0.0, -8.5), vec2(0.0, -14.0)), 1.4) * 0.85;
      g = max(max(ring, dotC), max(tick1, tick2));
    } else if (id > 4.5 && id < 5.5) {
      // Fingers Crossed: soft interwoven wish ribbons
      float c1 = lineMask(sdSegment(q, vec2(-6.5, 9.0), vec2(5.5, -9.0)), 1.85);
      float c2 = lineMask(sdSegment(q, vec2(6.5, 9.0), vec2(-5.5, -9.0)), 1.85);
      float halo = lineMask(abs(length(q) - 11.2), 1.25) * 0.55;
      g = max(max(c1, c2), halo);
    } else if (id > 5.5 && id < 6.5) {
      // Palms Down: calm horizontal settling wave bars gently drifting downward
      float drop = mod(t * 9.0, 8.0);
      float y1 = -3.0 + drop;
      float y2 = 4.0 + drop * 0.65;
      float w1 = lineMask(sdSegment(q, vec2(-11.0, y1), vec2(11.0, y1)), 1.75) * (1.0 - drop / 10.5);
      float w2 = lineMask(sdSegment(q, vec2(-8.0, y2), vec2(8.0, y2)), 1.55) * 0.9;
      g = max(w1, w2);
    } else if (id > 6.5 && id < 7.5) {
      // Point Focus: clean diamond target marker (non-aggressive emphasis)
      float d = abs(q.x) + abs(q.y);
      float dm = lineMask(abs(d - 9.5), 1.75);
      float dotC = exp(-dot(q, q) / 7.5);
      g = max(dm, dotC * 0.95);
    }
    return clamp(g, 0.0, 1.0);
  }

  void main() {
    float baseScale = max(uSize.x / uSourceSize.x, uSize.y / uSourceSize.y);
    float zoom = clamp(uZoom, 0.65, 2.5);
    float scale = baseScale * zoom;

    // Smart anchor: zooming IN shifts smoothly up toward F.R.I.D.A.Y.'s face & lips;
    // zooming OUT keeps the full body & workshop centered harmoniously.
    float focusT = smoothstep(1.0, 2.0, zoom);
    vec2 anchor = mix(uSourceSize * 0.5, vec2(uFace.x, uFace.y + 42.0), focusT) + uPan;
    vec2 screen = vec2(vUv.x, 1.0 - vUv.y) * uSize;
    vec2 p = anchor + (screen - uSize * 0.5) / scale;

    bool inside = (p.x >= 0.0 && p.y >= 0.0 && p.x <= uSourceSize.x && p.y <= uSourceSize.y);
    if (!inside) {
      gl_FragColor = vec4(sampleOuter(p), 1.0);
      return;
    }

    vec2 src = p;
    float breath = sin(uTime * 1.48) * uEffects;

    // ── Torso breathing (feet stay planted on the floor projector ring) ──
    float torsoMask = smoothstep(540.0, 390.0, p.y) * smoothstep(260.0, 305.0, p.y);
    float bodyHoriz = 1.0 - smoothstep(74.0, 148.0, abs(p.x - uFace.x));
    src.y += torsoMask * bodyHoriz * breath * 1.1;
    src.x -= (p.x - uFace.x) * torsoMask * bodyHoriz * breath * 0.004;

    // ── Restrained Strike-Zone forearm & hand gestures (pinned at elbows!) ──
    // Follows Guide's Golden Rule (smooth, sahaj, waist→shoulder) & keeps amber light (x≈446) razor crisp.
    float leftZone = (1.0 - smoothstep(14.0, 23.0, abs(p.x - 486.0)))
                   * smoothstep(376.0, 412.0, p.y)
                   * smoothstep(558.0, 528.0, p.y);
    float leftAmp = smoothstep(396.0, 505.0, p.y);
    vec2 shiftL = vec2(-uHandL * 1.4 - uSpread * 1.8, -uHandLiftL * 4.8);
    float angL = -uHandL * 0.046;
    float cL = cos(angL), sL = sin(angL);
    vec2 relL = (p - shiftL) - vec2(502.0, 396.0);
    vec2 rotL = vec2(relL.x * cL - relL.y * sL, relL.x * sL + relL.y * cL) + vec2(502.0, 396.0);
    src = mix(src, rotL, leftZone * leftAmp);

    // Inner edge of rightZone starts smoothly outside hip silhouette to minimize edge halo
    float rightZone = smoothstep(636.0, 646.0, p.x) * (1.0 - smoothstep(676.0, 688.0, p.x))
                    * smoothstep(376.0, 412.0, p.y)
                    * smoothstep(558.0, 528.0, p.y);
    float rightAmp = smoothstep(396.0, 505.0, p.y);
    vec2 shiftR = vec2(uHandR * 1.4 + uSpread * 1.8, -uHandLiftR * 4.8);
    float angR = uHandR * 0.046;
    float cR = cos(angR), sR = sin(angR);
    vec2 relR = (p - shiftR) - vec2(644.0, 396.0);
    vec2 rotR = vec2(relR.x * cR - relR.y * sR, relR.x * sR + relR.y * cR) + vec2(644.0, 396.0);
    src = mix(src, rotR, rightZone * rightAmp);

    // ── Head nod & tilt coupled harmoniously to gesture, speech cadence & state ──
    float headMask = 1.0 - smoothstep(0.58, 1.08, ellipse(p, uFace, vec2(44.0, 56.0)));
    vec2 relHead = p - uFace;
    float tiltAng = uTilt * headMask * 0.042;
    float cs = cos(tiltAng), sn = sin(tiltAng);
    vec2 rotHead = vec2(relHead.x * cs - relHead.y * sn, relHead.x * sn + relHead.y * cs) + uFace;
    src = mix(src, rotHead, headMask * 0.78);
    src.y += headMask * (breath * 0.42 - uNod * 2.4);

    // ── Expressive eyebrows (lift, thinking furrow & asymmetric curiosity) ──
    for (int i = 0; i < 2; i++) {
      float side = i == 0 ? -1.0 : 1.0;
      vec2 browC = vec2(uFace.x + side * 13.0, uEyeL.y - 10.5);
      float bMask = 1.0 - smoothstep(0.24, 1.0, ellipse(p, browC, vec2(12.8, 5.6)));
      float innerFurrow = exp(-pow((p.x - uFace.x) / 9.2, 2.0)) * uThink;
      float asym = side > 0.0 ? uAsymBrow * 1.45 : -uAsymBrow * 0.45;
      src.y += bMask * (uBrow * 2.25 + asym - innerFurrow * 1.75);
    }

    // ── Warm cheek / smile lift + gentle eye-squint warmth ──
    float smileAmt = clamp(uSmile, 0.0, 1.0);
    float squintAmt = clamp(uSquint, 0.0, 1.0);
    for (int i = 0; i < 2; i++) {
      float side = i == 0 ? -1.0 : 1.0;
      vec2 corner = uMouth + vec2(side * 10.2, 0.4);
      float sMask = 1.0 - smoothstep(0.18, 1.0, ellipse(p, corner, vec2(8.2, 6.6)));
      src.y += sMask * smileAmt * 2.05;
      src.x -= sMask * side * smileAmt * 1.2;

      vec2 cheekC = vec2(uFace.x + side * 14.0, uEyeL.y + 8.5);
      float cMask = 1.0 - smoothstep(0.25, 1.0, ellipse(p, cheekC, vec2(8.8, 5.2)));
      src.y += cMask * squintAmt * 1.15;
    }

    // ── Full lip-sync deformation: open, width, round, AND M/B/P bilabial closure ──
    vec2 d = p - uMouth;
    float closeAmt = clamp(uClosure, 0.0, 1.0);
    float openAmt = clamp(uOpen * (1.0 - closeAmt * 0.92), 0.0, 1.0);
    float widthAmt = clamp(uWidth, -0.5, 0.5);
    float roundAmt = clamp(uRound, 0.0, 1.0);

    float lipMask = 1.0 - smoothstep(0.30, 1.0, ellipse(p, uMouth, vec2(16.0, 8.6)));
    float centerWeight = exp(-pow(d.x / 9.0, 2.0));
    float lowerLip = smoothstep(-0.2, 2.6, d.y);
    float upperLip = 1.0 - smoothstep(-2.2, 0.25, d.y);
    float jawMask = (1.0 - smoothstep(0.2, 1.0, ellipse(p, uMouth + vec2(0.0, 5.2), vec2(12.2, 6.4))))
                  * smoothstep(0.6, 5.6, d.y);

    src.y -= lipMask * centerWeight * (lowerLip * openAmt * 5.2 - upperLip * openAmt * 1.45);
    src.y -= jawMask * centerWeight * openAmt * 1.25;
    src.y += lipMask * centerWeight * sign(d.y) * closeAmt * smoothstep(0.0, 2.5, abs(d.y)) * 0.85;
    src.x -= d.x * lipMask * (widthAmt * 0.34 - roundAmt * 0.22);

    // ── Eyes: natural upper-eyelid blink + subtle blue-iris gaze saccades ──
    for (int i = 0; i < 2; i++) {
      vec2 eye = i == 0 ? uEyeL : uEyeR;
      vec2 ed = p - eye;
      float irisMask = 1.0 - smoothstep(0.38, 0.95, ellipse(p, eye, vec2(5.8, 3.8)));
      src -= uGaze * irisMask * (1.0 - uBlink) * 1.1;

      float upperWeight = smoothstep(2.0, -3.2, ed.y);
      float eMask = (1.0 - smoothstep(0.25, 1.0, ellipse(p, eye, vec2(9.4, 4.6)))) * (0.28 + 0.72 * upperWeight);
      src.y = eye.y + (src.y - eye.y) * (1.0 + uBlink * eMask * 2.5);
    }

    vec3 color = sampleArt(src);

    // Shaded oral cavity + understated upper teeth.
    float rx = 8.8 * (1.0 + widthAmt * 0.36 - roundAmt * 0.22);
    float halfH = max(0.01, openAmt * 3.45);
    float cavity = ellipse(p, uMouth + vec2(0.0, openAmt * 0.75), vec2(rx, halfH));
    float aperture = (1.0 - smoothstep(0.62, 1.0, cavity)) * smoothstep(0.04, 0.20, openAmt) * (1.0 - closeAmt * 0.95);
    float depthShade = clamp(1.0 - abs(d.y - openAmt * 0.65) / max(halfH, 0.01), 0.0, 1.0);
    vec3 inner = mix(vec3(0.072, 0.020, 0.025), vec3(0.16, 0.054, 0.050), depthShade * 0.65);

    float teethReveal = smoothstep(0.22, 0.50, openAmt);
    float toothBand = (1.0 - smoothstep(0.20, 0.50, abs(d.x) / max(rx, 0.001)))
      * smoothstep(-halfH * 0.88, -halfH * 0.54, d.y)
      * (1.0 - smoothstep(-halfH * 0.28, -halfH * 0.08, d.y));
    inner = mix(inner, vec3(0.70, 0.64, 0.58), toothBand * teethReveal * 0.48);
    color = mix(color, inner, aperture * 0.90);

    float pressLine = (1.0 - smoothstep(0.0, 1.15, abs(d.y))) * (1.0 - smoothstep(5.5, 9.5, abs(d.x)));
    color *= 1.0 - pressLine * closeAmt * 0.26;

    for (int i = 0; i < 2; i++) {
      vec2 eye = i == 0 ? uEyeL : uEyeR;
      float lidShade = (1.0 - smoothstep(0.24, 0.96, ellipse(p, eye + vec2(0.0, -0.7), vec2(8.8, 3.5)))) * uBlink;
      color *= (1.0 - lidShade * 0.24);
    }

    // ── Holographic wrist/palm rings locked via exact forward transform + semantic guide glyphs ──
    vec2 baseRelL = vec2(488.0 - 502.0, 512.0 - 396.0);
    vec2 hCenterL = vec2(502.0, 396.0) + vec2(baseRelL.x * cL + baseRelL.y * sL, -baseRelL.x * sL + baseRelL.y * cL) + shiftL;
    vec2 baseRelR = vec2(657.0 - 644.0, 512.0 - 396.0);
    vec2 hCenterR = vec2(644.0, 396.0) + vec2(baseRelR.x * cR + baseRelR.y * sR, -baseRelR.x * sR + baseRelR.y * cR) + shiftR;

    float actL = clamp(uRingL, 0.0, 1.0);
    float actR = clamp(uRingR, 0.0, 1.0);
    float rHL = length(p - hCenterL);
    float rHR = length(p - hCenterR);
    float angHL = atan(p.y - hCenterL.y, p.x - hCenterL.x);
    float angHR = atan(p.y - hCenterR.y, p.x - hCenterR.x);
    float ringRadL = 20.0 + actL * 7.5 + max(0.0, uSpread) * 4.5;
    float ringRadR = 20.0 + actR * 7.5 + max(0.0, uSpread) * 4.5;

    float ringL = exp(-pow((rHL - ringRadL) / 1.7, 2.0)) * (0.42 + 0.58 * step(0.24, fract(angHL * 0.95 + uTime * 0.55)));
    float ringR = exp(-pow((rHR - ringRadR) / 1.7, 2.0)) * (0.42 + 0.58 * step(0.24, fract(-angHR * 0.95 + uTime * 0.55)));
    float coreL = exp(-rHL * rHL / 340.0) * actL;
    float coreR = exp(-rHR * rHR / 340.0) * actR;

    vec3 cyanFx = vec3(0.18, 0.78, 1.0);
    vec3 goldFx = vec3(1.0, 0.70, 0.25);
    vec3 palmTintR = mix(cyanFx, goldFx, uGold * 0.55);
    vec3 handFx = cyanFx * (ringL * actL * 0.62 + coreL * 0.16 + ringR * actR * 0.54 + coreR * 0.14)
                + goldFx * (exp(-pow((rHL - 14.0) / 1.4, 2.0)) * actL * 0.22 * (0.5 + uGold)
                          + exp(-pow((rHR - 14.0) / 1.4, 2.0)) * actR * 0.28 * (0.5 + uGold));

    // Render crisp semantic SDF glyph floating subtly near active hand(s)
    if (uGlyphAlpha > 0.02 && uGlyphId > 0.5) {
      float showBoth = (uGlyphId < 1.5 || (uGlyphId > 2.5 && uGlyphId < 3.5) || (uGlyphId > 5.5 && uGlyphId < 6.5)) ? 1.0 : 0.0;
      float gR = glyphPattern((p - hCenterR) * 0.90, uGlyphId, uTime);
      float gL = showBoth > 0.5 ? glyphPattern((p - hCenterL) * 0.90, uGlyphId, uTime) : 0.0;
      // Steepling also projects a sleek gold apex bridge centered in the chest Strike Zone
      float gMid = (uGlyphId > 2.5 && uGlyphId < 3.5)
        ? glyphPattern((p - vec2(uFace.x, 456.0)) * 0.52, 3.0, uTime) * 0.95
        : 0.0;
      // Wide/narrow span connecting horizon arc when saying "bada" / "chhota"
      float spanBar = 0.0;
      if (abs(uSpread) > 0.35) {
        float barY = 508.0 - (uHandLiftL + uHandLiftR) * 2.4;
        float halfSpan = clamp(66.0 + uSpread * 28.0, 38.0, 96.0);
        spanBar = lineMask(sdSegment(p, vec2(uFace.x - halfSpan, barY), vec2(uFace.x + halfSpan, barY)), 1.6)
                * abs(uSpread) * 0.65;
      }
      handFx += palmTintR * (gR * uGlyphAlpha * 1.15)
              + cyanFx * (gL * uGlyphAlpha * 0.95)
              + goldFx * (gMid * uGlyphAlpha * 0.95)
              + cyanFx * spanBar;
    }

    // Living neural hologram glints & state-reactive workshop lighting.
    float bodyCol = (1.0 - smoothstep(64.0, 120.0, abs(p.x - uFace.x)))
                  * smoothstep(160.0, 200.0, p.y)
                  * smoothstep(760.0, 695.0, p.y);
    float faceQuiet = 1.0 - 0.85 * (1.0 - smoothstep(0.4, 1.0, ellipse(p, uFace + vec2(0.0, 6.0), vec2(32.0, 42.0))));
    float edgeCyan = clamp((color.b - color.r * 0.65) * 1.4, 0.0, 1.0);
    float wireWave = pow(max(0.0, sin(p.y * 0.055 + p.x * 0.025 - uTime * 2.1)), 7.0);
    float energyRise = pow(max(0.0, sin(p.y * 0.036 + uTime * 2.2)), 6.0) * smoothstep(320.0, 725.0, p.y) * bodyCol;
    float scanY = 175.0 + mod(uTime * 95.0, 560.0);
    float scanLine = exp(-pow((p.y - scanY) / 11.0, 2.0)) * bodyCol;

    float amberBreathe = 0.5 + 0.5 * sin(uTime * 1.2);
    float stripL = exp(-pow((p.x - 455.0) / 18.0, 2.0)) * smoothstep(150.0, 220.0, p.y) * smoothstep(460.0, 380.0, p.y);
    float stripR = exp(-pow((p.x - 796.0) / 18.0, 2.0)) * smoothstep(150.0, 220.0, p.y) * smoothstep(460.0, 380.0, p.y);
    float monGlow = exp(-pow((p.x - 1030.0) / 100.0, 2.0) - pow((p.y - 450.0) / 70.0, 2.0));

    float padDist = ellipse(p, uProjector, vec2(175.0, 68.0));
    float padGlow = exp(-padDist * padDist * 2.4) * (0.14 + 0.12 * sin(uTime * 1.9) + 0.45 * uEnergy + 0.18 * uListen);

    float haloRing = exp(-pow((ellipse(p, uFace, vec2(74.0, 74.0)) - 1.0) / 0.14, 2.0));
    vec3 stateAura = vec3(0.10, 0.42, 0.56) * haloRing * (uEnergy * 0.42 + uListen * 0.22)
                   + vec3(0.32, 0.16, 0.03) * haloRing * uThink * (0.28 + 0.18 * sin(uTime * 3.4));

    float li = max(0.0, uLightIntensity);
    color += uEffects * li * (
      vec3(0.06, 0.24, 0.34) * edgeCyan * wireWave * bodyCol * faceQuiet * (0.35 + uEnergy * 0.65) +
      vec3(0.24, 0.14, 0.03) * energyRise * faceQuiet * (0.20 + uEnergy * 0.42) +
      uScan * vec3(0.03, 0.12, 0.18) * scanLine * faceQuiet * 0.55 +
      vec3(0.10, 0.40, 0.54) * padGlow +
      vec3(0.18, 0.09, 0.02) * (stripL + stripR) * (0.12 + 0.12 * amberBreathe) +
      vec3(0.03, 0.14, 0.20) * monGlow * (0.22 + 0.25 * uEnergy) +
      stateAura +
      handFx
    );

    if (zoom < 1.0) {
      float edgeFeather = smoothstep(0.0, 26.0, p.x) * smoothstep(uSourceSize.x, uSourceSize.x - 26.0, p.x)
                        * smoothstep(0.0, 26.0, p.y) * smoothstep(uSourceSize.y, uSourceSize.y - 26.0, p.y);
      color = mix(sampleOuter(p), color, edgeFeather);
    }

    gl_FragColor = vec4(clamp(color, 0.0, 1.0), 1.0);
  }
`;

export default function FullHoloAvatar({
  engine,
  mic = false,
  busy = false,
  zoom = 1.0,
  enabled = true,
  scan = true,
  reduceMotion = false,
  lightIntensity = 1.0,
  gestureRef,
  onGestureChange,
  onZoomWheel,
  onError,
}) {
  const host = useRef(null);
  const live = useRef({ mic, busy, zoom, enabled, scan, reduceMotion, lightIntensity, onGestureChange, onZoomWheel, onError });
  const [fallback, setFallback] = useState(false);
  live.current = { mic, busy, zoom, enabled, scan, reduceMotion, lightIntensity, onGestureChange, onZoomWheel, onError };

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let renderer, texture, material, geometry, ro;
    let raf = 0;
    let disposed = false;
    let pausedAt = 0;
    let pausedTotal = 0;
    let prevNow = 0;
    const start = performance.now();
    let blinkAt = start + 1900 + Math.random() * 1800;
    let blinkStart = -1000;
    let gazeAt = start + 900;
    let gazeGoalX = 0, gazeGoalY = 0, gazeX = 0, gazeY = 0;
    let sListen = 0, sThink = 0, sBrow = 0, sAsym = 0, sSmile = 0, sSquint = 0, sNod = 0, sTilt = 0;
    let sZoom = live.current.zoom ?? 1.0;
    let panX = 0, panY = 0, goalPanX = 0, goalPanY = 0;
    let dragging = false, lastX = 0, lastY = 0;
    let lastReportedGesture = 'neutral';
    const director = new GestureDirector();

    const notifyGesture = (g) => {
      if (g !== lastReportedGesture) {
        lastReportedGesture = g;
        live.current.onGestureChange?.(g, GESTURE_LABELS[g] || '');
      }
    };

    if (gestureRef) {
      gestureRef.current = {
        greet: () => director.trigger('open_palms', performance.now(), 2400),
        cycle: () => director.cyclePreview(performance.now()),
        trigger: (name, durationMs = 2600) => director.trigger(name, performance.now(), durationMs),
        reset: () => director.reset(performance.now()),
      };
    }

    function onLog(e) {
      const { role = '', text = '' } = e.detail || {};
      if (/friday|assistant/i.test(String(role).replaceAll('.', ''))) {
        director.onAssistantText(text, performance.now());
      }
    }

    function onState(e) {
      const st = String(e.detail?.state || '').toLowerCase();
      if (['idle', 'sleeping', 'muted', 'standby'].includes(st)) {
        director.reset(performance.now());
      }
    }

    function onEmotion(e) {
      const { emotion = 'calm', intensity = 0.7 } = e.detail || {};
      director.setEmotion(String(emotion), Number(intensity), performance.now());
    }

    function onWheel(e) {
      if (!live.current.onZoomWheel) return;
      e.preventDefault();
      live.current.onZoomWheel(e.deltaY < 0 ? 0.14 : -0.14);
    }

    function onDown(e) {
      if (e.button !== 0 || sZoom <= 1.04) return;
      dragging = true;
      lastX = e.clientX;
      lastY = e.clientY;
    }

    function onMove(e) {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      lastX = e.clientX;
      lastY = e.clientY;
      const maxPan = (sZoom - 1.0) * 260;
      goalPanX = Math.max(-maxPan, Math.min(maxPan, goalPanX - dx / Math.max(0.8, sZoom)));
      goalPanY = Math.max(-maxPan, Math.min(maxPan, goalPanY - dy / Math.max(0.8, sZoom)));
    }

    function onUp() {
      dragging = false;
    }

    window.addEventListener('friday:log', onLog);
    window.addEventListener('friday:state', onState);
    window.addEventListener('friday:emotion', onEmotion);
    el.addEventListener('wheel', onWheel, { passive: false });
    el.addEventListener('pointerdown', onDown);
    window.addEventListener('pointermove', onMove, { passive: true });
    window.addEventListener('pointerup', onUp);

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
        uGaze: { value: new THREE.Vector2(0, 0) },
        uPan: { value: new THREE.Vector2(0, 0) },
        uZoom: { value: 1.0 },
        uTime: { value: 0 },
        uOpen: { value: 0 },
        uWidth: { value: 0 },
        uRound: { value: 0 },
        uClosure: { value: 0 },
        uEnergy: { value: 0 },
        uBlink: { value: 0 },
        uBrow: { value: 0 },
        uAsymBrow: { value: 0 },
        uSmile: { value: 0 },
        uSquint: { value: 0 },
        uListen: { value: 0 },
        uThink: { value: 0 },
        uNod: { value: 0 },
        uTilt: { value: 0 },
        uHandL: { value: 0 },
        uHandR: { value: 0 },
        uHandLiftL: { value: 0 },
        uHandLiftR: { value: 0 },
        uRingL: { value: 0 },
        uRingR: { value: 0 },
        uGold: { value: 0 },
        uSpread: { value: 0 },
        uGlyphId: { value: 0 },
        uGlyphAlpha: { value: 0 },
        uScan: { value: 1 },
        uEffects: { value: 1 },
        uLightIntensity: { value: 1.0 },
      };

      const loader = new THREE.TextureLoader();
      texture = loader.load(
        import.meta.env.BASE_URL + 'assets/friday-fullbody-holo.webp',
        (tex) => {
          if (disposed) { tex.dispose(); return; }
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

        // Reset pan automatically when zooming back to <= 1.0x.
        const goalZoom = Math.max(0.72, Math.min(2.25, Number(s.zoom) || 1.0));
        if (goalZoom <= 1.02) {
          goalPanX = 0;
          goalPanY = 0;
        }
        sZoom = sm(sZoom, goalZoom, 8.5);
        panX = sm(panX, goalPanX, 10);
        panY = sm(panY, goalPanY, 10);

        // PDF-guided critically-damped spring choreography (Strike Zone + Golden Rule restraint)
        const g = director.update({
          nowMs: now,
          dt,
          t,
          speaking,
          energy,
          listening: listenTarget > 0.5,
          thinking: thinkTarget > 0.5,
          reduceMotion: s.reduceMotion,
        });
        notifyGesture(g.gesture);

        // Blend gesture expressions harmoniously with live speech energy & state
        sListen = sm(sListen, listenTarget, 4.5);
        sThink = sm(sThink, thinkTarget, 4.0);
        sBrow = sm(sBrow, s.reduceMotion ? 0 : Math.max(-0.25, Math.min(1, sListen * 0.42 + energy * 0.65 + g.brow)), 7.2);
        sAsym = sm(sAsym, s.reduceMotion ? 0 : Math.max(0, Math.min(1, Math.max(sThink * 0.72, g.asym) + (speaking && energy > 0.35 ? 0.16 * Math.sin(t * 1.5) : 0))), 4.5);
        sSmile = sm(sSmile, s.reduceMotion ? 0 : Math.max(0, Math.min(1, 0.14 + sListen * 0.32 + g.smile + Math.max(0, f.width || 0) * 0.68 + energy * 0.22)), 5.6);
        sSquint = sm(sSquint, s.reduceMotion ? 0 : Math.min(1, sSmile * 0.68), 5.6);
        sNod = sm(sNod, s.reduceMotion ? 0 : (energy * 0.60 + g.nod + (speaking ? 0.16 * Math.sin(t * 2.1) : 0) + (listenTarget ? 0.22 * Math.max(0, Math.sin(t * 1.05)) : 0)), 6.5);
        sTilt = sm(sTilt, s.reduceMotion ? 0 : (g.tilt + sListen * 0.26 + sThink * -0.34 + Math.sin(t * 0.48) * 0.18), 3.0);

        if (!s.reduceMotion && now >= blinkAt) {
          blinkStart = now;
          blinkAt = now + (Math.random() < 0.14 ? 300 : 2500 + Math.random() * 3200);
        }
        const phase = (now - blinkStart) / 168;
        const blink = phase >= 0 && phase <= 1 ? Math.sin(Math.PI * phase) : 0;

        if (!s.reduceMotion && now >= gazeAt) {
          gazeAt = now + 1200 + Math.random() * 2500;
          gazeGoalX = sThink > 0.3 ? -1.4 : (Math.random() - 0.5) * (sListen > 0.3 ? 0.75 : 1.75);
          gazeGoalY = sThink > 0.3 ? -0.9 : (Math.random() - 0.5) * 0.85;
        }
        gazeX = sm(gazeX, s.reduceMotion ? 0 : gazeGoalX, 11);
        gazeY = sm(gazeY, s.reduceMotion ? 0 : gazeGoalY, 11);

        uniforms.uZoom.value = sZoom;
        uniforms.uPan.value.set(panX, panY);
        uniforms.uTime.value = s.reduceMotion ? 0 : t;
        uniforms.uOpen.value = f.open || 0;
        uniforms.uWidth.value = f.width || 0;
        uniforms.uRound.value = f.round || 0;
        uniforms.uClosure.value = f.closure || 0;
        uniforms.uEnergy.value = energy;
        uniforms.uBlink.value = s.reduceMotion ? 0 : blink;
        uniforms.uBrow.value = sBrow;
        uniforms.uAsymBrow.value = sAsym;
        uniforms.uSmile.value = sSmile;
        uniforms.uSquint.value = sSquint;
        uniforms.uListen.value = sListen;
        uniforms.uThink.value = sThink;
        uniforms.uNod.value = sNod;
        uniforms.uTilt.value = sTilt;
        uniforms.uHandL.value = g.swingL;
        uniforms.uHandR.value = g.swingR;
        uniforms.uHandLiftL.value = g.liftL;
        uniforms.uHandLiftR.value = g.liftR;
        uniforms.uRingL.value = g.ringL;
        uniforms.uRingR.value = g.ringR;
        uniforms.uGold.value = g.gold;
        uniforms.uSpread.value = g.spread;
        uniforms.uGlyphId.value = g.glyphId;
        uniforms.uGlyphAlpha.value = g.glyphAlpha;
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
      canvas.addEventListener('webglcontextlost', onLost);
      raf = requestAnimationFrame(frame);

      return () => {
        disposed = true;
        if (gestureRef) gestureRef.current = null;
        cancelAnimationFrame(raf);
        window.removeEventListener('friday:log', onLog);
        window.removeEventListener('friday:state', onState);
        window.removeEventListener('friday:emotion', onEmotion);
        el.removeEventListener('wheel', onWheel);
        el.removeEventListener('pointerdown', onDown);
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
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
  }, [engine, gestureRef]);

  return (
    <div className={'hologram-layer' + (zoom > 1.04 ? ' pannable' : '')} ref={host}>
      {fallback && (
        <div className="art-fallback" role="img" aria-label="Static full-body F.R.I.D.A.Y. hologram">
          <img
            src={import.meta.env.BASE_URL + 'assets/friday-fullbody-holo.webp'}
            alt="F.R.I.D.A.Y. full-body hologram"
            style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${zoom})` }}
          />
        </div>
      )}
    </div>
  );
}
