---
name: ai-feedback-scripts
description: used when ai want to render the ai part for feedback inspection
---

# Rules
- Use [render.py](./scripts/render.py) (`python render.py <file> --out <dir>`) to render and visually inspect parts and assemblies.
- For AI visual-inspection renders, always pass `--out <project>/ai_gen_script/renders/<name>` so intermediate checks stay inside `ai_gen_script/`.
- Only write final validated renders into the project's `renders/` folders (`--out <project>/cad/parts/<part>/renders` or `--out <project>/cad/assembly/main_assembly/renders`).
