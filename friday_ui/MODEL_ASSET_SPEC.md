# Realistic F.R.I.D.A.Y. 3D Model Asset Specification

Drop a licensed/authored rigged character GLB at:

`friday_ui/public/assets/friday-realistic.glb`

`BodyStage.jsx` automatically probes and loads it via `GLTFLoader` (`src/engine/glbModel.js`). When absent, the dashboard seamlessly falls back to the upgraded perspective/PBR-lit `friday-body.bin` rig (and `Portrait` mode remains available at any time).

> **Honesty note:** No procedural JavaScript loft/tube geometry can match photorealistic human skin, fine hair cards, tailored zipper fabric, ribbed leather shoulder pads, glossy eyes, and real inner mouth/teeth. Photorealism requires an authored `.glb` built in Blender, Character Creator 4, MetaHuman (exported to glTF), or equivalent.

## Visual Target
Match the reference portrait supplied in this session:
- Swept-back blonde-brown layered hair cards (`alphaTest` or `alphaBlend` hair cards with flow/normal map for anisotropic cyan rim lighting)
- Sharp female facial likeness with blue eyes, glossy spherical corneas, eyelashes, eyebrows, and inner mouth cavity (upper/lower teeth + tongue)
- Tailored dark-navy futuristic zip jacket with:
  - Ribbed black leather shoulder pads
  - Central metallic zipper + pull tab
  - Thin gold and cyan piping seams
  - Small metallic wing chest emblem (left chest)
  - Matte black tactical belt + buckle
  - Fitted navy trousers and clean ankle boots

## Export Settings (glTF 2.0 Binary `.glb`)
- **Orientation:** Y-up, character facing **`+Z`**.
- **Scale & Grounding:** Metric (roughly `1.65 m`–`1.75 m` tall); soles flat at **`y = 0`**. The loader automatically normalizes scale and aligns the bounding-box bottom onto the workshop floor plane (`y = -8.26`).
- **Textures (embedded PBR):**
  - `baseColorTexture` (`sRGB`, 2K–4K skin/outfit, 1K–2K hair/eyes)
  - `normalTexture` (micro-pores, fabric weave, leather ribbing, zipper teeth)
  - `metallicRoughnessTexture` (linear; zipper/buckle metallic, leather semi-gloss, jacket matte twill, cornea glossy clearcoat)
  - `occlusionTexture` (optional AO)
- **File size target:** ≤ 25–40 MB (use Draco/meshopt only after adding the matching decoder; uncompressed or WebP-textured `.glb` loads out of the box with zero extra runtime decoders).

## Skeleton Naming (auto-matched by `glbModel.js`)
Standard **Mixamo (`mixamorig*`)**, **VRM / Humanoid**, **CC4**, or **MakeHuman** names are auto-resolved:
- Root / Hips: `Hips`, `pelvis`, `root`
- Spine / Neck / Head: `Spine`, `Spine1`, `Spine2`, `Neck`, `Head`, `LeftEye`, `RightEye`
- Arms: `LeftShoulder`/`clavicle.L`, `LeftArm`/`upperarm01.L`, `LeftForeArm`/`lowerarm01.L`, `LeftHand`/`wrist.L` (and right equivalents)
- Legs: `LeftUpLeg`/`upperleg01.L`, `LeftLeg`/`lowerleg01.L`, `LeftFoot`/`foot.L` (and right equivalents)
- Fingers: `Index/Middle/Ring/Pinky/Thumb` 1–3 on both hands

## Morph Targets / Blendshapes (Supported Automatically)
Provide either **ARKit 52** or **Oculus OVRLipSync 15-viseme** shapes (or both):
- **Oculus 15-viseme:** `sil`, `PP`, `FF`, `TH`, `DD`, `kk`, `CH`, `SS`, `nn`, `RR`, `aa`, `E`, `ih`, `oh`, `ou`
- **ARKit key subset:** `jawOpen`, `mouthClose`, `mouthPressLeft/Right`, `mouthPucker`, `mouthFunnel`, `mouthStretchLeft/Right`, `mouthSmileLeft/Right`, `mouthRollLower`, `mouthLowerDownLeft/Right`, `mouthUpperUpLeft/Right`, `cheekSquintLeft/Right`, `eyeBlinkLeft/Right`, `eyeLookIn/Out/Up/DownLeft/Right`, `browInnerUp`, `browOuterUpLeft/Right`, `browDownLeft/Right`
- Prefix variants (`viseme_PP`, `vrc.v_pp`, lowercase) are also auto-matched.

## Verification After Placing the GLB
1. Place `friday-realistic.glb` in `friday_ui/public/assets/` and set `"glb": "friday-realistic.glb"` in `friday_ui/public/assets/model-manifest.json` (prevents 404 network errors when the GLB is absent).
2. Run `npm run build` in `friday_ui`.
3. Launch F.R.I.D.A.Y. (`.\.venv\Scripts\python.exe main.py`) — `BodyStage` will load `friday-realistic.glb` automatically (`data-model-source="glb"`).
4. Verify boot contact on the workshop projector pad, left/right eye blinks, `M/B/P` lip closure, `O/U` rounding, `F/V` lip tuck, and `[AudioStats]` zero underruns.
