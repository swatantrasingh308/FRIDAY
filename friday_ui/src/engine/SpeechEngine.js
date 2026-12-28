import { VISEMES, clamp, smooth, visemeForChar, normalizeTrack, sampleTrack } from './visemes.js';
import { ClockSync, VisemeQueue } from './visemeClock.js';

// Asymmetric envelope tuned to spec: ~35 ms attack (speed ~28), ~80 ms release (speed ~12.5).
const ATTACK_SPEED = 28.0;
const RELEASE_SPEED = 12.5;
const NOISE_GATE = 0.014;

// Own one instance for the dashboard.
// Timing hierarchy:
//   1. Real timed visemes via rAF-polled calibrated ring buffer (VisemeQueue)
//   2. Measured assistant audio energy (Web Audio RMS — jaw open only)
//   3. Browser SpeechSynthesis boundary fallback (approximate)
export class SpeechEngine {
  constructor(onState = () => {}, onError = () => {}) {
    this.onState = onState;
    this.onError = onError;
    this.clock = new ClockSync();
    this.visemeQueue = new VisemeQueue(1024);
    this.frame = {
      open: 0,
      width: 0,
      round: 0,
      energy: 0,
      closure: 0,
      viseme: null,
      inputLevel: 0,
      measuredLevel: 0,
      hasMeasuredLevel: false,
      speaking: false,
      mode: 'idle',
    };
    this.target = { ...VISEMES.REST, energy: 0, viseme: null };
    this.token = 0;
    this.last = performance.now();
    this.externalUntil = 0;
    this.externalToken = 0;
    this.inputDecayAt = 0;
    this.raf = 0;
    this.tick = this.tick.bind(this);
    this.raf = requestAnimationFrame(this.tick);
  }

  setState(mode) {
    this.frame.mode = mode;
    this.frame.speaking = mode !== 'idle' && mode !== 'paused';
    this.onState(mode);
  }

  setViseme(v, energy) {
    const shape = VISEMES[v] || VISEMES.REST;
    this.target = {
      ...shape,
      closure: shape.closure ?? 0,
      viseme: v === 'REST' ? null : v,
      energy: clamp(energy ?? shape.open * 0.85),
    };
  }

  updateClockProbe(serverTimeSec, t0LocalMs, t1LocalMs) {
    return this.clock.updateFromProbe(serverTimeSec, t0LocalMs, t1LocalMs);
  }

  updateClockOneWay(serverTimeSec, localNowMs = performance.now()) {
    return this.clock.updateOneWay(serverTimeSec, localNowMs);
  }

  enqueueVisemeBatch(msg) {
    if (!msg?.frames?.length) return 0;
    const now = performance.now();
    if (Number.isFinite(msg.server_time) && msg.server_time > 0) {
      this.clock.updateOneWay(msg.server_time, now);
    }
    const added = this.visemeQueue.enqueueBatch(msg, this.clock, now);
    if (added > 0 && this.frame.mode !== 'external') {
      this.externalToken = this.token;
      this.setState('external');
    }
    return added;
  }

  clearVisemes() {
    this.visemeQueue.clear();
  }

  setInputLevel(level) {
    const v = clamp(Number(level) || 0, 0, 1);
    this.frame.inputLevel = v < NOISE_GATE ? 0 : v;
    this.frame.hasMeasuredLevel = true;
    this.inputDecayAt = performance.now() + 260;
  }

