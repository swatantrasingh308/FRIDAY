// Pixel landmarks calibrated against the supplied 1586 x 992 original artwork,
// plus full Oculus 15-viseme and ARKit 52 blendshape mapping helpers for GLB rigs.
export const VISEMES = Object.freeze({
  REST: { open: 0, width: 0, round: 0, closure: 0 },
  MBP: { open: 0.02, width: -0.05, round: 0, closure: 1 },
  A: { open: 0.92, width: 0.13, round: 0.05, closure: 0 },
  E: { open: 0.39, width: 0.24, round: 0, closure: 0 },
  I: { open: 0.28, width: 0.34, round: 0, closure: 0 },
  O: { open: 0.68, width: -0.22, round: 0.82, closure: 0 },
  U: { open: 0.38, width: -0.32, round: 1, closure: 0 },
  FV: { open: 0.16, width: 0.1, round: 0, closure: 0.55 },
  L: { open: 0.32, width: 0.02, round: 0.1, closure: 0 },
  S: { open: 0.15, width: 0.18, round: 0, closure: 0 },
  TH: { open: 0.24, width: 0.06, round: 0, closure: 0 },
  CH: { open: 0.42, width: -0.12, round: 0.52, closure: 0 },
  R: { open: 0.32, width: -0.12, round: 0.4, closure: 0 },
  D: { open: 0.27, width: 0.08, round: 0, closure: 0 },
});

// Standard Oculus OVRLipSync 15-viseme keys for rigged GLB avatars.
export const OCULUS_VISEMES = Object.freeze([
  'sil', 'PP', 'FF', 'TH', 'DD', 'kk', 'CH', 'SS', 'nn', 'RR', 'aa', 'E', 'ih', 'oh', 'ou',
]);

export const clamp = (n, min = 0, max = 1) => Math.max(min, Math.min(max, n));
export const smooth = (a, b, dt, speed = 15) => a + (b - a) * (1 - Math.exp(-Math.max(0, dt) * speed));

export function visemeForChar(char = '') {
  const c = char.toLowerCase();
  if (/[म्बपबम]/u.test(c) || /[bmp]/.test(c)) return 'MBP';
  if (/[aअआा]/u.test(c)) return 'A';
  if (/[eएऐेै]/u.test(c)) return 'E';
  if (/[iyइईिी]/u.test(c)) return 'I';
  if (/[oऑओऔोौ]/u.test(c)) return 'O';
  if (/[uwउऊुू]/u.test(c)) return 'U';
  if (/[fvफ़वफ]/u.test(c)) return 'FV';
  if (/[lल]/u.test(c)) return 'L';
  if (/[szसशष]/u.test(c)) return 'S';
  if (/[rर]/u.test(c)) return 'R';
  if (/[jcgचज]/u.test(c)) return 'CH';
  if (/\s|[.,!?;:।]/u.test(c) || !c) return 'REST';
  return 'D';
}

export function normalizeTrack(track = []) {
  return track
    .filter((v) => Number.isFinite(v.time) && v.time >= 0 && Object.hasOwn(VISEMES, v.viseme))
    .map((v) => ({ time: v.time, viseme: v.viseme }))
    .sort((a, b) => a.time - b.time);
}

export function sampleTrack(track, t) {
  let lo = 0;
  let hi = track.length - 1;
  let at = -1;
  while (lo <= hi) {
    const m = (lo + hi) >> 1;
    if (track[m].time <= t) {
      at = m;
      lo = m + 1;
    } else hi = m - 1;
  }
  return at < 0 ? 'REST' : track[at].viseme;
}

/**
 * Derive normalized Oculus 15-viseme weights from a live speech frame.
 * Works both with explicit viseme hints (`frame.viseme`) and continuous
 * formant-driven parameters (`open`, `width`, `round`, `closure`, `energy`).
 */
export function frameToOculusWeights(frame = {}) {
  const out = {};
  for (const k of OCULUS_VISEMES) out[k] = 0;
  if (!frame.speaking) {
    out.sil = 1;
    return out;
  }
  const open = clamp(frame.open || 0);
  const width = clamp(frame.width ?? 0, -0.5, 0.5) * 2; // normalize -1..+1
  const round = clamp(frame.round || 0);
  const energy = clamp(frame.energy || 0);
  const closure = clamp(frame.closure ?? (energy > 0.06 && open < 0.035 ? 1 : 0));

  const tag = String(frame.viseme || '').toUpperCase();
  if (tag === 'MBP' || tag === 'PP') {
    out.PP = Math.max(0.75, closure);
    return out;
  }
  if (tag === 'FV' || tag === 'FF') {
    out.FF = 0.8;
    return out;
  }
  if (tag === 'TH') { out.TH = 0.72; return out; }
  if (tag === 'D' || tag === 'TD' || tag === 'DD') { out.DD = 0.7; return out; }
  if (tag === 'K' || tag === 'KK') { out.kk = 0.7; return out; }
  if (tag === 'CH') { out.CH = 0.76; return out; }
  if (tag === 'S' || tag === 'SS') { out.SS = 0.72; return out; }
  if (tag === 'L' || tag === 'NN') { out.nn = 0.7; return out; }
  if (tag === 'R' || tag === 'RR') { out.RR = 0.68; return out; }
  if (tag === 'A' || tag === 'AA') { out.aa = clamp(Math.max(0.45, open)); return out; }
  if (tag === 'E') { out.E = clamp(Math.max(0.4, open)); return out; }
  if (tag === 'I' || tag === 'IH') { out.ih = 0.78; return out; }
  if (tag === 'O' || tag === 'OH') { out.oh = clamp(Math.max(0.45, open)); return out; }
  if (tag === 'U' || tag === 'OU') { out.ou = clamp(Math.max(0.45, round)); return out; }

  if (energy < 0.025 && open < 0.03) {
    out.sil = 1;
    return out;
  }
  if (closure > 0.65) {
    out.PP = closure;
    return out;
  }
  if (round > 0.25 && width < -0.05) {
    const oShare = clamp(open * 1.15);
    out.oh = round * oShare;
    out.ou = round * (1 - oShare * 0.75);
  } else if (open > 0.56) {
    out.aa = open;
  } else if (width > 0.22) {
    if (open > 0.3) out.E = clamp(open * 1.05 + width * 0.25);
    else out.ih = clamp(width * 0.9 + open * 0.3);
  } else if (open > 0.14 && open <= 0.32 && energy > 0.04) {
    out.SS = clamp((0.36 - open) * 2.1);
    out.DD = clamp(open * 0.7);
  } else {
    out.aa = open * 0.65;
    out.E = Math.max(0, width) * 0.35;
  }
  const sum = Object.values(out).reduce((a, b) => a + b, 0);
  if (sum < 0.05) out.sil = 1;
  return out;
}

