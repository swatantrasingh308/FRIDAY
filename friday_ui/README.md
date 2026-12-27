# DIMISI F.R.I.D.A.Y. — holographic assistant UI kit

A complete React + Three.js desktop UI component starter built around the **exact F.R.I.D.A.Y. concept artwork** from your approved design. The dashboard creates real interactive controls rather than displaying the screenshot as a static interface. Only the central artwork region is sampled from that image; the panels, title, controls, time, logs, file chooser, command form and visualizer are actual components.

## Run (Windows / macOS / Linux)

Requires Node.js 20.19+ or 22.12+ and npm. Node 24 was used for this build. A modern Chromium/Edge browser with WebGL2 is recommended.

```bash
npm ci
npm run dev
```

Open the local URL printed by Vite, normally http://127.0.0.1:5173. Type **system status**, **hello**, **repeat Hello boss**, or open **Assistant Settings → Test Voice & Lip Sync**. The demo uses the available system/browser TTS voice. Choose an Indian English or Hindi voice in Settings if it is installed; the latter depends on your operating system/browser. For actual recorded audio synchronization, attach an MP3/WAV/OGG and click its play icon.

For a production-style build:

```bash
npm run build
npm run preview
```

A prebuilt `dist/` is included. To preview that without installing dependencies, serve it through a local HTTP server:

```bash
python -m http.server 4173 --bind 127.0.0.1 --directory dist
```

Open http://127.0.0.1:4173. Don't double-click index.html through file://: ES modules and WebGL image loading require an appropriate local origin. No CDN or cloud account is required for static rendering.

## Files and responsibilities

| File | Responsibility |
|---|---|
| `public/assets/friday-reference.png` | The exact original 1586×992 artwork; retained unmodified. |
| `src/FridayDashboard.jsx` | Application state, command lifecycle, integration callbacks, UI composition. |
| `src/components/Header.jsx` | DIMISI identity, assistant title, actual realtime clock. |
| `src/components/ControlSidebar.jsx` | Original-style navigation + actual UI / browser availability indicators. |
| `src/components/HologramAvatar.jsx` | Three.js renderer for the original portrait; blink timing and speech-animated texture. |
| `src/engine/avatarShaders.js` | GLSL facial deformation, shaded speech aperture, localized internal scan and energy motion. |
| `src/engine/artGeometry.js` | Artwork coordinate mapping and calibrated reference landmarks. |
| `src/components/HudRings.jsx` | Multiple counter-rotating ring sectors, tick marks, projected base arcs, internal particles. |
| `src/components/VoiceVisualizer.jsx` | Live speaking/listening/standby state and dynamic speech-energy waveform. |
| `src/engine/SpeechEngine.js` | Browser speech, audio playback + analyser, timed visemes, external native playback bridge, smoothing, stop and disposal. |
| `src/engine/visemes.js` | Phoneme-like shape presets, Latin/Devanagari approximation, timed track sampling. |
| `src/components/ActivityLog.jsx` | Scrollable session log and feedback/export controls. |
| `src/components/FileUpload.jsx` | Local attachment selection, drag/drop, audio preview, removal. |
| `src/components/CommandInput.jsx` | Command input, send, stop, microphone toggle and status. |
| `src/components/SettingsDialog.jsx` | Voice, motion, HUD settings; integration entry points. |
| `src/styles/friday.css` | Original-inspired desktop glass styling, amber/cyan palette, responsive screen layout. |
| `src/engine/httpCommand.js` | Optional adapter for an existing HTTP assistant backend. |
| `examples/IntegratedDashboard.jsx` | Example React integration. |
| `INTEGRATION_PROMPT.md` | Paste-ready Antigravity implementation instructions. |

## Animation architecture

The central artwork is a single approved texture. The fragment shader samples the center crop of the screenshot; the rest of the UI is rebuilt independently. When the assistant speaks, the shader deforms the existing mouth region around its calibrated landmark; the lips preserve the reference texture and open/close with a subtle shaded aperture. Upper/lower lip deformations, spread, rounded mouth shapes and damped transitions are handled separately.

- **Idle:** mouth rests, small periodic eyelid motion, scan and internal holographic energy, sparse moving particles, rotating HUD arcs and projection base.
- **Speaking:** openness, width and rounding follow viseme/energy inputs, easing between values. The waveform updates from the same animation frame. Internal hologram illumination responds to speech energy.
- **Interrupt/end:** reset to idle and naturally settle the lips, stop media playback, cancel browser TTS and the active command request.
- **Reduced motion:** disables decorative internal scans, blinking and ring rotation; speech mouth motion remains enabled. Toggle in Settings.
- **Fallback:** a static crop of the approved artwork if WebGL is not available.

