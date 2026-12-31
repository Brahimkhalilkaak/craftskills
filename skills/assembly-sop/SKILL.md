---
name: assembly-sop
description: Build a reusable, data-driven interactive Three.js 3D assembly SOP animation from any build123d assembly using sop.json and step-player.ts.
---

# Architecture (Zero Duplication)
- **This skill owns the reusable viewer, Three.js offline vendor modules, server, and GLB helpers:**
  - `viewer/` — `index.html`, `style.css`, `ui.js`, `step-player.ts`, `step-player.js`, `vendor/`
  - `scripts/serve_sop.py` — mounts `viewer/` at `/` and any project's `sop/animation/` at `/sop/`
  - `scripts/glb_utils.py` — `export_stage_glb()` + `strip_embedded_textures()`
- **The target project ONLY stores project-specific SOP data:**
  - `<project>/sop/animation/sop.json` *(committed)*
  - `<project>/sop/animation/models/*.glb` *(gitignored; rebuilt via `python build.py --sop` or `export_sop_animation.py`)*
  - `<project>/ai_gen_script/export_sop_animation.py`

# Workflow

1. **Export CAD Stages to GLB + Generate `sop.json`**
   - Write `<project>/ai_gen_script/export_sop_animation.py` importing `export_stage_glb` from this skill's `scripts/glb_utils.py`.
   - Export each physical build stage to `<project>/sop/animation/models/<id>.glb` and write `<project>/sop/animation/sop.json`.
   - Follow real-world DIY build order: assemble sub-assemblies (e.g., benchtop PCB sockets & point-to-point wiring) first inside a named `group`, lift/stage via `groupMoves`, place base enclosure + battery, drop the ready-to-use sub-assembly into the enclosure, install plug-in modules, and close the cover.
   - Verify 100% part coverage (every assembly child assigned to exactly one stage, zero duplicates/missing parts).

2. **Coordinate & Scale Convention (`build123d` → Three.js)**
   - `build123d.export_gltf(unit=Unit.MM)` writes vertices in glTF meters (`×0.001`) with `-90° X` rotation: CAD `(X, Y, Z)` maps to Three.js `(X, Z, -Y)`.
   - Keep `product.modelScale: 1000` in `sop.json` so `StepPlayer` works cleanly in millimeters (`1 unit = 1 mm`).
   - `StepPlayer` merges per-B-Rep-face primitives by material (`mergeGeometries`) to keep draw calls low (~30–90) and auto-hides the floor plinth when viewing from underneath (`camera.y <= floorY + 3`).

3. **Run & Verify**
   - Launch with: `python .agents/skills/assembly-sop/scripts/serve_sop.py <project>/sop/animation`
   - If `viewer/step-player.ts` is modified, re-compile with `tsc --strict`.
   - Verify live WebGL rendering across key steps, underside views, exploded view, and ghost shells (`?step=<n>&paused=1&snapshot=1&debug=1`, `glErr === 0`).

# `sop.json` Schema (v1.0)
- `product`: `{ name, subtitle, modelScale }`
- `scene`: `{ floorY, floorCenter: [x, z], floorRadius, explodeCamera: { pos, target } }`
- `acts`: `[{ id, label, tag }]` — sidebar dividers & step badge tags
- `groups`: `[{ id, initialOffset: [x, y, z] }]` — sub-assemblies that move as one unit
- `steps`: ordered list of:
  - `id`, `step`, `act`, `title`, `shortTitle`, `category`, `badge`, `description`, `tip`, `duration`
  - `camera`: `{ pos: [x, y, z], target: [x, y, z] }`
  - `part` *(optional)*: `{ file, group?, center, enterFrom, explodeOffset, ghostable?, materialPreset?: "default" | "shell", snapBounce? }`
  - `groupMoves` *(optional)*: `[{ group, to: [x, y, z], window?: [0..1, 0..1], ease?, guide?: { from, to }, highlight? }]`
  - `orbit` *(optional)*: `{ center, radius, height, bob?, startAngle?, turns? }` — 360° showcase turntable
