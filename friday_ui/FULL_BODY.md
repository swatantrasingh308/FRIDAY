# FRIDAY full-body dashboard

Based on [swatantrasingh308/FRIDAY](https://github.com/swatantrasingh308/FRIDAY/tree/a1ef2d46b17aefda773d5eb62d809953b96c48ef). The original project licence and credits remain in the root LICENSE. This version adds a 3D avatar and a local dashboard installer.

## Implementation

- The dashboard mounts BodyStage in the existing center panel. Full body is the default. Closer moves the camera without recreating the rig. Portrait returns to the earlier renderer. A missing model or unavailable 3D context selects the portrait fallback. Changes to the view use the existing browser preferences. Local storage can reset if the native host changes its loopback port.
- The 58-joint skeleton includes both wrists and three pivots for each finger. The fitted coat, boots, hair and facial surfaces share the rig. The shader samples the existing portrait on the head. Five face shapes control blink, brow, jaw, smile and pursing. The result is a stylized interpretation of the reference.
- Animation runs locally. There is no webcam, remote avatar service, added audio stream or speech synthesizer. Speech energy controls emphasis. The existing visemes drive mouth opening, width and rounding. Procedural gestures do not interpret the meaning of every sentence. A greeting in the assistant log can trigger a wave. Log timing depends on the host transcript. Wave also works manually while the avatar is active.
- The two-way controller combines state, small gaze shifts, blinking, asymmetrical gestures, breathing and upper-body weight shifts. Feet remain planted. Returning to LISTENING or THINKING retires pending external mouth timers. An active speaker is required for jaw movement. The renderer pauses while the page is hidden and caps drawing resolution. Reduced motion preserves the speech shapes.
- This targets the WebView2 dashboard. The older PyQt-only fallback remains unchanged.

## Files and builds

The archive includes a ready-to-run dist folder with local React 18.3.1 UMD libraries, JSX runtime and Three.js r180 ES modules. The prebuilt dashboard uses a Babel-transformed bundle. There is no runtime CDN dependency. The upstream Vite package manifest and lockfile are preserved for developers, so a fresh source build uses the versions from that lockfile. To integrate permanent source changes, copy the modified files under src, public and tests into the working tree before rebuilding. The installer updates only the built dashboard. A subsequent build from an older checkout replaces it.

For a development build, from friday_ui run `npm ci`, `npm test` and `npm run build`. Use the included dist if the locked npm dependencies are unavailable. Keep the notices with distributed assets.

The model format is little-endian. A 32-bit unsigned byte length precedes padded UTF-8 JSON with the version, vertex and index counts, ordered bones and morph names/counts. Each bone includes its parent name and rest pivot. Arrays follow in order. Positions have three float32 components, joint IDs and normalized weights use four uint8 values each, region IDs use one uint8, triangles use three uint16 indices. Each sparse shape entry contains four int16 values for the vertex ID and XYZ deltas scaled by 10000. The procedural garments and hair are built at runtime.

## Checks and limitations

Ten Node checks covered mesh weights, joint movement and limits, fixed feet, speech transitions, reduced motion and the earlier UI helpers. Headless checks also exercised the startup greeting, loopback HTTP and SSE delivery, compiled React component tree, timer cancellation, backup and rollback. The model and GLSL shaders were rendered using OpenGL ES with simulated speech. Browser and Windows WebView2 end-to-end tests with a live microphone and Gemini are still needed. The separate silent preview uses matching chamber graphics and demo state labels. It is a render of the actual model and motion code.

## Credits

- Original dashboard, art and backend from the user's FRIDAY project. Original project LICENSE includes CC BY-NC 4.0 terms.
- Derived body mesh, rig weights and expression shapes from [MakeHuman assets](https://github.com/makehumancommunity/makehuman/tree/master/makehuman/data). The [asset dedication](https://github.com/makehumancommunity/makehuman/blob/master/LICENSE.ASSETS.md) is included at public/assets/CC0.txt. Sources include hm08 base.obj, default.mhskel, default_weights.mhw, the young adult female target and face expression targets. Credits include Manuel Bastioni, Data Collection AB, Joel Palmius and Jonas Hauquier. No MakeHuman application code is bundled.
- React and React DOM from the [WordPress vendor distribution](https://github.com/WordPress/WordPress/tree/master/wp-includes/js/dist/vendor) and [Three.js r180](https://github.com/mrdoob/three.js/tree/r180/build) are distributed with their MIT notices in dist.
