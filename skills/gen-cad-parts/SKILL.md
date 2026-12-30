---
name: gen-cad-parts
description: use when we generating cad parts.
---

# General Guidlines :
- Reuse existing scripts generators under ./cad-scripts/ for any standard cad part.
- Use build123 to generate the parts **Always respect project structure**
- Match real hardware fidelity from reference images (shapes, connectors, colors, and labels — no blocky placeholders) and verify against renders.
- For 3D-printed parts specialy encolsure, add true concave reinforcement fillets at internal joints where two bodies or walls meet (wall-to-floor seams, snap-hook roots, bracket/rib/boss bases) and avoid unnecessary top-edge chamfers on free tips or guide ribs.
