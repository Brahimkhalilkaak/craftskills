"""Generic Hardware-as-Code BOM Generator (KiCad schematic + build123d CAD assembly).

Zero extra metadata files required! Automatically extracts and merges:
  1. Electrical BOM directly from any KiCad schematic (.kicad_sch via kiutils)
  2. CAD-only & 3D-printed parts from any build123d assembly (.py) + part script docstrings (--parts-dir),
     automatically deduplicating against schematic RefDes prefixes (e.g. U1_*, DS1_*, SW1_*) and
     auto-grouping symmetric pairs (*_L/*_R, CAP1/CAP2)
  3. Live 3D-printed part dimensions + filament masses (g) from build123d/bd_materials
  4. Exact 3D wire cut-list (net name, routing side, type, AWG, color, exact mm, +15% cut mm)
     measured directly from wire.py solids

Outputs:
  - Markdown BOM (--out-md BOM.md)
  - Spreadsheet-ready CSV BOM (--out-csv BOM.csv)
"""

from __future__ import annotations

import argparse
import ast
import csv
import importlib.util
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Standard AWG table matching gen-cad-parts/cad-scripts/wire.py:
# awg -> (conductor_d_mm, silicone_flex_od_mm, rigid_pvc_od_mm)
AWG_TABLE: dict[int, tuple[float, float, float]] = {
    30: (0.255, 0.80, 0.60),
    28: (0.321, 1.20, 0.90),
    26: (0.405, 1.50, 1.15),
    24: (0.511, 1.60, 1.35),
    22: (0.644, 1.70, 1.55),
    20: (0.812, 1.80, 1.75),
    18: (1.024, 2.30, 2.10),
    16: (1.291, 3.00, 2.55),
    14: (1.628, 3.50, 3.00),
    12: (2.053, 4.50, 3.70),
    10: (2.588, 5.50, 4.60),
}

WIRE_COLORS_RGB: dict[str, tuple[int, int, int]] = {
    "Red":    (0xD6, 0x28, 0x28),
    "Black":  (0x1F, 0x22, 0x26),
    "Yellow": (0xE9, 0xC4, 0x6A),
    "Green":  (0x2A, 0x9D, 0x4F),
    "Blue":   (0x25, 0x63, 0xEB),
    "White":  (0xF1, 0xF5, 0xF9),
    "Orange": (0xF7, 0x7F, 0x00),
    "Brown":  (0x7F, 0x4F, 0x24),
    "Purple": (0x7B, 0x2C, 0xBF),
    "Gray":   (0x7D, 0x85, 0x90),
}

HELPER_KEYWORDS = ("solder_bridge", "helper", "debug", "guide_line")


@dataclass
class BomRow:
    category: str
    ref: str
    name: str
    spec: str
    mpn: str
    qty: int | float
    unit: str = "pcs"
    mass_g: float | None = None
    source: str = "CAD"


@dataclass
class WireCut:
    net: str
    wire_type: str
    awg: int
    color: str
    side: str
    exact_mm: float
    cut_mm: float


@dataclass
class CadItemInfo:
    label: str
    bbox_size: tuple[float, float, float]
    mass_g: float | None
    mat_name: str


def _color_name_from_bd(color_obj: Any) -> str:
    if color_obj is None:
        return "Unknown"
    try:
        rgba = tuple(color_obj)
        r, g, b = int(round(rgba[0] * 255)), int(round(rgba[1] * 255)), int(round(rgba[2] * 255))
    except Exception:
        return "Unknown"
    best_name, best_dist = "Custom", 1e9
    for name, (cr, cg, cb) in WIRE_COLORS_RGB.items():
        d = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if d < best_dist:
            best_dist = d
            best_name = name
    return best_name if best_dist < 4000 else f"#{r:02x}{g:02x}{b:02x}"


def _read_part_docstrings(parts_dir: Path | None) -> dict[str, str]:
    """Read first line of module docstring from each cad/parts/<part>/<part>.py."""
    docs: dict[str, str] = {}
    if not parts_dir or not parts_dir.exists():
        return docs
    for sub in sorted(parts_dir.iterdir()):
        if not sub.is_dir():
            continue
        script = sub / f"{sub.name}.py"
        if not script.exists():
            continue
        try:
            tree = ast.parse(script.read_text(encoding="utf-8"))
            doc = ast.get_docstring(tree) or ""
            first_line = doc.strip().splitlines()[0].strip() if doc.strip() else ""
            # Strip trailing parenthetical like "(build123d)" or "(reusing perfboard.py)"
            first_line = re.sub(r"\s*\([^)]*(?:build123d|reusing|generator)[^)]*\)\.?$", "", first_line, flags=re.I).rstrip(".")
            if first_line:
                docs[sub.name.lower()] = first_line
        except Exception:
            continue
    return docs


