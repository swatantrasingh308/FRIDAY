# Antigravity implementation prompt — DIMISI F.R.I.D.A.Y.

You are implementing a UI-only upgrade to my existing F.R.I.D.A.Y. AI assistant. First inspect the existing repository, identify its frontend architecture and actual TTS, STT, command handling, plugin, memory, remote-control, screen-view and OS-skill interfaces. Do not replace functioning backend logic, credentials, Python services, models, or native processes.

Use the supplied Friday_UI_Kit as the visual reference and implementation source. Preserve the exact F.R.I.D.A.Y. hologram face and lab appearance from public/assets/friday-reference.png. Do not replace her face, hairstyle, palette, proportions or identity with another generated avatar. The JPEG/PNG screenshot is used only as the calibrated central-art texture. Recreate all controls as actual interactive components, not a flattened screenshot.

## Required visual implementation

- Preserve the DIMISI TECHNOLOGIES PVT LTD header, F.R.I.D.A.Y. title, live local clock, left control list, system panel, large center avatar, activity log, file upload, command input, speaking/listening controls and waveform.
- Copy HologramAvatar, HudRings, VoiceVisualizer, avatarShaders, artGeometry and SpeechEngine. Preserve reference coordinates exactly unless the artwork itself changes.
- Run one Three.js renderer; resize it with its container, cap device pixel ratio and dispose textures/geometry/listeners on unmount. Keep HUD layers pointer-transparent. Retain golden/cyan glow, gunmetal surfaces, restrained red panel borders and readable controls.
- Keep multiple arcs rotating at different speeds and in different directions. Animate tiny ticks, the base projector, localized energy/light within the hologram, and gentle blinking. Do not rotate or warp the entire image when talking.
- Drive mouth from the existing audio output or timed speech visemes, not a random repeating loop. Use the artwork's localized shader deformation with independent open, width, rounding and smoothed transitions. Idle mouth should remain closed. Existing operating-system TTS can feed real viseme/energy events through the native bridge. If timing is unavailable, use the existing audio waveform, with browser text approximation as a fallback only.
- On interruption, stop/cancel the actual active TTS playback, streaming command and any mic session as appropriate and return the mouth/voice indicator to idle. Prevent double audio playback and overlapping responses.
- Ensure user-controlled motion settings and reduced motion. Preserve the central facial appearance with WebGL fallback. Treat this kit as 2.5D art (not a rigged 3D facial model); use true rigged morph targets only if a compatible asset is later supplied.

## Integration

Use src/FridayDashboard.jsx with the existing native/backend command adapter. See README.md and examples/IntegratedDashboard.jsx. If this is an existing React application, import the component and CSS directly. If this is PyQt/PySide/Electron/webview, serve the built frontend locally or use your secure existing app protocol and bridge native events. Inspect the actual repository first; choose the least invasive integration path.

Map controls to existing real services using onAction; return true only if handled. Provide real availability indicators, logs and feedback. Require user authorization for OS integrations and file operations. Do not simulate backend success or add placeholder claims. No hardcoded API secrets in frontend.

Connect one of:
1. onCommand returns text + playable audioUrl / audioBlob + actual timed visemes.
2. Existing TTS plays audio natively, and your bridge emits friday:viseme events, followed by end.
3. Browser TTS for local demo only.

Attach actual File objects to the existing command flow and use cancellation signals. Keep the current assistant personality and security behavior unchanged. Retain all existing features that are not represented in this demo by mapping them to real existing service APIs.

## Acceptance criteria

1. App opens in the current desktop environment; avatar matches supplied concept.
2. Header/side panels/log/files/input are real UI, responsive, and visually faithful.
3. Speaking lips change shape and settle smoothly only while speech is active.
4. Arc rings, projection base and internal hologram motion are independently animated.
5. Voice state reflects real playback/recognition, and stop interrupts it.
6. Existing backend, native voice, memory and plugins keep functioning; no unrelated regressions.
7. Production build and provided tests pass. Perform actual visual and lip-sync tests using the original assistant's TTS. Report any limitation, including lack of phoneme timings or a platform without WebGL.
8. Present a concise file-level change summary and list any manual-only integrations.

Do not claim the UI was integrated until you have actually inspected and modified the existing project and verified it. If a provider or asset is missing, use the visible fallback and clearly report it.
