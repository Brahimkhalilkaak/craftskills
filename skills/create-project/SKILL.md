---
name: create-project
description: used when ask to create a new project.
---

# Prerequistique :

- Kicad
- kiutils # used by kicad to generate schematic from python script
- build123d
- bd_materials #  material definitions & densities used for part mass calculations
- pyvista # headless/offscreen STL-to-PNG rendering
- ocp_viewer # exact PyPI package (run via `python -m ocp_viewer` on port 3939)

Note that all python dependency should live inside the python virtual env

# Project struct :
``
<project_name>
├───AGENTS.md # always-on project rules for AI agents (fast CAD iteration gate, Hardware-as-Code)
├───build.py # unified Hardware-as-Code build entry point (--all, --schematic, --parts, --assembly, --stl, --drawings, --sop, --release)
├───requirements.txt # pinned Python environment dependencies
├───cad # all build123 cad scripts of each parts
    ├───parts
      ├───<part_name> # each parts names should be created separatly inside a folder
      │   ├───drawings # technical drawing png image
      │   ├───renders # the final render of the parts to check against
      │   └───refence_images # input image of the part set by the user
    ├───assembly
      │   └───main_assembly # folder containing the assembly file, exploded view, and final renders
      │       └───renders # final renders of the product to check against
├───ai_gen_script # AI helper scripts and intermediate verification artifacts (renders, ERC reports)
├───electronics # schematic source script (gen_schematic.py); generated KiCad outputs stay gitignored unless requested
├───firmware # source code ,lib dependecy and the bin firmware that will be uploaded to the chip
└───sop
    └───animation # project-specific sop.json (committed) and generated models/*.glb (gitignored) for the interactive 3D assembly SOP
``
# Repo creation :
- Init a new private repo and init the first commit ,parameters:  **.gitignore** , **README**,**MIT license** , **SHA-1**

# General Guidline : 
- Follow **Hardware-as-Code**: commit only source scripts (`.py`, `sop.json`, `build.py`, `requirements.txt`) and lightweight final preview images (`renders/*.png`, `drawings/*.png`).
- **Never** commit compiled binaries (`*.step`, `*.stp`, `*.stl`, `*.glb`, `dist/`), generated KiCad outputs, or AI verification artifacts (`ai_gen_script/renders/`, `ai_gen_script/*.rpt`) — ignore all of them in `.gitignore` and regenerate via `build.py` (publish pre-built binaries via GitHub Releases).
- Generate `AGENTS.md` at the project root with the fast CAD iteration gate: when modifying CAD parts or assemblies, stop after rebuilding the affected part/assembly `.step` files, passing collision checks, and verifying inspection renders in `ai_gen_script/renders/`—do not regenerate downstream outputs (2D drawings, STLs, final renders, schematic, or SOP GLBs) until the user confirms the CAD change.