def _match_part_doc(label: str, part_docs: dict[str, str]) -> str:
    low = label.lower()
    if low in part_docs:
        return part_docs[low]
    # Try stripping leading ref prefix (e.g. SD1_micro_sd_card -> micro_sd_card) or trailing _L/_R
    stripped = re.sub(r"^[a-z]+\d+_", "", low)
    stripped = re.sub(r"_(l|r|left|right|top|bot|bottom)$", "", stripped)
    if stripped in part_docs:
        return part_docs[stripped]
    # Token overlap fallback (substring or shared stem tokens, stripping underscores & digits)
    best_doc, best_score = "", 0
    raw_tokens = [t.rstrip("s") for t in re.split(r"[_\-\d\s]+", low) if len(t) >= 3]
    low_tokens = set(raw_tokens) - {"red", "black", "top", "bot", "lipo"}
    # Prefer hardware part types (socket/header/cap/plug) over mounted-module qualifiers (display/xiao)
    if low_tokens & {"socket", "header", "plug", "cap"}:
        low_tokens -= {"display", "xiao"}
    for pname, doc in part_docs.items():
        if pname in low or stripped in pname:
            return doc
        ptokens = {t.rstrip("s") for t in re.split(r"[_\-\d\s]+", pname) if len(t) >= 3}
        score = len(low_tokens & ptokens)
        if score > best_score:
            best_score = score
            best_doc = doc
    return best_doc if best_score >= 1 else ""


def _extract_schematic_bom(sch_path: Path, has_3d_wires: bool) -> tuple[list[BomRow], set[str]]:
    from kiutils.schematic import Schematic

    sch = Schematic.from_file(str(sch_path))
    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    all_refs: set[str] = set()

    for sym in sch.schematicSymbols:
        if not sym.inBom:
            continue
        props = {p.key: p.value for p in sym.properties}
        ref = props.get("Reference", "").strip()
        if not ref or ref.startswith("#"):
            continue
        val = props.get("Value", "").strip()
        mpn = (props.get("PartNumber") or props.get("MPN") or "").strip()
        desc = props.get("Description", "").strip()

        # Skip pure wire-harness schematic placeholders when actual 3D wires are measured directly
        if has_3d_wires and ("harness" in val.lower() or "wire-0.1sqmm" in props.get("Footprint", "").lower()):
            all_refs.add(ref.upper())
            continue

        all_refs.add(ref.upper())
        key = ("mpn", mpn) if mpn else ("val", val, desc)
        if key not in groups:
            groups[key] = {"refs": [], "value": val, "mpn": mpn, "desc": desc}
        groups[key]["refs"].append(ref)

    rows: list[BomRow] = []
    for data in groups.values():
        refs = sorted(data["refs"])
        ref_str = ", ".join(refs)
        prefix = "".join(ch for ch in refs[0] if ch.isalpha()).upper()
        cat = "Connectors & Hardware" if prefix in {"J", "P", "CON"} else "Electronics & Modules"
        name = data["value"].replace("_", " ")
        if len(refs) > 1 and prefix == "SW":
            name = "Tactile Push-Button Switch (6×6×4.3 mm)"
        rows.append(
            BomRow(
                category=cat,
                ref=ref_str,
                name=name,
                spec=data["desc"] or name,
                mpn=data["mpn"] or "—",
                qty=len(refs),
                unit="pcs",
                source="Schematic",
            )
        )
    return rows, all_refs


def _is_wire_compound(comp: Any) -> bool:
    if not getattr(comp, "children", None):
        return False
    child_labels = {getattr(c, "label", "") for c in comp.children}
    return "jacket" in child_labels and "conductor" in child_labels