  tick(now) {
    const dt = Math.min(0.05, Math.max(0.001, (now - this.last) / 1000));
    this.last = now;

    if (this.inputDecayAt && now > this.inputDecayAt) {
      this.frame.inputLevel = smooth(this.frame.inputLevel, 0, dt, 10);
      if (this.frame.inputLevel < 0.005) {
        this.frame.inputLevel = 0;
        this.inputDecayAt = 0;
      }
    }

    if (this.frame.mode === 'tts') {
      const elapsed = (now - this.speechStart) / 1000;
      let pos = Math.floor(this.boundaryIndex + Math.max(0, (now - this.boundaryAt) / 1000) * this.cps);
      if (!this.hasBoundary) pos = Math.floor(elapsed * this.cps);
      pos = Math.min((this.text?.length || 1) - 1, Math.max(0, pos));
      const ch = this.text?.[pos] || '';
      const v = visemeForChar(ch);
      const isPause = v === 'REST';
      const pulse = isPause ? 0 : (0.76 + 0.24 * Math.sin(now * 0.022));
      this.setViseme(v, (VISEMES[v]?.open || 0) * pulse);
      this.frame.measuredLevel = this.target.energy;
      this.frame.hasMeasuredLevel = false;
    } else if (this.frame.mode === 'audio' && this.audio && !this.audio.paused) {
      const amp = this.amplitude();
      this.frame.measuredLevel = amp;
      this.frame.hasMeasuredLevel = true;
      if (this.track?.length) {
        const v = sampleTrack(this.track, this.audio.currentTime);
        this.setViseme(v, Math.max(amp, (VISEMES[v]?.open || 0) * 0.35));
      } else {
        // Spec §4: audio energy alone drives jaw opening ONLY — no fake sine width/round
        const gated = amp < NOISE_GATE ? 0 : amp;
        this.target = { open: gated * 0.88, width: 0, round: 0, energy: gated };
      }
    } else if (this.frame.mode === 'external') {
      // Sample the calibrated ring buffer directly inside rAF (zero setTimeout bursts).
      const queued = this.visemeQueue.sample(now);
      if (queued) {
        this.target = {
          open: queued.open,
          width: queued.width,
          round: queued.round,
          closure: queued.closure ?? 0,
          viseme: queued.viseme ?? null,
          energy: queued.energy,
        };
        this.frame.measuredLevel = queued.energy;
        this.frame.hasMeasuredLevel = true;
        this.externalUntil = now + Math.max(90, this.visemeQueue.lastHopMs * 2.4);
      } else if (this.externalUntil && now > this.externalUntil && this.visemeQueue.size === 0) {
        // Individual viseme expiry settles lips to REST without ending the whole utterance.
        this.setViseme('REST', 0);
        this.frame.measuredLevel = 0;
      }
    }

    // Asymmetric attack/release smoothing with crisp closure clamping for M/B/P.
    for (const k of ['open', 'width', 'round', 'energy', 'closure']) {
      const cur = this.frame[k] || 0;
      const tgt = this.target[k] || 0;
      const rising = Math.abs(tgt) > Math.abs(cur);
      const speed =
        k === 'closure' ? (rising ? 38 : 24) :
        k === 'energy' ? (rising ? ATTACK_SPEED : RELEASE_SPEED) :
        (rising ? 26 : 16);
      this.frame[k] = smooth(cur, tgt, dt, speed);
      if (Math.abs(this.frame[k]) < 0.001 && tgt === 0) this.frame[k] = 0;
    }
    this.frame.viseme = this.target.viseme ?? null;
    this.raf = requestAnimationFrame(this.tick);
  }

  amplitude() {
    if (!this.analyser || !this.samples) return 0;
    this.analyser.getFloatTimeDomainData(this.samples);
    let sum = 0;
    for (const n of this.samples) sum += n * n;
    const rms = Math.sqrt(sum / this.samples.length);
    return rms < NOISE_GATE ? 0 : clamp((rms - NOISE_GATE) * 5.8);
  }

  speak(text, { voiceName = '', rate = 1, pitch = 1, lang = 'en-IN' } = {}) {
    this.stop();
    if (!('speechSynthesis' in window) || !window.SpeechSynthesisUtterance) {
      this.onError('Speech synthesis is unavailable. Connect an audio provider.');
      return;
    }
    if (!text?.trim()) return;
    const token = ++this.token;
    const u = new SpeechSynthesisUtterance(text);
    u.rate = clamp(rate, 0.5, 2);
    u.pitch = clamp(pitch, 0.5, 1.8);
    u.lang = lang;
    const voice = speechSynthesis.getVoices().find((v) => v.name === voiceName);
    if (voice) u.voice = voice;
    this.text = text;
    this.cps = 12 * u.rate;
    this.hasBoundary = false;
    u.onstart = () => {
      if (token !== this.token) return;
      this.speechStart = this.boundaryAt = performance.now();
      this.boundaryIndex = 0;
      this.setState('tts');
    };
    u.onboundary = (e) => {
      if (token !== this.token || !Number.isFinite(e.charIndex)) return;
      this.hasBoundary = true;
      this.boundaryIndex = e.charIndex;
      this.boundaryAt = performance.now();
    };
    u.onend = () => {
      if (token === this.token) this.finish();
    };
    u.onerror = (e) => {
      if (token !== this.token) return;
      this.finish();
      if (!['canceled', 'interrupted'].includes(e.error)) {
        this.onError('Speech playback failed: ' + e.error);
      }
    };
    this.utterance = u;
    speechSynthesis.speak(u);
  }

