# Project Agent Rules — <project_name>

## Fast CAD Iteration Gate
- When modifying CAD parts or assemblies, **stop** after rebuilding the affected part/assembly `.step` files, passing collision/DFA checks, and verifying inspection renders in `ai_gen_script/renders/`.
- Do **not** regenerate downstream deliverables (2D technical drawings, 3D-print STLs, final `renders/`, KiCad schematic exports, or Three.js SOP GLBs/`sop.json`) until the user explicitly confirms the updated CAD geometry.
- Once confirmed, run the requested downstream stages (or `build.py`) and commit/push only when approved.

## Hardware-as-Code Hygiene
- Keep Git source-only (`.py`, `sop.json`, `build.py`, `requirements.txt`, `AGENTS.md`, and lightweight final `renders/*.png` & `drawings/*.png/.pdf`).
- Never commit compiled binaries (`*.step`, `*.stp`, `*.stl`, `*.glb`, `dist/`), generated KiCad outputs, AI verification artifacts (`ai_gen_script/renders/`, `ai_gen_script/*.rpt`), or user reference screenshots.
