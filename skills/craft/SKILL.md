---
name: craft
description: End-to-end hardware product workflow from a spec — scaffolds the project, generates CAD parts, builds the KiCad schematic, and assembles a fully wired perfboard prototype.
---

# Input
A product specification (goal, functional requirements, electronic modules, dimensions, power/IO interfaces, and optional reference images).

# Workflow

1. **Project Setup (`create-project`)**
   - Scaffold `<project_name>` (`cad/parts`, `cad/assembly`, `electronics`, `firmware`, `ai_gen_script`), set up `.venv`, and initialize the repo.

2. **Electronics Schematic (`electronics/`)**
   - Define the module-level schematic in `electronics/gen_schematic.py` using `kiutils` (all rails, protection, pull-ups, decoupling, connectors) and commit only `gen_schematic.py` as the schematic source of truth.
   - Verify with `kicad-cli sch erc` (**0 errors**) writing all verification artifacts (`erc_report.rpt`, inspection PNGs) into `ai_gen_script/`—only export derived KiCad outputs (`netlist`, `bom.csv`, `pdf`/`svg`/`png`) into `electronics/` when explicitly requested by the user.

3. **CAD Parts (`gen-cad-parts` + `ai-feedback-scripts`)**
   - Generate every required part in `cad/parts/<part_name>/`.
   - Reuse standard generators from `gen-cad-parts/cad-scripts/` (`perfboard.py`, `pinheader_socket.py`, `socket_head_cap_screw.py`, `wire.py`) before writing custom Build123d parts.
   - Render each part with `ai-feedback-scripts/scripts/render.py` and visually verify against reference images/dimensions.
   - Generate 2D drawings via `technical-drawing/scripts/drawings.py` for custom mechanical parts.

4. **Wired Perfboard Prototype (`route-proto-pcb` + `cad/assembly/main_assembly/`)**
   - Assemble the perfboard, sockets/headers, modules, mechanical parts, and fasteners.
   - Follow `route-proto-pcb` rules to route point-to-point wires matching the KiCad netlist using `wire.py`.
   - Export the assembly `.step`, check for interferences, and visually inspect renders (`render.py`) to confirm clearances and connections.

# Rules
- Keep all temporary/helper scripts inside `ai_gen_script/`.
- Never fabricate dimensions or skip visual render verification.
- Wiring in the 3D prototype must match the KiCad netlist.
