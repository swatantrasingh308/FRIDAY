export const avatarVertex = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = vec4(position.xy, 0.0, 1.0);
  }
`;

export const avatarFragment = /* glsl */ `
  precision highp float;
  uniform sampler2D uArtwork;
  uniform vec2 uSize;
  uniform vec2 uSourceSize;
  uniform vec4 uCrop;         // x, y, width, height in source pixels
  uniform vec2 uMouth;        // lip midpoint in source pixels
  uniform vec2 uEyeL;         // left eye center in source pixels
  uniform vec2 uEyeR;         // right eye center in source pixels
  uniform vec2 uFaceCenter;   // face center in source pixels
  uniform vec2 uProjector;    // projector center in source pixels
  uniform float uTime, uOpen, uWidth, uRound, uEnergy, uBlink, uEffects, uScan, uLightIntensity;
  varying vec2 vUv;

  float ellipse(vec2 p, vec2 center, vec2 radii) {
    return length((p - center) / max(radii, vec2(0.001)));
  }

  vec3 imageAt(vec2 p) {
    return texture2D(uArtwork, vec2(p.x / uSourceSize.x, 1.0 - p.y / uSourceSize.y)).rgb;
  }

  // Localized 2.5D shader deformation anchored to artGeometry.js coordinates.
  // Preserves exact identity, hairstyle, proportions, laboratory and projector.
  void main() {
    vec2 dims = uCrop.zw;
    float scale = min(uSize.x / dims.x, uSize.y / dims.y);
    vec2 offset = (uSize - dims * scale) * 0.5;
    vec2 screen = vec2(vUv.x, 1.0 - vUv.y) * uSize;
    vec2 q = (screen - offset) / scale;
    if (q.x < 0.0 || q.y < 0.0 || q.x > dims.x || q.y > dims.y) {
      gl_FragColor = vec4(0.027, 0.051, 0.078, 1.0);
      return;
    }

    vec2 p = q + uCrop.xy;
    vec2 src = p;

    // ── Mouth deformation: pinned surrounding skin, separate upper/lower lips ──
    vec2 d = p - uMouth;
    float openAmt = clamp(uOpen, 0.0, 1.0);
    float widthAmt = clamp(uWidth, -0.5, 0.5);
    float roundAmt = clamp(uRound, 0.0, 1.0);

    // Pin cheek/chin skin tightly outside the lip envelope
    float lipMask = 1.0 - smoothstep(0.32, 0.98, ellipse(p, uMouth, vec2(68.0, 34.0)));
    float centerWeight = exp(-pow(d.x / 40.0, 2.0));
    float lowerLip = smoothstep(-0.5, 10.5, d.y);
    float upperLip = 1.0 - smoothstep(-9.0, 1.0, d.y);

    // Soft localized jaw drop that settles cleanly to rest without shifting chin
    float jawMask = (1.0 - smoothstep(0.15, 1.0, ellipse(p, uMouth + vec2(0.0, 22.0), vec2(52.0, 26.0)))) * smoothstep(2.0, 22.0, d.y);

    src.y -= lipMask * centerWeight * (lowerLip * openAmt * 12.5 - upperLip * openAmt * 3.8);
    src.y -= jawMask * centerWeight * openAmt * 2.8;
    src.x -= d.x * lipMask * (widthAmt * 0.30 - roundAmt * 0.18);

    // ── Eyelid blink: upper lid does most of the movement, iris stays stable ──
    for (int i = 0; i < 2; i++) {
      vec2 eye = i == 0 ? uEyeL : uEyeR;
      vec2 ed = p - eye;
      // Weight upper lid strongly so lower lid and highlights stay grounded
      float upperWeight = smoothstep(8.0, -14.0, ed.y);
      float eMask = (1.0 - smoothstep(0.28, 1.0, ellipse(p, eye, vec2(40.0, 19.0)))) * (0.28 + 0.72 * upperWeight);
      src.y = eye.y + (src.y - eye.y) * (1.0 + uBlink * eMask * 2.35);
    }

    vec3 color = imageAt(src);

    // ── Subtle shaded mouth aperture + understated upper teeth ──
    float rx = 42.0 * (1.0 + widthAmt * 0.36 - roundAmt * 0.20);
    float halfH = max(0.01, openAmt * 9.2);
    float cavity = ellipse(p, uMouth + vec2(0.0, openAmt * 2.8), vec2(rx, halfH));
    float aperture = (1.0 - smoothstep(0.68, 1.0, cavity)) * smoothstep(0.06, 0.24, openAmt);

    // Graduated dark interior (darker at center/corners, subtle warm lip bounce)
    float depthShade = clamp(1.0 - abs(d.y - openAmt * 2.2) / max(halfH, 0.01), 0.0, 1.0);
    vec3 inner = mix(vec3(0.085, 0.032, 0.035), vec3(0.155, 0.056, 0.052), depthShade * 0.65);

    // Understated upper teeth visible only on more open shapes
    float teethReveal = smoothstep(0.24, 0.55, openAmt);
    float toothBand = (1.0 - smoothstep(0.24, 0.52, abs(d.x) / max(rx, 0.001)))
      * smoothstep(-halfH * 0.88, -halfH * 0.58, d.y)
      * (1.0 - smoothstep(-halfH * 0.32, -halfH * 0.12, d.y));
    inner = mix(inner, vec3(0.68, 0.62, 0.56), toothBand * teethReveal * 0.36);

    color = mix(color, inner, aperture * 0.86);

    // Subtle soft lip dimming during rest-to-blink? No: keep lip line crisp & intact.
    // Very slight upper-lid shadow during peak blink
    for (int i = 0; i < 2; i++) {
      vec2 eye = i == 0 ? uEyeL : uEyeR;
      float lidShade = (1.0 - smoothstep(0.25, 0.95, ellipse(p, eye + vec2(0.0, -3.0), vec2(38.0, 14.0)))) * uBlink;
      color *= (1.0 - lidShade * 0.18);
    }

    // ── Clipped internal holographic light effects ──
    float faceMask = 1.0 - smoothstep(0.72, 1.06, ellipse(p, uFaceCenter + vec2(0.0, 16.0), vec2(215.0, 315.0)));
    float neckMask = 1.0 - smoothstep(0.35, 1.0, ellipse(p, vec2(uFaceCenter.x, 635.0), vec2(125.0, 115.0)));
    float shoulderMask = 1.0 - smoothstep(0.38, 1.0, ellipse(p, vec2(uProjector.x + 18.0, 712.0), vec2(360.0, 108.0)));
    float volume = max(max(faceMask, neckMask * 0.9), shoulderMask * 0.7);

    // Exclude center eye/mouth/nostril region from harsh glints
    float coreQuiet = 1.0 - 0.65 * (1.0 - smoothstep(0.45, 1.0, ellipse(p, vec2(uFaceCenter.x, 425.0), vec2(115.0, 125.0))));

    // Travelling cyan glints along wireframe lines (detect high-luma cyan edge pixels)
    float edgeCyan = clamp((color.b - color.r * 0.65) * 1.4, 0.0, 1.0);
    float wireWave = pow(max(0.0, sin(p.y * 0.065 + p.x * 0.028 - uTime * 1.9)), 6.0);
    float cyanGlint = edgeCyan * wireWave * volume * coreQuiet;

    // Gold pulses rising smoothly from projector base through neck/collar, fading near jaw
    float riseMask = smoothstep(515.0, 695.0, p.y) * max(neckMask, shoulderMask);
    float goldPulse = pow(max(0.0, sin((p.y * 0.055) + uTime * 2.1)), 5.0) * riseMask;

    // Occasional faint vertical scan crossing the hologram
    float scanY = 85.0 + mod(uTime * 46.0, 690.0);
    float scan = exp(-pow((p.y - scanY) / 14.0, 2.0)) * volume;
    float micro = pow(max(0.0, sin(p.y * 0.50 - uTime * 1.5)), 16.0) * 0.028;

    float li = max(0.0, uLightIntensity);
    color += uEffects * li * (
      uScan * volume * (vec3(0.028, 0.115, 0.16) * scan + vec3(0.015, 0.045, 0.068) * micro) +
      vec3(0.08, 0.28, 0.36) * cyanGlint * (0.28 + uEnergy * 0.65) +
      vec3(0.28, 0.15, 0.03) * goldPulse * (0.16 + uEnergy * 0.42)
    );

    // Subtle speech-coupled illumination on collar/cheek edges without flashing face
    float rimMask = clamp(volume * (1.0 - smoothstep(0.0, 0.62, 1.0 - faceMask) * 0.3), 0.0, 1.0) * coreQuiet;
    color += uEffects * vec3(0.05, 0.17, 0.21) * rimMask * uEnergy * 0.22;
    color += uEffects * vec3(0.26, 0.13, 0.028) * shoulderMask * uEnergy * 0.20;

    // Edge vignette blending stage smoothly into #070d14
    float vx = smoothstep(0.0, 0.06, vUv.x) * smoothstep(1.0, 0.94, vUv.x);
    float vy = smoothstep(0.0, 0.05, vUv.y) * smoothstep(1.0, 0.96, vUv.y);
    color = mix(vec3(0.027, 0.051, 0.078), color, vx * vy);

    gl_FragColor = vec4(clamp(color, 0.0, 1.0), 1.0);
  }
`;
