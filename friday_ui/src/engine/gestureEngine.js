/**
 * Semantic Hand Gesture Engine for F.R.I.D.A.Y.
 * Built directly from "Baat-Cheet Mein Hand Gestures Ka Sahi Istemal" guide:
 *
 *   1. Open Palms Up   — honesty, welcome, explanations, questions
 *   2. Thumbs Up       — agreement, praise, informal confirmation (suppressed when formal/serious)
 *   3. Steepling Hands — confidence, strategy, deep thought, advice
 *   4. OK Sign         — precision, exactness, verified confirmation (suppressed when formal/serious)
 *   5. Fingers Crossed — hope, good luck, wishes (informal only)
 *   6. Palms Down      — calm, pause, reassure, conclude, control
 *   7. Point Focus     — gentle directional emphasis on a point/item (never aggressive)
 *   8. Expand / DrawIn — word-synced sizing ("bada" spreads outward, "chhota" draws inward)
 *
 * Enforces the Guide's Golden Rules:
 *   - Strike Zone: movements stay calm & natural between waist and shoulders.
 *   - Restraint & Cooldown: avoids over-gesturing / distracting constant shaking.
 *   - Formality / Culture safety: disables informal signs during serious/error replies.
 *   - Avoids Crossed Arms (defensive) & aggressive rapid motion completely.
 */

export const GESTURE_LABELS = {
  neutral: 'Neutral',
  open_palms: 'Open Palms',
  thumbs_up: 'Thumbs Up',
  steepling: 'Steepling',
  ok_sign: 'OK Sign',
  fingers_crossed: 'Fingers Crossed',
  palms_down: 'Palms Down',
  point_focus: 'Point Focus',
  expand_wide: 'Wide Span',
  draw_in: 'Focused Span',
};

// Shader glyph IDs mapped into FullHoloAvatar.jsx fragment shader
export const GESTURE_GLYPH_ID = {
  neutral: 0,
  open_palms: 1,
  thumbs_up: 2,
  steepling: 3,
  ok_sign: 4,
  fingers_crossed: 5,
  palms_down: 6,
  point_focus: 7,
  expand_wide: 1,
  draw_in: 3,
};

// Informal gestures suppressed on formal/serious/error messages (Guide Pages 6–7)
const INFORMAL_GESTURES = new Set(['thumbs_up', 'ok_sign', 'fingers_crossed']);
const HEAVY_EMOTIONS = new Set(['sad_down', 'tired_drained', 'anxious_worried', 'stressed', 'frustrated', 'crisis_support']);

// Subtle emotional micro-expression presets synced with core/emotional_intelligence.py
export const EMOTION_EXPRESSIONS = {
  calm:            { smile: 0.00, brow: 0.00, asym: 0.00, tilt: 0.00, nod: 0.00, gesture: '' },
  sad_down:        { smile: -0.14, brow: -0.14, asym: 0.00, tilt: 0.24, nod: -0.10, gesture: 'palms_down' },
  tired_drained:   { smile: -0.06, brow: -0.10, asym: 0.00, tilt: 0.20, nod: -0.08, gesture: 'palms_down' },
  anxious_worried: { smile: 0.02, brow: -0.08, asym: 0.14, tilt: 0.18, nod: 0.10, gesture: 'palms_down' },
  stressed:        { smile: -0.02, brow: -0.12, asym: 0.10, tilt: 0.10, nod: 0.08, gesture: 'palms_down' },
  frustrated:      { smile: -0.10, brow: -0.20, asym: 0.14, tilt: -0.08, nod: 0.06, gesture: 'steepling' },
  happy_excited:   { smile: 0.42, brow: 0.24, asym: 0.00, tilt: 0.18, nod: 0.18, gesture: 'open_palms' },
  grateful_warm:   { smile: 0.38, brow: 0.16, asym: 0.00, tilt: 0.24, nod: 0.16, gesture: 'open_palms' },
  playful:         { smile: 0.32, brow: 0.14, asym: 0.42, tilt: -0.22, nod: 0.10, gesture: '' },
  urgent:          { smile: -0.08, brow: 0.14, asym: 0.16, tilt: 0.00, nod: 0.14, gesture: 'point_focus' },
  hesitant:        { smile: 0.06, brow: 0.12, asym: 0.28, tilt: 0.22, nod: 0.08, gesture: 'open_palms' },
  crisis_support:  { smile: -0.10, brow: -0.14, asym: 0.00, tilt: 0.22, nod: 0.06, gesture: 'palms_down' },
};