/**
 * Derive ARKit 52-compatible mouth/expression blendshape weights for realistic GLB models.
 */
export function frameToARKitWeights(frame = {}, state = {}) {
  const open = frame.speaking ? clamp(frame.open || 0) : 0;
  const width = frame.speaking ? clamp(frame.width ?? 0, -0.5, 0.5) * 2 : 0;
  const round = frame.speaking ? clamp(frame.round || 0) : 0;
  const energy = frame.speaking ? clamp(frame.energy || 0) : 0;
  const closure = frame.speaking ? clamp(frame.closure ?? (energy > 0.06 && open < 0.035 ? 1 : 0)) : 0;
  const spread = Math.max(0, width);
  const narrow = Math.max(0, -width);
  const motion = state.motion ?? 1;
  // Subtle emotion/energy coupling: energetic speech lifts cheeks & brows naturally without exaggerating.
  const expressiveness = clamp(energy * 0.65 + (state.wave || 0) * 0.55);
  const smileBase = 0.08 + (state.listen || 0) * 0.14 + (state.wave || 0) * 0.28 + expressiveness * 0.08;
  const smile = clamp(smileBase + spread * 0.34);
  const blink = clamp(state.blink || 0);
  const brow = clamp((0.06 + (state.listen || 0) * 0.18 + (state.think || 0) * 0.28) * motion + (state.wave || 0) * 0.2 + expressiveness * 0.16);
  const eyeX = clamp((state.eyeX || 0) / 8, -1, 1);
  const eyeY = clamp((state.eyeY || 0) / 8, -1, 1);
  const fvHint = String(frame.viseme || '').toUpperCase() === 'FV' || String(frame.viseme || '').toUpperCase() === 'FF';

  return {
    jawOpen: clamp(open * (1 - closure * 0.92) * 0.78),
    mouthClose: clamp(closure * 0.85),
    mouthPressLeft: clamp(closure * 0.65),
    mouthPressRight: clamp(closure * 0.65),
    mouthPucker: clamp(round * 0.72 + narrow * 0.25),
    mouthFunnel: clamp(round * Math.min(1, open * 1.4) * 0.75),
    mouthStretchLeft: clamp(spread * 0.45),
    mouthStretchRight: clamp(spread * 0.45),
    mouthSmileLeft: smile,
    mouthSmileRight: smile,
    mouthRollLower: fvHint ? 0.55 : clamp(closure * 0.18),
    mouthLowerDownLeft: clamp(open * 0.35 + (fvHint ? 0.22 : 0)),
    mouthLowerDownRight: clamp(open * 0.35 + (fvHint ? 0.22 : 0)),
    mouthUpperUpLeft: clamp(open * 0.22 + (fvHint ? 0.08 : 0)),
    mouthUpperUpRight: clamp(open * 0.22 + (fvHint ? 0.08 : 0)),
    cheekSquintLeft: clamp(smile * 0.38 + expressiveness * 0.1),
    cheekSquintRight: clamp(smile * 0.38 + expressiveness * 0.1),
    eyeBlinkLeft: blink,
    eyeBlinkRight: blink,
    eyeWideLeft: clamp(expressiveness * 0.12 * (1 - blink)),
    eyeWideRight: clamp(expressiveness * 0.12 * (1 - blink)),
    eyeLookOutLeft: Math.max(0, -eyeX),
    eyeLookInRight: Math.max(0, -eyeX),
    eyeLookInLeft: Math.max(0, eyeX),
    eyeLookOutRight: Math.max(0, eyeX),
    eyeLookUpLeft: Math.max(0, -eyeY),
    eyeLookUpRight: Math.max(0, -eyeY),
    eyeLookDownLeft: Math.max(0, eyeY),
    eyeLookDownRight: Math.max(0, eyeY),
    browInnerUp: brow,
    browOuterUpLeft: brow * 0.58,
    browOuterUpRight: brow * 0.58,
    browDownLeft: clamp((state.think || 0) * 0.26 * motion),
    browDownRight: clamp((state.think || 0) * 0.26 * motion),
  };
}