**Important:** this is a 2.5D image deformation approach, not a fully rigged 3D human. The image's original ring pixels remain in the artwork while independently animated arcs are drawn over them. The identity and proportions are therefore retained much closer to the reference than replacing it with a different stock character. Maximal close-ups, true jaw rotation/teeth/tongue geometry, head turns and physically accurate eyelids require an authored face rig, morph-target models and appropriate animation assets.

### Lip sync sources

1. **Browser speech synthesis:** uses speech events and text-estimated phoneme shapes. This is approximate because the browser does not expose raw synthesis audio or complete phoneme timings. Not a guaranteed phoneme-perfect lip sync.
2. **Actual audio:** `playAudio(urlOrBlob)` drives animation using actual decoded speech energy via Web Audio. Cross-origin audio must permit CORS. For correct phoneme mouth variation, pass real timed visemes.
3. **Timed visemes:** `playAudio(urlOrBlob, track)` selects shape by actual playback currentTime, making sync more precise. A provider or forced aligner must produce the timings. This package does not generate them.
4. **Native TTS or streaming assistant:** call `beginExternal()`, then `pushViseme(key, energy, durationMs)` at each real speech/phoneme event; call `stop()` at end. Do not use a second TTS playback when your native service is already speaking.

Keys: REST, MBP, A, E, I, O, U, FV, L, S, TH, CH, R, D.

Example track (illustrative, not timing data for a specific recording):
```js
[
  {time:0,viseme:'REST'},
  {time:.1,viseme:'MBP'},
  {time:.2,viseme:'A'},
  {time:.38,viseme:'O'},
  {time:.6,viseme:'REST'}
]
```

## Integrate with your existing F.R.I.D.A.Y. assistant

Use `FridayDashboard` as a React component, not a second app with duplicate backend services.

```jsx
<FridayDashboard
  onCommand={async (text, { files, signal }) => {
    // Replace with your EXISTING AI agent. Respect cancellation.
    return await myAssistant.send(text, {files, signal});
  }}
  onAction={async (name) => {
    // Connect only existing authorized controls.
    // Return true once the host has actually handled the action.
    return false;
  }}
  onReady={(api) => {
    // Store a stable API reference. Memoize this callback in React.
    window.fridayApi = api;
  }}
/>
```

The expected command result is a string or an object:
```json
{
  "text": "Your response text",
  "audioUrl": "/audio/response.wav",
  "visemes": [
    {"time": 0.0, "viseme": "REST"},
    {"time": 0.12, "viseme": "A"}
  ]
}
```

The returned speech audio is played exactly once through the engine. If a backend returns only text, browser speech synthesis is used. The adapter also accepts an `audioBlob` from an in-process React integration. Attachments are not sent anywhere until a real `onCommand` callback is provided and invoked. The demo does not read or analyze attachment contents.

To feed an existing Electron/Python/Qt/webview native assistant without duplicating its voice playback, dispatch events from a trusted local bridge:
```js
// Native TTS starts; send timed events while it speaks.
window.dispatchEvent(new CustomEvent('friday:viseme', {
  detail: { viseme: 'A', energy: .83, durationMs: 120 }
}));
// On the native speech-ended event:
window.dispatchEvent(new CustomEvent('friday:viseme', {
  detail: { end: true }
}));
```

A trusted host may also use the returned `onReady` API directly:
```js
api.log('F.R.I.D.A.Y.', replyText);
api.beginExternal();
api.pushViseme('O', .7, 130);
api.stop();
```

Alternatively, to let the web UI play audio from a backend:
```js
window.dispatchEvent(new CustomEvent('friday:reply', {
  detail: {text: replyText, audioUrl: localAudioURL, visemes: timingTrack}
}));
```

Serve through a local host or appropriate Electron/webview resource protocol. Use the native bridge rather than browser SpeechRecognition if your existing Python assistant already owns the microphone. Keep backend credentials and private keys out of browser code. Configure authentication/CORS in the existing backend. The UI does not grant operating system, remote access, wake-word, screen-capture, plugin or AI model privileges; those controls require your existing integration.

## Test the app

```bash
npm test
npm run build
```

Five automated unit checks cover shape mapping, viseme tracks, animation smoothing, artwork coordinate math, and demo commands. A Playwright smoke test is also included:

```bash
# First start a local build server on port 4173 as shown above.
# Windows PowerShell:
$env:CHROME_PATH="C:\Program Files\Google\Chrome\Application\chrome.exe"
npm run test:browser
```

On Linux, point CHROME_PATH at a real installed Chromium binary. Set FR_IDAY_URL to override the preview URL. The smoke test takes temporary preview images and verifies actual UI state transitions, external mouth animation control, stop, settings, command logs, attachment actions and mobile overflow. Audio voices and microphone permission are system/browser-dependent and need manual verification.

Manual quality checks: test a real sentence with the chosen voice, speak through your native TTS integration, verify that the mouth stops when playback stops, compare the portrait with the supplied image, toggle HUD/scan/reduced motion, run at your desktop resolution, test window resizing and confirm that native command actions still work unchanged.
