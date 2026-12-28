// Calibrated Python↔WebView2 clock sync and rAF-polled viseme timeline buffer.
// Eliminates setTimeout bursts, timer-array slicing leaks, and wall-clock drift.

const clamp01 = (v) => Math.max(0, Math.min(1, Number.isFinite(v) ? v : 0));

export class ClockSync {
  constructor() {
    this.offsetMs = 0; // serverMs - localMs
    this.bestRttMs = Infinity;
    this.initialized = false;
  }

  /**
   * Update offset using NTP-style midpoint `(t0 + t1) / 2` from `/api/health`.
   * Rejects noisy high-RTT samples once initialized so jitter does not skew lip-sync.
   */
  updateFromProbe(serverTimeSec, t0LocalMs, t1LocalMs) {
    if (!Number.isFinite(serverTimeSec) || serverTimeSec <= 0) return false;
    const rtt = Math.max(0, t1LocalMs - t0LocalMs);
    const midpoint = (t0LocalMs + t1LocalMs) * 0.5;
    const sampleOffset = serverTimeSec * 1000 - midpoint;
    if (!this.initialized) {
      this.offsetMs = sampleOffset;
      this.bestRttMs = rtt;
      this.initialized = true;
      return true;
    }
    if (rtt <= this.bestRttMs * 2.5 + 15) {
      // Gently slew toward fresh server time while suppressing transient stalls.
      const weight = rtt <= this.bestRttMs ? 0.45 : 0.15;
      this.offsetMs += (sampleOffset - this.offsetMs) * weight;
      this.bestRttMs = Math.min(this.bestRttMs * 1.05, Math.max(rtt, 0.5));
      return true;
    }
    return false;
  }

  /**
   * Fallback one-way update from SSE `sync` or `viseme` payloads carrying `server_time`.
   * Only nudges the offset when already initialized or when RTT probe has not arrived.
   */
  updateOneWay(serverTimeSec, localNowMs) {
    if (!Number.isFinite(serverTimeSec) || serverTimeSec <= 0) return false;
    const sampleOffset = serverTimeSec * 1000 - localNowMs;
    if (!this.initialized) {
      this.offsetMs = sampleOffset;
      this.initialized = true;
      return true;
    }
    const delta = sampleOffset - this.offsetMs;
    // Ignore tiny one-way latency spikes; adapt only if clock genuinely drifted (>120 ms).
    if (Math.abs(delta) > 120) {
      this.offsetMs += delta * 0.25;
      return true;
    }
    return false;
  }

  serverSecToLocalMs(serverTimeSec) {
    return serverTimeSec * 1000 - this.offsetMs;
  }
}

export class VisemeQueue {
  constructor(maxEntries = 1024) {
    this.maxEntries = maxEntries;
    this.entries = [];
    this.activeTurnId = null;
    this.lastHopMs = 40;
  }

  get size() {
    return this.entries.length;
  }

  clear() {
    this.entries.length = 0;
    this.activeTurnId = null;
  }

  /**
   * Enqueue a viseme batch synced to the calibrated local clock.
   * Accepts batches of any length (no truncation). A new `turn_id` flushes prior speech.
   */
  enqueueBatch(msg, clock, localNowMs) {
    const frames = msg?.frames;
    if (!Array.isArray(frames) || frames.length === 0) return 0;

    const turnId = msg.turn_id ?? 0;
    if (this.activeTurnId !== null && turnId !== this.activeTurnId) {
      this.entries.length = 0;
    }
    this.activeTurnId = turnId;

    const hopMs = Math.max(20, Number(msg.hop || 0.04) * 1000);
    this.lastHopMs = hopMs;

    const originLocalMs =
      Number.isFinite(msg.at) && msg.at > 0 && clock
        ? clock.serverSecToLocalMs(msg.at)
        : localNowMs;

    // Never drop the single latest due frame, only stale backlog older than 1.5 hops.
    const cutoffMs = localNowMs - hopMs * 1.5;
    let added = 0;
    let lastStale = null;

    for (let i = 0; i < frames.length; i++) {
      const fr = frames[i] || {};
      const timeMs = originLocalMs + i * hopMs;
      const item = {
        timeMs,
        turnId,
        open: clamp01(fr.open),
        width: Math.max(-0.5, Math.min(0.5, Number.isFinite(fr.width) ? fr.width : 0)),
        round: clamp01(fr.round),
        energy: clamp01(fr.energy),
        closure: clamp01(fr.closure ?? (fr.energy > 0.06 && fr.open < 0.035 ? 1 : 0)),
        viseme: typeof fr.viseme === 'string' ? fr.viseme : null,
      };
      if (timeMs < cutoffMs) {
        lastStale = item;
        continue;
      }
      this.entries.push(item);
      added++;
    }

    if (added === 0 && lastStale) {
      // Batch arrived slightly late: keep only the most recent frame to prevent catch-up bursts.
      lastStale.timeMs = localNowMs;
      this.entries.push(lastStale);
      added = 1;
    }

    // Keep timeline sorted in case sequential chunks arrive slightly out of order.
    if (this.entries.length > 1) {
      let sorted = true;
      for (let i = 1; i < this.entries.length; i++) {
        if (this.entries[i].timeMs < this.entries[i - 1].timeMs) {
          sorted = false;
          break;
        }
      }
      if (!sorted) this.entries.sort((a, b) => a.timeMs - b.timeMs);
    }

    if (this.entries.length > this.maxEntries) {
      this.entries.splice(0, this.entries.length - this.maxEntries);
    }
    return added;
  }

  /**
   * Sample interpolated mouth shape at `localNowMs` inside rAF (zero timers).
   * Returns null when idle/expired beyond one tail hold window.
   */
  sample(localNowMs) {
    if (this.entries.length === 0) return null;

    // Advance past obsolete entries while retaining the active pair [0], [1] for interpolation.
    while (this.entries.length >= 2 && this.entries[1].timeMs <= localNowMs) {
      this.entries.shift();
    }

    const cur = this.entries[0];
    if (cur.timeMs > localNowMs) {
      // First upcoming frame is still in the future (e.g., jitter buffer lead).
      return null;
    }

    const next = this.entries[1];
    if (!next) {
      const age = localNowMs - cur.timeMs;
      const holdMs = Math.max(80, this.lastHopMs * 2.2);
      if (age > holdMs) {
        this.entries.length = 0;
        return null;
      }
      return cur;
    }

    const span = Math.max(1, next.timeMs - cur.timeMs);
    const t = Math.max(0, Math.min(1, (localNowMs - cur.timeMs) / span));
    return {
      timeMs: localNowMs,
      turnId: cur.turnId,
      open: cur.open + (next.open - cur.open) * t,
      width: cur.width + (next.width - cur.width) * t,
      round: cur.round + (next.round - cur.round) * t,
      energy: cur.energy + (next.energy - cur.energy) * t,
      closure: cur.closure + (next.closure - cur.closure) * t,
      viseme: t < 0.5 ? cur.viseme : next.viseme,
    };
  }
}
