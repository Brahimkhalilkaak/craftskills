---
name: technical-drawing
description: Generate 2D technical drawings from any build123d script or STEP/BREP file. Use when asked to create, update or regenerate 2D/technical/engineering drawings of a part.
---

# Technical drawing generator

Script: `scripts/drawings.py` (in this skill folder). It is generic: it knows nothing
about specific parts and works on any build123d `.py` part script or `.step/.stp/.brep` file.

## Requirements

`build123d`, `matplotlib`, and optionally `bd_materials` (material + mass in the title block).
