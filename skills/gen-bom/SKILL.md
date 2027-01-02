---
name: gen-bom
description: Generate a complete, synchronized hardware Bill of Materials (BOM.md + BOM.csv + 3D wire cut-list) from any KiCad schematic and build123d CAD assembly.
---


# Usage

```powershell
python .agents/skills/gen-bom/scripts/bom.py \
  --project-name "My Hardware Product" \
  --schematic electronics/my_product.kicad_sch \
  --assembly cad/assembly/main_assembly/my_product.py \
  --parts-dir cad/parts \
  --out-md BOM.md \
  --out-csv dist/BOM.csv
```
