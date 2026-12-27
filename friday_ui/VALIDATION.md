# Validation

- Production build: passed using Vite.
- Node test suite: 5/5 passed (viseme mapping, timeline sorting/sampling, smoothing, art fit, demo command).
- Chromium browser smoke test: passed, no console errors. Checked 1586×992 desktop and 390×844 mobile, real WebGL canvas, original portrait rendering, external timed-viseme speaking state, stop, settings dialog, command response, attachment add/remove, log clear and mobile overflow.
- Visually inspected idle and speaking frames: the approved portrait remained recognizable, mouth aperture changed, holographic accents were visible, panels remained readable.
- The last small pass centered the desktop header, improved the wake-word dialog label and made the optional test screenshot paths operating-system independent.
- Actual TTS voice choice, microphone permission, native backend playback and phoneme timing are environment-specific and must be verified on your own computer. No existing F.R.I.D.A.Y. repository was supplied, so no native assistant was modified.