def _analyze_wire(comp: Any, cut_margin_pct: float) -> WireCut:
    from build123d import GeomType

    jacket = next(c for c in comp.children if c.label == "jacket")
    conductor = next(c for c in comp.children if c.label == "conductor")

    j_solids = list(jacket.solids())
    j_vol = sum(s.volume for s in j_solids)
    lat_area = 0.0
    for s in j_solids:
        for f in s.faces():
            if f.geom_type != GeomType.PLANE:
                lat_area += f.area
    r_est = (2.0 * j_vol / lat_area) if lat_area > 1e-6 else 0.45
    od_est = 2.0 * r_est

    c_solids = list(conductor.solids())
    is_flex = len(c_solids) > 2

    best_awg, best_err = 28, 1e9
    for awg, (cond_d, flex_od, rigid_od) in AWG_TABLE.items():
        target_od = flex_od if is_flex else rigid_od
        err = abs(od_est - target_od)
        if err < best_err:
            best_err = err
            best_awg = awg

    cond_d, flex_od, rigid_od = AWG_TABLE[best_awg]
    nom_r = (flex_od if is_flex else rigid_od) / 2.0
    jacket_len = j_vol / (math.pi * nom_r * nom_r)

    c_vol = sum(s.volume for s in c_solids)
    if is_flex:
        strand_r = (cond_d / 3.0) / 2.0
        strip_total = c_vol / (7.0 * math.pi * strand_r * strand_r) if strand_r > 0 else 4.0
    else:
        cond_r = cond_d / 2.0
        strip_total = c_vol / (math.pi * cond_r * cond_r) if cond_r > 0 else 4.0

    exact_mm = round(jacket_len + strip_total, 1)
    cut_mm = math.ceil(exact_mm * (1.0 + cut_margin_pct / 100.0))

    bb = comp.bounding_box()
    if is_flex:
        side = "Off-Board / Flex"
    elif bb.min.Z < -0.55 and bb.max.Z < 2.20:
        side = "PCB Bottom"
    else:
        side = "PCB Top"

    return WireCut(
        net=comp.label or "unnamed_wire",
        wire_type="Flexible (Silicone)" if is_flex else "Solid-Core (PVC)",
        awg=best_awg,
        color=_color_name_from_bd(getattr(jacket, "color", None)),
        side=side,
        exact_mm=exact_mm,
        cut_mm=float(cut_mm),
    )


def _safe_mass(shape: Any) -> float | None:
    try:
        m = float(shape.mass())
        return round(m, 2) if m > 0 else None
    except Exception:
        return None


