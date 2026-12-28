import test from 'node:test';
import assert from 'node:assert/strict';
import {
  classifyGestureFromText,
  GestureDirector,
  stepSpring,
  GESTURE_GLYPH_ID,
} from '../src/engine/gestureEngine.js';

test('classifies PDF guide gestures in English, Hinglish, and Hindi Devanagari', () => {
  assert.equal(classifyGestureFromText('Hello Swat, how can I help you?').gesture, 'open_palms');
  assert.equal(classifyGestureFromText('नमस्ते, मैं आपकी कैसे मदद कर सकती हूँ?').gesture, 'open_palms');
  assert.equal(classifyGestureFromText('Shabash! Sab theek hai, great job.').gesture, 'thumbs_up');
  assert.equal(classifyGestureFromText('Let me analyze the plan and strategy step by step.').gesture, 'steepling');
  assert.equal(classifyGestureFromText('यह बिल्कुल सटीक और लाजवाब है।').gesture, 'ok_sign');
  assert.equal(classifyGestureFromText('Good luck, fingers crossed for the launch!').gesture, 'fingers_crossed');
  assert.equal(classifyGestureFromText('Please calm down and wait, in conclusion we are set.').gesture, 'palms_down');
  assert.equal(classifyGestureFromText('शांत रहिए और थोड़ा रुकिए।').gesture, 'palms_down');
  assert.equal(classifyGestureFromText('Look here at step 1, key point.').gesture, 'point_focus');
  assert.equal(classifyGestureFromText('Ye bahut bada aur wide architecture hai.').gesture, 'expand_wide');
  assert.equal(classifyGestureFromText('Isko chhota aur concise rakhte hain.').gesture, 'draw_in');
});

test('suppresses informal gestures (thumbs_up / ok_sign / fingers_crossed) in serious/formal replies', () => {
  const res1 = classifyGestureFromText('Critical error occurred, sorry — hope it recovers.');
  assert.notEqual(res1.gesture, 'fingers_crossed');
  assert.notEqual(res1.gesture, 'thumbs_up');
  assert.notEqual(res1.gesture, 'ok_sign');
  assert.equal(res1.suppressed, true);

  const res2 = classifyGestureFromText('Official legal contract verified and confirmed.', { formal: true });
  assert.equal(res2.gesture, 'steepling');
});

test('critically damped spring converges smoothly with zero overshoot', () => {
  let x = 0;
  let v = 0;
  let maxSeen = 0;
  for (let i = 0; i < 120; i++) {
    [x, v] = stepSpring(x, v, 1.0, 5.6, 1 / 60);
    if (x > maxSeen) maxSeen = x;
  }
  assert.ok(x > 0.99 && x <= 1.0001, `expected convergence near 1.0, got ${x}`);
  assert.ok(maxSeen <= 1.0001, `expected zero overshoot, got max ${maxSeen}`);
});

test('GestureDirector respects cooldown, Strike Zone bounds, and reduceMotion', () => {
  const d = new GestureDirector();
  assert.equal(d.onAssistantText('Great job, awesome!', 1000), 'thumbs_up');
  // Too soon (200ms < 700ms cooldown): keep previous gesture instead of jittering
  assert.equal(d.onAssistantText('Good luck!', 1200), 'thumbs_up');
  // After cooldown: transition allowed
  assert.equal(d.onAssistantText('Please calm down and wait.', 2000), 'palms_down');

  // Advance frames and confirm Strike Zone bounds + glyph ID mapping
  let out;
  for (let i = 0; i < 40; i++) {
    out = d.update({ nowMs: 2000 + i * 16, dt: 1 / 60, t: i / 60, speaking: true, energy: 0.7 });
  }
  assert.equal(out.gesture, 'palms_down');
  assert.equal(out.glyphId, GESTURE_GLYPH_ID.palms_down);
  assert.ok(out.liftL >= -0.65 && out.liftL <= 1.05, `liftL out of Strike Zone: ${out.liftL}`);
  assert.ok(out.swingR >= -0.25 && out.swingR <= 1.05, `swingR out of bounds: ${out.swingR}`);

  const quiet = d.update({ nowMs: 3000, dt: 1 / 60, t: 1.5, reduceMotion: true });
  assert.equal(quiet.gesture, 'neutral');
  assert.equal(quiet.glyphAlpha, 0);
  assert.equal(quiet.swingL, 0);
});

test('GestureDirector applies emotional expressions and suppresses thumbs_up when sad', () => {
  const d = new GestureDirector();
  d.setEmotion('sad_down', 0.9, 1000, 10000);
  assert.notEqual(d.onAssistantText('Great job, awesome!', 2000), 'thumbs_up');
  let sadOut;
  for (let i = 0; i < 45; i++) {
    sadOut = d.update({ nowMs: 2000 + i * 16, dt: 1 / 60, t: i / 60, speaking: false, energy: 0 });
  }
  assert.ok(sadOut.smile < 0, `expected softened/lower smile when sad, got ${sadOut.smile}`);
  assert.ok(sadOut.tilt > 0.1, `expected gentle head tilt when sad, got ${sadOut.tilt}`);

  d.setEmotion('happy_excited', 0.95, 5000, 10000);
  let happyOut;
  for (let i = 0; i < 55; i++) {
    happyOut = d.update({ nowMs: 5000 + i * 16, dt: 1 / 60, t: 2 + i / 60, speaking: true, energy: 0.4 });
  }
  assert.ok(happyOut.smile > 0.3, `expected warm smile when happy, got ${happyOut.smile}`);
});
