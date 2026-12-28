import test from 'node:test';
import assert from 'node:assert/strict';
import { ClockSync, VisemeQueue } from '../src/engine/visemeClock.js';
import { frameToARKitWeights, frameToOculusWeights } from '../src/engine/visemes.js';

test('ClockSync calibrates Python↔JS wall-clock skew and rejects huge RTT outliers', () => {
  const clock = new ClockSync();
  assert.equal(clock.updateFromProbe(102.505, 100000, 100010), true);
  assert.ok(Math.abs(clock.offsetMs - 2500) < 1, `expected ~2500ms offset, got ${clock.offsetMs}`);
  assert.ok(Math.abs(clock.serverSecToLocalMs(102.6) - 100100) < 1);
  assert.equal(clock.updateFromProbe(150.0, 101000, 106000), false);
  assert.ok(Math.abs(clock.offsetMs - 2500) < 1);
});

test('VisemeQueue keeps long batches (>32 frames), prevents bursts, and interrupts cleanly', () => {
  const clock = new ClockSync();
  clock.updateFromProbe(200.0, 100000, 100000);
  const q = new VisemeQueue();

  const frames = Array.from({ length: 80 }, (_, i) => ({
    open: i === 20 ? 0.02 : (i % 10) / 10,
    width: i === 30 ? -0.4 : 0.1,
    round: i === 30 ? 0.9 : 0,
    energy: i === 20 ? 0.5 : 0.4,
    closure: i === 20 ? 1 : 0,
  }));
  const added = q.enqueueBatch({ turn_id: 7, at: 200.0, hop: 0.04, frames }, clock, 100000);
  assert.equal(added, 80);

  const s20 = q.sample(100800);
  assert.ok(s20 && s20.closure > 0.95);
  const s75 = q.sample(103000);
  assert.ok(s75 && Math.abs(s75.open - 0.5) < 0.01);

  q.clear();
  const staleAdded = q.enqueueBatch({ turn_id: 8, at: 199.0, hop: 0.04, frames: frames.slice(0, 10) }, clock, 100000);
  assert.equal(staleAdded, 1);

  q.enqueueBatch({ turn_id: 9, at: 200.04, hop: 0.04, frames: [{ open: 0.8, width: 0, round: 0, energy: 0.7 }] }, clock, 100000);
  assert.equal(q.size, 1);
  assert.equal(q.activeTurnId, 9);
  q.clear();
  assert.equal(q.size, 0);
});

test('Oculus 15-viseme and ARKit mapping respect M/B/P closure and O/U rounding', () => {
  const mbpOculus = frameToOculusWeights({ speaking: true, open: 0.01, energy: 0.5, closure: 1 });
  assert.ok(mbpOculus.PP >= 0.9);
  const mbpArkit = frameToARKitWeights({ speaking: true, open: 0.5, energy: 0.6, closure: 1 });
  assert.ok(mbpArkit.mouthClose > 0.8 && mbpArkit.jawOpen < 0.06);

  const ouOculus = frameToOculusWeights({ speaking: true, open: 0.35, width: -0.35, round: 0.85, energy: 0.6 });
  assert.ok(ouOculus.ou > 0.25 || ouOculus.oh > 0.25);
  const ouArkit = frameToARKitWeights({ speaking: true, open: 0.35, width: -0.35, round: 0.85, energy: 0.6 });
  assert.ok(ouArkit.mouthPucker > 0.6);

  const silOculus = frameToOculusWeights({ speaking: false });
  assert.equal(silOculus.sil, 1);
});