def _inspect_assembly(asm_path: Path, cut_margin_pct: float) -> tuple[list[CadItemInfo], list[WireCut]]:
    spec = importlib.util.spec_from_file_location("bom_target_asm", str(asm_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load assembly script: {asm_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    build_fn = getattr(mod, "build_assembly", None) or getattr(mod, "build", None)
    if build_fn is None:
        raise RuntimeError(f"Assembly script {asm_path} has neither build_assembly() nor build().")
    root = build_fn()

    cad_items: list[CadItemInfo] = []
    wires: list[WireCut] = []

    def visit(node: Any, depth: int = 0) -> None:
        label = getattr(node, "label", "") or ""
        children = getattr(node, "children", None) or []

        if _is_wire_compound(node):
            wires.append(_analyze_wire(node, cut_margin_pct))
            return

        is_container = depth == 0 or (
            depth == 1
            and len(children) > 3
            and any(_is_wire_compound(c) for c in children)
        )
        if is_container and children:
            for ch in children:
                visit(ch, depth + 1)
            return

        if label:
            bb = node.bounding_box()
            mat = getattr(node, "material", None)
            mat_name = getattr(mat, "name", "") if mat is not None else ""
            cad_items.append(
                CadItemInfo(
                    label=label,
                    bbox_size=(round(bb.size.X, 2), round(bb.size.Y, 2), round(bb.size.Z, 2)),
                    mass_g=_safe_mass(node),
                    mat_name=str(mat_name),
                )
            )

    visit(root, 0)
    return cad_items, wires


def _cad_group_key_and_ref(label: str) -> tuple[str, str]:
    """Normalize paired CAD labels (e.g. CAP1_red/CAP2_red, U1_round_female_socket_L/R) for clean grouping."""
    m_lr = re.match(r"^(.+)_(L|R)$", label)
    if m_lr:
        return re.sub(r"^[A-Za-z]+\d+_", "", m_lr.group(1)), "—"
    m_ref = re.match(r"^([A-Za-z]+)(\d+)_(.+)$", label)
    if m_ref:
        prefix, num, rest = m_ref.group(1), m_ref.group(2), m_ref.group(3)
        gkey = f"{prefix}_{rest}" if prefix.lower() in {"cap", "kapton"} else rest
        return gkey, f"{prefix.upper()}{num}"
    m_ref2 = re.match(r"^([A-Za-z]+)_(\d+)_(.+)$", label)
    if m_ref2:
        prefix, num, rest = m_ref2.group(1), m_ref2.group(2), m_ref2.group(3)
        gkey = f"{prefix}_{rest}" if prefix.lower() in {"cap", "kapton"} else rest
        return gkey, f"{prefix.upper()}{num}"
    return label, "—"


def _classify_cad_part(label: str, mat_name: str, doc: str) -> tuple[str, bool]:
    low = re.sub(r"[_\-\d]+", " ", f"{label} {mat_name} {doc}".lower())
    # Check electrical/hardware keywords BEFORE 3D-printed (so 'display' or 'tin-plated' never matches 'pla')
    if re.search(r"\b(perfboard|kapton|tape|insulator)\b", low):
        return "Perfboards & Consumables", False
    if re.search(r"\b(socket|sockets|header|plug|jst|connector|cap|screw|nut|standoff)\b", low):
        return "Connectors & Hardware", False
    if re.search(r"\b(printed|shell|enclosure|pla|petg)\b", low):
        return "3D-Printed Mechanical", True
    if re.search(r"\b(sd|microsd|display|mcu|sensor|battery|antenna)\b", low):
        return "Electronics & Modules", False
    return "Mechanical & Hardware", False


def _humanize_label(key: str) -> str:
    acronyms = {"jst": "JST", "xh": "XH", "sd": "SD", "pcb": "PCB", "ufl": "U.FL", "usb": "USB", "lipo": "LiPo"}
    return " ".join(acronyms.get(w.lower(), w.capitalize()) for w in key.split("_") if w)


def _is_covered_by_schematic(label: str, sch_refs: set[str]) -> bool:
    """Return True if a CAD part represents the exact physical body of a schematic symbol."""
    m = re.match(r"^([A-Za-z]+\d+)_(.+)$", label)
    if not m:
        return False
    ref = m.group(1).upper()
    rest = m.group(2).lower()
    if ref not in sch_refs:
        return False
    # Exclude auxiliary mechanical hardware mounted for/mating with a schematic RefDes
    # (e.g. U1_round_female_socket_L, U1_round_male_header_L, J1_jst_xh_2pin_plug)
    if any(k in rest for k in ("socket", "header", "plug", "cap", "bracket")):
        return False
    return True


def _build_unified_bom(
    project_name: str,
    sch_path: Path | None,
    asm_path: Path | None,
    parts_dir: Path | None,
    cut_margin_pct: float,
) -> tuple[list[BomRow], list[WireCut], dict[str, Any]]:
    part_docs = _read_part_docstrings(parts_dir)
    cad_items: list[CadItemInfo] = []
    wires: list[WireCut] = []
    if asm_path:
        cad_items, wires = _inspect_assembly(asm_path, cut_margin_pct)

    rows: list[BomRow] = []
    sch_refs: set[str] = set()
    if sch_path:
        sch_rows, sch_refs = _extract_schematic_bom(sch_path, has_3d_wires=bool(wires))
        rows.extend(sch_rows)

    # Group CAD-only items (skipping visual helpers and bodies already represented by schematic symbols)
    cad_groups: dict[str, list[tuple[CadItemInfo, str]]] = {}
    for item in cad_items:
        low = item.label.lower()
        if any(k in low for k in HELPER_KEYWORDS):
            continue
        if _is_covered_by_schematic(item.label, sch_refs):
            continue
        gkey, ref = _cad_group_key_and_ref(item.label)
        cad_groups.setdefault(gkey, []).append((item, ref))

    printed_total_g = 0.0
    mech_idx = 1
    pb_idx = 1
    for gkey, members in cad_groups.items():
        first_item = members[0][0]
        doc = _match_part_doc(first_item.label, part_docs)
        cat, is_printed = _classify_cad_part(first_item.label, first_item.mat_name, doc)

        refs = [r for _, r in members if r != "—"]
        if refs:
            ref_str = ", ".join(sorted(refs))
        elif is_printed:
            ref_str = f"MECH{mech_idx}"
            mech_idx += 1
        elif cat == "Perfboards & Consumables":
            ref_str = f"PB{pb_idx}"
            pb_idx += 1
        else:
            ref_str = "—"

        bx, by, bz = first_item.bbox_size
        dim_str = f"{bx:.1f} × {by:.1f} × {bz:.1f} mm"
        spec_txt = f"{doc} ({dim_str})" if doc else dim_str

        masses = [it.mass_g for it, _ in members if it.mass_g is not None]
        mass_g = round(sum(masses), 2) if masses else None
        if is_printed and mass_g is not None:
            printed_total_g += mass_g

        mpn = f"STL: {first_item.label}.stl" if is_printed else "—"
        rows.append(
            BomRow(
                category=cat,
                ref=ref_str,
                name=_humanize_label(gkey),
                spec=spec_txt,
                mpn=mpn,
                qty=len(members),
                unit="pcs",
                mass_g=mass_g,
                source="CAD",
            )
        )

    # Aggregate wire spool summary rows
    wire_by_spec: dict[tuple[int, str], dict[str, Any]] = defaultdict(lambda: {"exact": 0.0, "cut": 0.0, "colors": set(), "count": 0})
    for w in wires:
        k = (w.awg, w.wire_type)
        wire_by_spec[k]["exact"] += w.exact_mm
        wire_by_spec[k]["cut"] += w.cut_mm
        wire_by_spec[k]["colors"].add(w.color)
        wire_by_spec[k]["count"] += 1

    for (awg, wtype), agg in sorted(wire_by_spec.items()):
        colors_str = ", ".join(sorted(agg["colors"]))
        cut_cm = math.ceil(agg["cut"] / 10.0)
        rows.append(
            BomRow(
                category="Perfboards & Consumables",
                ref=f"W-{awg}{'F' if 'Flex' in wtype else 'S'}",
                name=f"{awg} AWG {wtype} Hookup Wire",
                spec=f"{agg['count']} leads ({colors_str}) — {agg['exact']:.0f} mm net, {agg['cut']:.0f} mm w/ +{cut_margin_pct:.0f}% cut margin",
                mpn=f"{awg}AWG-{'SILICONE' if 'Flex' in wtype else 'SOLID'}",
                qty=cut_cm,
                unit="cm",
                source="CAD-Wire",
            )
        )

    summary = {
        "project_name": project_name,
        "unique_items": len(rows),
        "printed_mass_g": round(printed_total_g, 2),
        "wire_count": len(wires),
        "wire_exact_mm": round(sum(w.exact_mm for w in wires), 1),
        "wire_cut_mm": round(sum(w.cut_mm for w in wires), 0),
        "cut_margin_pct": cut_margin_pct,
    }
    return rows, wires, summary


def _render_markdown(rows: list[BomRow], wires: list[WireCut], summary: dict[str, Any]) -> str:
    cat_order = [
        "Electronics & Modules",
        "Connectors & Hardware",
        "Perfboards & Consumables",
        "3D-Printed Mechanical",
        "Mechanical & Hardware",
    ]
    by_cat: dict[str, list[BomRow]] = defaultdict(list)
    for r in rows:
        by_cat[r.category].append(r)

    lines = [
        f"# {summary['project_name']} — Bill of Materials (BOM)",
        "",
        "> Auto-generated directly from the KiCad schematic, CAD part scripts, and 3D `build123d` assembly via `build.py --bom`.",
        "",
        "## Summary",
        f"- **Unique BOM Line Items:** `{summary['unique_items']}`",
        f"- **Total 3D-Printed Filament Mass:** `{summary['printed_mass_g']:.2f} g`",
        f"- **3D-Routed Wires:** `{summary['wire_count']}` leads (`{summary['wire_exact_mm']:.0f} mm` exact / `{summary['wire_cut_mm']:.0f} mm` cut total incl. `+{summary['cut_margin_pct']:.0f}%` allowance)",
        "",
    ]

    sec_num = 1
    for cat in cat_order:
        items = by_cat.get(cat)
        if not items:
            continue
        lines.append(f"## {sec_num}. {cat}")
        sec_num += 1
        if cat == "3D-Printed Mechanical":
            lines.append("| Ref | Part | Specification | MPN / Search | Qty | Mass (g) |")
            lines.append("| :--- | :--- | :--- | :--- | :---: | :---: |")
            for r in items:
                m_str = f"{r.mass_g:.2f}" if r.mass_g is not None else "—"
                lines.append(f"| `{r.ref}` | **{r.name}** | {r.spec} | `{r.mpn}` | {r.qty} {r.unit} | {m_str} |")
        else:
            lines.append("| Ref | Part | Specification | MPN / Search | Qty |")
            lines.append("| :--- | :--- | :--- | :--- | :---: |")
            for r in items:
                lines.append(f"| `{r.ref}` | **{r.name}** | {r.spec} | `{r.mpn}` | {r.qty} {r.unit} |")
        lines.append("")

    if wires:
        lines.append(f"## {sec_num}. Wire Cut-List (Measured from 3D CAD Harness)")
        lines.append("| Net Name | Routing | Type | AWG | Color | Exact 3D Length (mm) | Cut Length (+15%) |")
        lines.append("| :--- | :--- | :--- | :---: | :--- | :---: | :---: |")
        for w in sorted(wires, key=lambda x: (x.side, x.awg, x.net)):
            lines.append(
                f"| `{w.net}` | {w.side} | {w.wire_type} | {w.awg} | {w.color} | {w.exact_mm:.1f} mm | **{w.cut_mm:.0f} mm** |"
            )
        lines.append("")

        by_spool: dict[tuple[int, str, str], tuple[int, float]] = defaultdict(lambda: (0, 0.0))
        for w in wires:
            k = (w.awg, w.wire_type, w.color)
            cnt, tot = by_spool[k]
            by_spool[k] = (cnt + 1, tot + w.cut_mm)
        lines.append("### Wire Totals by Gauge & Color")
        lines.append("| AWG | Type | Color | Leads | Total Cut Length |")
        lines.append("| :---: | :--- | :--- | :---: | :---: |")
        for (awg, wtype, col), (cnt, tot) in sorted(by_spool.items()):
            lines.append(f"| {awg} | {wtype} | {col} | {cnt} | **{tot:.0f} mm** |")
        lines.append("")

    return "\n".join(lines)


def _write_csv(rows: list[BomRow], out_csv: Path) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Item", "Category", "Ref", "Part", "Specification", "MPN", "Qty", "Unit", "Mass_g", "Source"])
        for idx, r in enumerate(rows, 1):
            w.writerow([
                idx,
                r.category,
                r.ref,
                r.name,
                r.spec,
                r.mpn,
                r.qty,
                r.unit,
                f"{r.mass_g:.2f}" if r.mass_g is not None else "",
                r.source,
            ])


def main() -> None:
    ap = argparse.ArgumentParser(description="Generic zero-config Hardware-as-Code BOM generator (KiCad + build123d).")
    ap.add_argument("--project-name", required=True, help="Human-readable product name for BOM header")
    ap.add_argument("--schematic", default=None, help="Path to KiCad .kicad_sch file")
    ap.add_argument("--assembly", default=None, help="Path to build123d assembly .py script")
    ap.add_argument("--parts-dir", default=None, help="Path to cad/parts directory (reads part docstrings automatically)")
    ap.add_argument("--wire-margin", type=float, default=15.0, help="Bench wire cut margin percentage (default: 15)")
    ap.add_argument("--out-md", default=None, help="Output Markdown BOM path (e.g. BOM.md)")
    ap.add_argument("--out-csv", default=None, help="Output CSV BOM path (e.g. dist/BOM.csv)")
    args = ap.parse_args()

    if not args.out_md and not args.out_csv:
        raise SystemExit("[FAIL] Specify at least one of --out-md or --out-csv.")

    sch_path = Path(args.schematic) if args.schematic else None
    asm_path = Path(args.assembly) if args.assembly else None
    parts_dir = Path(args.parts_dir) if args.parts_dir else None

    rows, wires, summary = _build_unified_bom(
        project_name=args.project_name,
        sch_path=sch_path,
        asm_path=asm_path,
        parts_dir=parts_dir,
        cut_margin_pct=args.wire_margin,
    )

    if args.out_md:
        out_md = Path(args.out_md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(_render_markdown(rows, wires, summary), encoding="utf-8")
        print(f"Wrote Markdown BOM -> {out_md} ({len(rows)} items, {len(wires)} wires, {summary['printed_mass_g']:.2f} g printed)")

    if args.out_csv:
        out_csv = Path(args.out_csv)
        _write_csv(rows, out_csv)
        print(f"Wrote CSV BOM      -> {out_csv}")


if __name__ == "__main__":
    main()