const FORMAL_OR_SERIOUS_RE = /\b(error|failed|failure|critical|warning|danger|sorry|unfortunately|apolog|crash|loss|risk|breach|security alert|official|formal|meeting|legal|contract|gambhir|khatra|galti|nuksan|maaf|chinta|aupcharik)\b|त्रुटि|गंभीर|माफ़|खतरा|सुरक्षा/i;

const RULES = [
  {
    gesture: 'palms_down',
    priority: 10,
    re: /\b(calm|relax|pause|wait|stop|hold on|slow down|don't worry|no worries|conclusion|finally|in summary|to conclude|wrap up|shanti|shant|ruko|ruk jao|aaram|chinta mat|samapt|niskarsh|ant mein)\b|शांत|रुको|रुकिए|आराम|निष्कर्ष|समाप्त|चिंता मत/i,
    durationMs: 2600,
  },
  {
    gesture: 'fingers_crossed',
    priority: 9,
    re: /\b(good luck|best of luck|fingers crossed|all the best|hopefully|i hope|wish you|ummeed|asha|shubhkamn|bhagya|duaa|dua|paksh mein)\b|शुभकामना|उम्मीद|आशा|भाग्य/i,
    durationMs: 2400,
  },
  {
    gesture: 'thumbs_up',
    priority: 8,
    re: /\b(great job|well done|awesome|fantastic|excellent|good job|thumbs up|approved|all good|sounds good|shabash|badhiya|bahut achha|badiya|zabardast|sahi hai|bilkul sahi|sab theek|ho gaya)\b|शाबाश|बढ़िया|बहुत अच्छा|सब ठीक|हो गया|सही है/i,
    durationMs: 2200,
  },
  {
    gesture: 'ok_sign',
    priority: 7,
    re: /\b(exact|exactl?y|accurate|precision|verified|confirmed|optimal|spot on|perfect|100%|sateek|lajawab|shandar|pakka|\bokay\b|\bok\b)\b|सटीक|लाजवाब|शानदार|पुष्टि|पक्का/i,
    durationMs: 2100,
  },
  {
    gesture: 'expand_wide',
    priority: 6,
    re: /\b(big|large|huge|wide|massive|expand|increase|grow|everything|across|overall|bada|badi|bade|zyada|phail|badha|poora|pura|vishal)\b|बड़ा|बड़ी|बड़े|विशाल|ज्यादा|ज़्यादा|पूरा/i,
    durationMs: 2200,
  },
  {
    gesture: 'draw_in',
    priority: 6,
    re: /\b(small|tiny|compact|short|brief|narrow|reduce|concise|less|minimal|specifically|chhota|chhoti|chhote|kam|sankshipt|khas)\b|छोटा|छोटी|छोटे|संक्षिप्त|कम|सूक्ष्म/i,
    durationMs: 2200,
  },
  {
    gesture: 'steepling',
    priority: 5,
    re: /\b(strategy|plan|analyze|analysis|consider|recommend|advice|important|architecture|design|think|reason|step by step|soch|salah|mahatvapurna|yojana|rananiti|samajh)\b|योजना|रणनीति|सलाह|महत्वपूर्ण|विश्लेषण|सोच/i,
    durationMs: 2900,
  },
  {
    gesture: 'point_focus',
    priority: 4,
    re: /\b(look here|notice|firstly|first|step 1|key point|note that|here is|focus on|dekho|dhyan|yahan|pehla|mukhya)\b|देखो|ध्यान|यहाँ|मुख्य|पहला/i,
    durationMs: 2100,
  },
  {
    gesture: 'open_palms',
    priority: 3,
    re: /\b(hello|hey|hi|namaste|welcome|how can i|what's up|what is|explain|let me|happy to|glad to|help|swagat|madad|batao|bataun|kaise|kya)\b|नमस्ते|स्वागत|मदद|कैसे|क्या|समझा/i,
    durationMs: 2400,
  },
];

// Target calm, natural kinematics per gesture (strictly within waist→shoulder Strike Zone)
// swingL/R > 0 swings outward away from hips; liftL/R > 0 lifts toward chest; < 0 settles softly down.
// spread > 0 opens hands apart ("bada"), < 0 draws gently inward ("chhota"/steepling).
export const GESTURE_TARGETS = {
  neutral:         { swingL: 0.00, swingR: 0.00, liftL: 0.00, liftR: 0.00, ringL: 0.00, ringR: 0.00, gold: 0.00, spread: 0.00, brow: 0.00, asym: 0.00, smile: 0.00, tilt: 0.00, nod: 0.00 },
  open_palms:      { swingL: 0.85, swingR: 0.85, liftL: 0.65, liftR: 0.65, ringL: 0.85, ringR: 0.85, gold: 0.45, spread: 0.45, brow: 0.38, asym: 0.00, smile: 0.48, tilt: 0.28, nod: 0.14 },
  thumbs_up:       { swingL: 0.18, swingR: 0.90, liftL: 0.15, liftR: 0.88, ringL: 0.18, ringR: 1.00, gold: 0.85, spread: 0.12, brow: 0.32, asym: 0.10, smile: 0.60, tilt: 0.22, nod: 0.26 },
  steepling:       { swingL: 0.28, swingR: 0.28, liftL: 0.72, liftR: 0.72, ringL: 0.78, ringR: 0.78, gold: 0.92, spread: -0.42, brow: 0.12, asym: 0.78, smile: 0.14, tilt: -0.34, nod: 0.08 },
  ok_sign:         { swingL: 0.16, swingR: 0.78, liftL: 0.18, liftR: 0.78, ringL: 0.20, ringR: 0.98, gold: 0.72, spread: 0.08, brow: 0.26, asym: 0.24, smile: 0.44, tilt: 0.18, nod: 0.22 },
  fingers_crossed: { swingL: 0.34, swingR: 0.72, liftL: 0.38, liftR: 0.82, ringL: 0.32, ringR: 0.94, gold: 0.88, spread: -0.10, brow: 0.30, asym: 0.16, smile: 0.50, tilt: 0.30, nod: 0.10 },
  palms_down:      { swingL: 0.62, swingR: 0.62, liftL: -0.48, liftR: -0.48, ringL: 0.72, ringR: 0.72, gold: 0.35, spread: 0.30, brow: -0.05, asym: 0.00, smile: 0.12, tilt: 0.04, nod: -0.16 },
  point_focus:     { swingL: 0.12, swingR: 0.80, liftL: 0.10, liftR: 0.74, ringL: 0.14, ringR: 0.96, gold: 0.68, spread: 0.10, brow: 0.22, asym: 0.42, smile: 0.16, tilt: -0.14, nod: 0.20 },
  expand_wide:     { swingL: 1.00, swingR: 1.00, liftL: 0.52, liftR: 0.52, ringL: 0.92, ringR: 0.92, gold: 0.52, spread: 0.85, brow: 0.34, asym: 0.00, smile: 0.30, tilt: 0.12, nod: 0.10 },
  draw_in:         { swingL: 0.18, swingR: 0.18, liftL: 0.50, liftR: 0.50, ringL: 0.72, ringR: 0.72, gold: 0.55, spread: -0.60, brow: 0.14, asym: 0.35, smile: 0.18, tilt: -0.18, nod: 0.12 },
};

export const PREVIEW_SEQUENCE = [
  'open_palms',
  'steepling',
  'thumbs_up',
  'ok_sign',
  'palms_down',
  'expand_wide',
  'draw_in',
  'fingers_crossed',
  'point_focus',
];

/**
 * Classify spoken text (English, Hinglish, Hindi Devanagari) into a single
 * respectful, natural gesture from the guide.
 */
export function classifyGestureFromText(text = '', { formal = false } = {}) {
  const s = String(text || '').trim();
  if (!s) return { gesture: 'neutral', confidence: 0, durationMs: 0, suppressed: false };

  const isSerious = Boolean(formal || FORMAL_OR_SERIOUS_RE.test(s));
  let best = null;
  for (const rule of RULES) {
    if (rule.re.test(s)) {
      if (isSerious && INFORMAL_GESTURES.has(rule.gesture)) {
        // Respect Guide Pages 6–7: swap informal cues for composed open/steepling/calm pose
        continue;
      }
      if (!best || rule.priority > best.priority) best = rule;
    }
  }
  if (!best) {
    if (isSerious) {
      return { gesture: 'steepling', confidence: 0.45, durationMs: 2200, suppressed: true };
    }
    if (s.includes('?')) {
      return { gesture: 'open_palms', confidence: 0.55, durationMs: 2200, suppressed: false };
    }
    return { gesture: 'neutral', confidence: 0, durationMs: 0, suppressed: false };
  }
  return {
    gesture: best.gesture,
    confidence: Math.min(1, 0.55 + best.priority * 0.04),
    durationMs: best.durationMs,
    suppressed: isSerious,
  };
}

/**
 * Critically damped 2nd-order spring step (zero overshoot, silky human easing).
 */
export function stepSpring(value, velocity, target, omega, dt) {
  const h = Math.max(0.001, Math.min(0.05, Number(dt) || 1 / 60));
  const w = Math.max(0.5, Number(omega) || 5.0);
  const x = value - target;
  const e = Math.exp(-w * h);
  const nextX = (x + (velocity + w * x) * h) * e;
  const nextV = (velocity - (velocity + w * x) * w * h) * e;
  return [target + nextX, nextV];
}

/**
 * Stateful director combining semantic text cues, operational state (listening/thinking),
 * Golden Rule cooldown restraint, natural left-right asymmetry, and Strike Zone clamping.
 */
export class GestureDirector {
  constructor() {
    this.active = 'neutral';
    this.until = 0;
    this.lastChangeAt = -10000;
    this.cooldownMs = 700;
    this.previewIdx = 0;
    this.channels = {};
    for (const k of ['swingL', 'swingR', 'liftL', 'liftR', 'ringL', 'ringR', 'gold', 'spread', 'brow', 'asym', 'smile', 'tilt', 'nod']) {
      this.channels[k] = { x: 0, v: 0 };
    }
    this.glyphAlpha = { x: 0, v: 0 };
    this.displayGesture = 'neutral';
    this.beatSide = 1;
    this.nextBeatAt = 0;
    this.emotion = 'calm';
    this.emotionIntensity = 0;
    this.emotionUntil = 0;
  }

  /** Apply a live emotional state received from Python backend with gentle decay. */
  setEmotion(emotion, intensity = 0.7, nowMs = 0, durationMs = 14000) {
    const key = EMOTION_EXPRESSIONS[emotion] ? emotion : 'calm';
    this.emotion = key;
    this.emotionIntensity = key === 'calm' ? 0 : Math.max(0, Math.min(1, Number(intensity) || 0.7));
    this.emotionUntil = key === 'calm' ? 0 : nowMs + Math.max(2000, durationMs);
    const cue = EMOTION_EXPRESSIONS[key].gesture;
    if (cue && this.active === 'neutral' && this.emotionIntensity >= 0.45) {
      this.active = cue;
      this.until = nowMs + 2800;
      this.lastChangeAt = nowMs;
      this.displayGesture = cue;
    }
    return key;
  }

  /** Trigger a specific gesture manually (e.g., button or test hook). */
  trigger(gesture, nowMs, durationMs = 2400) {
    const key = GESTURE_TARGETS[gesture] ? gesture : 'open_palms';
    this.active = key;
    this.until = nowMs + Math.max(800, durationMs);
    this.lastChangeAt = nowMs;
    this.displayGesture = key;
    return key;
  }

  /** Cycle through the guide's positive gesture set for quick user preview. */
  cyclePreview(nowMs) {
    const g = PREVIEW_SEQUENCE[this.previewIdx % PREVIEW_SEQUENCE.length];
    this.previewIdx += 1;
    return this.trigger(g, nowMs, 2500);
  }

  /** React to a spoken assistant reply line while respecting cooldown restraint. */
  onAssistantText(text, nowMs, opts = {}) {
    const isHeavy = HEAVY_EMOTIONS.has(this.emotion);
    const formal = Boolean(opts.formal || isHeavy);
    const res = classifyGestureFromText(text, { ...opts, formal });
    if (res.gesture === 'neutral') return 'neutral';
    // When comforting a sad/tired/anxious/crisis user, prefer gentle palms_down over analytical steepling
    const chosen = (isHeavy && res.suppressed && res.gesture === 'steepling' && this.emotion !== 'frustrated')
      ? 'palms_down'
      : res.gesture;
    if (chosen !== this.active && nowMs - this.lastChangeAt < this.cooldownMs) {
      return this.active;
    }
    this.active = chosen;
    this.until = nowMs + res.durationMs;
    this.lastChangeAt = nowMs;
    this.displayGesture = chosen;
    return chosen;
  }

  /** Clear active semantic gesture gently (e.g., on Stop / Interrupt). */
  reset(nowMs) {
    this.active = 'neutral';
    this.until = nowMs;
  }

  /**
   * Advance all critically-damped springs by `dt` seconds.
   * Returns smooth bounded channel values in Strike Zone range.
   */
  update({ nowMs, dt, t, speaking = false, energy = 0, listening = false, thinking = false, reduceMotion = false }) {
    if (reduceMotion) {
      for (const ch of Object.values(this.channels)) { ch.x = 0; ch.v = 0; }
      this.glyphAlpha.x = 0; this.glyphAlpha.v = 0;
      return {
        gesture: 'neutral', glyphId: 0, glyphAlpha: 0,
        swingL: 0, swingR: 0, liftL: 0, liftR: 0,
        ringL: 0, ringR: 0, gold: 0, spread: 0,
        brow: 0, asym: 0, smile: 0, tilt: 0, nod: 0,
      };
    }

    // Expire explicit gesture softly once its phrase window finishes
    if (this.active !== 'neutral' && nowMs > this.until) {
      this.active = 'neutral';
    }
    if (this.emotion !== 'calm' && nowMs > this.emotionUntil) {
      this.emotion = 'calm';
      this.emotionIntensity = 0;
    }
    const emoBias = EMOTION_EXPRESSIONS[this.emotion] || EMOTION_EXPRESSIONS.calm;
    const emoW = this.emotionIntensity;

    // Resolve operational fallback posture when no explicit phrase gesture is active
    let effective = this.active;
    if (effective === 'neutral') {
      if (thinking) effective = 'steepling';
      else if (listening) effective = 'open_palms';
    }

    const base = GESTURE_TARGETS[effective] || GESTURE_TARGETS.neutral;
    const isExplicit = this.active !== 'neutral';
    const scale = isExplicit ? 1.0 : (thinking ? 0.62 : listening ? 0.34 : 0.0);

    // Golden Rule: restrained alternating speech beats only when energy is meaningful
    if (speaking && energy > 0.16 && t > this.nextBeatAt) {
      this.beatSide = -this.beatSide;
      this.nextBeatAt = t + 1.15 + ((Math.sin(t * 3.7) * 0.5 + 0.5) * 0.75);
    }
    const talkCadence = speaking ? Math.min(1, energy * 1.15) : 0;
    const beatL = talkCadence * (this.beatSide > 0 ? 0.38 : 0.14);
    const beatR = talkCadence * (this.beatSide < 0 ? 0.38 : 0.14);
    // Gentle organic idle breathing sway (very calm — never distracting!)
    const idleL = Math.sin(t * 0.72) * 0.07;
    const idleR = Math.sin(t * 0.68 + 1.15) * 0.07;
    const spreadShift = base.spread * scale * 0.22;

    const goals = {
      swingL: Math.max(-0.22, Math.min(1.0, base.swingL * scale + beatL + idleL + spreadShift)),
      swingR: Math.max(-0.22, Math.min(1.0, base.swingR * scale + beatR + idleR + spreadShift)),
      // Waist-to-shoulder Strike Zone clamp: [-0.60, +1.00]
      liftL:  Math.max(-0.60, Math.min(1.0, base.liftL * scale + beatL * 0.65 + Math.sin(t * 0.95) * 0.04)),
      liftR:  Math.max(-0.60, Math.min(1.0, base.liftR * scale + beatR * 0.65 + Math.sin(t * 0.92 + 0.8) * 0.04)),
      ringL:  Math.max(0.0, Math.min(1.0, Math.max(base.ringL * scale, talkCadence * 0.42, listening ? 0.22 : 0))),
      ringR:  Math.max(0.0, Math.min(1.0, Math.max(base.ringR * scale, talkCadence * 0.42, listening ? 0.22 : 0))),
      gold:   Math.max(0.0, Math.min(1.0, base.gold * scale)),
      spread: Math.max(-0.85, Math.min(0.85, base.spread * scale)),
      brow:   Math.max(-0.28, Math.min(0.78, base.brow * scale + emoBias.brow * emoW)),
      asym:   Math.max(0.0, Math.min(1.0, base.asym * scale + emoBias.asym * emoW)),
      smile:  Math.max(-0.22, Math.min(0.88, (emoBias.smile < 0 ? 0 : base.smile * scale) + emoBias.smile * emoW)),
      tilt:   Math.max(-0.65, Math.min(0.65, base.tilt * scale + emoBias.tilt * emoW)),
      nod:    Math.max(-0.45, Math.min(0.55, base.nod * scale + emoBias.nod * emoW)),
    };

    // Slightly softer frequency on release than attack for authentic human follow-through
    for (const key of Object.keys(goals)) {
      const ch = this.channels[key];
      const omega = Math.abs(goals[key]) >= Math.abs(ch.x) ? 5.6 : 3.9;
      const [nx, nv] = stepSpring(ch.x, ch.v, goals[key], omega, dt);
      ch.x = nx;
      ch.v = nv;
    }

    const wantGlyph = isExplicit ? 1.0 : (thinking ? 0.72 : 0.0);
    const [ga, gv] = stepSpring(this.glyphAlpha.x, this.glyphAlpha.v, wantGlyph, wantGlyph > this.glyphAlpha.x ? 6.0 : 3.6, dt);
    this.glyphAlpha.x = Math.max(0, Math.min(1, ga));
    this.glyphAlpha.v = gv;
    if (effective !== 'neutral') this.displayGesture = effective;
    const shown = this.glyphAlpha.x > 0.08 ? this.displayGesture : 'neutral';

    return {
      gesture: shown,
      glyphId: GESTURE_GLYPH_ID[shown] || 0,
      glyphAlpha: this.glyphAlpha.x,
      swingL: this.channels.swingL.x,
      swingR: this.channels.swingR.x,
      liftL: this.channels.liftL.x,
      liftR: this.channels.liftR.x,
      ringL: this.channels.ringL.x,
      ringR: this.channels.ringR.x,
      gold: this.channels.gold.x,
      spread: this.channels.spread.x,
      brow: this.channels.brow.x,
      asym: this.channels.asym.x,
      smile: this.channels.smile.x,
      tilt: this.channels.tilt.x,
      nod: this.channels.nod.x,
    };
  }
}