  async playAudio(source, track = []) {
    this.stop();
    const token = ++this.token;
    const element = source instanceof HTMLMediaElement ? source : new Audio();
    this.audio = element;
    this.track = normalizeTrack(track);
    if (typeof source === 'string') {
      element.crossOrigin = 'anonymous';
      element.src = source;
    }
    if (source instanceof Blob) {
      this.objectURL = URL.createObjectURL(source);
      element.src = this.objectURL;
    }
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) {
        this.context ||= new AC();
        this.mediaSources ||= new WeakMap();
        let node = this.mediaSources.get(element);
        if (!node) {
          node = this.context.createMediaElementSource(element);
          this.mediaSources.set(element, node);
        }
        this.mediaNode = node;
        this.analyser = this.context.createAnalyser();
        this.analyser.fftSize = 1024;
        this.samples = new Float32Array(this.analyser.fftSize);
        node.connect(this.analyser);
        this.analyser.connect(this.context.destination);
        await this.context.resume();
      }
      if (token !== this.token) return;
      element.onended = () => { if (token === this.token) this.finish(); };
      element.onpause = () => {
        if (token === this.token && !element.ended && this.frame.mode === 'audio') {
          this.setViseme('REST', 0);
          this.setState('paused');
        }
      };
      element.onplay = () => {
        if (token === this.token) this.setState('audio');
      };
      element.onerror = () => {
        if (token === this.token) {
          this.finish();
          this.onError('Unable to load audio. Check URL and CORS.');
        }
      };
      await element.play();
      if (token === this.token) this.setState('audio');
    } catch (e) {
      if (token === this.token) {
        this.finish();
        this.onError('Audio playback could not start: ' + e.message);
      }
    }
  }

  beginExternal() {
    this.stop();
    this.externalToken = this.token;
    this.setState('external');
    return this.externalToken;
  }

  pushViseme(viseme, energy, durationMs = 160, utteranceToken = null) {
    if (utteranceToken !== null && utteranceToken !== this.externalToken) return;
    if (this.frame.mode !== 'external') this.beginExternal();
    this.setViseme(viseme, energy);
    this.frame.measuredLevel = clamp(energy ?? 0);
    this.frame.hasMeasuredLevel = true;
    this.externalUntil = performance.now() + Math.max(40, durationMs);
  }

  pushShape(open = 0, width = 0, round = 0, energy = 0, durationMs = 180, utteranceToken = null, closure = 0) {
    if (utteranceToken !== null && utteranceToken !== this.externalToken) return;
    if (this.frame.mode !== 'external') this.beginExternal();
    const e = clamp(energy, 0, 1);
    const op = clamp(open, 0, 1);
    this.target = {
      open: op,
      width: clamp(width, -0.5, 0.5),
      round: clamp(round, 0, 1),
      closure: clamp(closure || (e > 0.06 && op < 0.035 ? 1 : 0), 0, 1),
      viseme: null,
      energy: e,
    };
    this.frame.measuredLevel = e;
    this.frame.hasMeasuredLevel = true;
    this.externalUntil = performance.now() + Math.max(40, durationMs);
  }

  finish() {
    this.visemeQueue.clear();
    this.setViseme('REST', 0);
    this.frame.measuredLevel = 0;
    this.externalUntil = 0;
    this.setState('idle');
    this.releaseAudio();
  }

  releaseAudio() {
    if (this.audio) {
      this.audio.pause();
      this.audio.onended = null;
      this.audio.onpause = null;
      this.audio.onplay = null;
      this.audio.onerror = null;
      this.audio = null;
    }
    try {
      this.mediaNode?.disconnect();
      this.analyser?.disconnect();
    } catch {}
    this.mediaNode = null;
    this.analyser = null;
    this.samples = null;
    if (this.objectURL) {
      URL.revokeObjectURL(this.objectURL);
      this.objectURL = null;
    }
  }

  stop() {
    this.token++;
    this.externalToken = this.token;
    if (this.utterance) {
      window.speechSynthesis?.cancel();
      this.utterance = null;
    }
    this.finish();
  }

  dispose() {
    this.stop();
    cancelAnimationFrame(this.raf);
    this.context?.close();
  }
}
