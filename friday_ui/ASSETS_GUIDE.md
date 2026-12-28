# F.R.I.D.A.Y. Path A — 3D Assets Guide (Intel Iris Xe Optimized)

This codebase now includes the full runtime pipeline for:
1. **`friday-realistic.glb`** — Original photorealistic female character (`glbModel.js`)
2. **`stark-workshop.glb`** — Full 3D Iron Man coastal workshop (`workshopScene3D.js`)
3. **`friday-anims.glb`** — Real motion-capture animation bundle (`mocapMixer.js`)
4. **`workshop-navmesh.json`** — Walkable floor grid, obstacle exclusions & POIs (already shipped!)

Enable any asset by placing it inside `friday_ui/public/assets/` and setting its filename in `friday_ui/public/assets/model-manifest.json`:

```json
{
  "glb": "friday-realistic.glb",
  "workshopGlb": "stark-workshop.glb",
  "animsGlb": "friday-anims.glb",
  "navmesh": "workshop-navmesh.json",
  "outfit": "studio-black"
}
```

When a field is `null`, the dashboard loads zero missing files (no 404 console errors) and cleanly runs its built-in fallback.

> **Likeness & Ethics:** Always use an **original** female character design (e.g., long wavy dark hair, warm fair skin, expressive dark eyes, tailored black crystal-studded blazer/dress or Stark navy tactical jacket). Do **not** clone a real living person or celebrity without explicit written rights.

---

## Optional Local Tools (Not Pre-Installed on This PC)
Your machine currently has `git`, `node`, and `python` (`Intel(R) Iris(R) Xe Graphics`, `15.7 GB RAM`). If you want to edit/bake assets locally:

```powershell
winget install BlenderFoundation.Blender
winget install Gyan.FFmpeg
```

---

## 1. Original Realistic Character (`friday-realistic.glb`)
* **Recommended tools:** Character Creator 4 (CC4) or Blender 4.2+ LTS with a licensed humanoid base.
* **Target budget for Intel Iris Xe:**
  * Triangles: **35k–65k**
  * Textures: 2K WebP/KTX2 PBR (`baseColor`, `normal`, `metallicRoughness`, optional `occlusion`) for skin & outfit; 1K for hair cards, eyes, lashes, teeth
  * File size: **15–28 MB**
* **Required details:**
  * Layered alpha hair cards (not tube/solid hair)
  * Glossy spherical corneas (`clearcoat`), realistic sclera/iris, eyelashes, brows
  * Full inner mouth cavity (upper/lower teeth, gums, tongue)
  * Outfit variant naming: name outfit materials `outfit_black` / `outfit_crystal` (`studio-black`) and/or `outfit_stark` (`stark-navy`) so the Settings dropdown toggles them cleanly
  * **Origin & Orientation:** Y-up, facing **`+Z`**, boot/heel soles flat at **`y = 0`**
* **Skeleton:** Mixamo / Humanoid / VRM / CC4 naming (30 finger bones + hips/spine/neck/head/clavicles/arms/legs/feet).
* **Facial Morph Targets:** ARKit 52 and/or Oculus OVRLipSync 15-viseme (`sil`, `PP`, `FF`, `TH`, `DD`, `kk`, `CH`, `SS`, `nn`, `RR`, `aa`, `E`, `ih`, `oh`, `ou`).

---

## 2. Mixamo Mocap Bundle (`friday-anims.glb`)
1. Download free humanoid clips from Mixamo (FBX, **Without Skin**, 30 fps, matching your character's T-pose).
2. Recommended clip names inside Blender NLA before exporting a single `friday-anims.glb`:
   * **Base locomotion:** `Idle_Stand`, `Idle_ShiftWeight`, `Walk_Loop`, `Turn_Left`, `Turn_Right`
   * **Upper-body gestures (masked automatically):** `Greet_Wave`, `Listen_Attentive`, `Think_Contemplate`, `Talk_Explain_A`, `Talk_Explain_B`, `Talk_OpenHands`
3. Export glTF Binary `.glb` (animations only, ~2–4 MB). `mocapMixer.js` auto-matches these names and crossfades smoothly between walking and speaking!

---

## 3. True 3D Iron Man Workshop (`stark-workshop.glb`)
* **Source:** Author in Blender or acquire a licensed glTF industrial coastal lab (ocean glass wall left, orange robotic arm workbench left, yellow gantry crane overhead, twin vertical amber columns, glass mezzanine + turbine workbench + holographic monitors right).
* **Target budget for Intel Iris Xe:**
  * Triangles: **50k–120k**
  * **Bake lighting in Blender Cycles** to lightmaps/emissive maps so runtime needs only 1 shadow-casting key light + baked lightmaps + `PMREMGenerator` IBL.
  * Mesh naming hooks (auto-animated by `workshopScene3D.js`):
    * Any mesh named `*turbine*` / `*rotor*` spins automatically.
    * Any mesh named `*robot*arm*` / `*manipulator*` performs a slow idle sweep.
    * Any mesh named `*blueprint*` / `*holo*screen*` receives a live animated `CanvasTexture` schematic!
* Update `friday_ui/public/assets/workshop-navmesh.json` bounds/obstacles/POIs to match your exact 3D desk coordinates.

---

## 4. Compression for Fast Loading on Intel Iris Xe
```powershell
cd c:\Users\swata\OneDrive\Desktop\FRIDAY\Master\friday_ui
npx -y @gltf-transform/cli optimize public\assets\friday-realistic.glb public\assets\friday-realistic.glb --compress meshopt --texture-compress webp --texture-size 2048
npx -y @gltf-transform/cli optimize public\assets\stark-workshop.glb public\assets\stark-workshop.glb --compress meshopt --texture-compress webp --texture-size 1024
```
*(Note: If you enable `--compress meshopt`, also register `MeshoptDecoder` in `GLTFLoader`. Using `--texture-compress webp` alone loads natively in Three.js with zero extra runtime decoders.)*

---

## 5. Rebuild & Verify
```powershell
cd c:\Users\swata\OneDrive\Desktop\FRIDAY\Master\friday_ui
npm test
npm run build
cd ..
.\.venv\Scripts\python.exe main.py
```
Check the stage container attributes in DevTools (`data-model-source="glb"`, `data-workshop-source="workshop-glb"`, `data-anims-source="mocap-glb"`).
