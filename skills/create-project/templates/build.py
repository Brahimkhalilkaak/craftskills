"""Generic Hardware-as-Code Build Entry Point.

Zero-config build script that auto-discovers your project's schematic, CAD parts,
3D-printed shells, assemblies, 2D drawings, Three.js SOP, and unified BOM from
the standard project layout.

Usage:
  python build.py                  # Build schematic + parts + assembly + STLs + SOP + BOM
  python build.py --schematic      # Regenerate KiCad schematic files in electronics/
  python build.py --parts          # Build all individual CAD part .step files
  python build.py --assembly       # Build sub-assemblies + main assembly .step + audits
  python build.py --stl            # Export print-ready STLs for all 3D-printed parts
  python build.py --drawings       # Regenerate 2D technical drawings (PDF + PNG)
  python build.py --sop            # Export Three.js SOP GLBs + sop.json into sop/animation/
  python build.py --bom            # Generate complete BOM.md + dist/BOM.csv + wire cut-list
  python build.py --release        # Package dist/<project>_release.zip for GitHub Releases
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT_SLUG = ROOT.name
_ACRONYMS = {"ai", "iot", "rf", "usb", "led", "pcb", "mcu", "ble", "gps", "diy"}
PROJECT_TITLE = " ".join(
    w.upper() if w.lower() in _ACRONYMS else w.capitalize()
    for w in PROJECT_SLUG.replace("-", "_").split("_")
    if w
)

PARTS_DIR = ROOT / "cad" / "parts"
ASM_DIR = ROOT / "cad" / "assembly" / "main_assembly"
ELEC_DIR = ROOT / "electronics"
SOP_DIR = ROOT / "sop" / "animation"
DIST_DIR = ROOT / "dist"
SKILLS_DIR = ROOT.parent / ".agents" / "skills"


def _run(cmd: list[str], label: str) -> None:
    print(f"\n==> {label}")
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        raise SystemExit(f"[FAIL] {label} exited with code {res.returncode}")


def _find_kicad_cli() -> str | None:
    on_path = shutil.which("kicad-cli")
    if on_path:
        return on_path
    for ver in ("10.0", "9.0", "8.0"):
        candidate = Path(rf"C:\Program Files\KiCad\{ver}\bin\kicad-cli.exe")
        if candidate.exists():
            return str(candidate)
    return None


def _find_schematic() -> Path | None:
    preferred = ELEC_DIR / f"{PROJECT_SLUG}.kicad_sch"
    if preferred.exists():
        return preferred
    matches = sorted(ELEC_DIR.glob("*.kicad_sch")) if ELEC_DIR.exists() else []
    return matches[0] if matches else None


def _find_assembly_scripts() -> list[Path]:
    """Return assembly scripts ordered so sub-assemblies run before the main assembly."""
    if not ASM_DIR.exists():
        return []
    scripts = sorted(p for p in ASM_DIR.glob("*.py") if not p.name.startswith("_"))

    def _priority(p: Path) -> tuple[int, str]:
        stem = p.stem.lower()
        is_main = stem == PROJECT_SLUG.lower() or stem.startswith("main")
        return (1 if is_main else 0, stem)

    return sorted(scripts, key=_priority)


def _find_main_assembly() -> Path | None:
    scripts = _find_assembly_scripts()
    return scripts[-1] if scripts else None


def _discover_printed_parts() -> list[tuple[str, str, str]]:
    """Auto-discover custom 3D-printed parts in cad/parts/ (PLA/PETG/TPU or '3D-printed' docstring)."""
    if not PARTS_DIR.exists():
        return []
    found: list[tuple[str, str, str]] = []
    for sub in sorted(p for p in PARTS_DIR.iterdir() if p.is_dir()):
        script = sub / f"{sub.name}.py"
        if not script.exists():
            continue
        text = script.read_text(encoding="utf-8", errors="ignore")
        try:
            doc = ast.get_docstring(ast.parse(text)) or ""
        except Exception:
            doc = ""
        first_line = doc.strip().splitlines()[0].strip() if doc.strip() else ""
        is_printed = bool(
            re.search(r"plastics\.(pla|petg|tpu)\s*\(", text)
            or re.search(r"\b3d[- ]printed\b", first_line, flags=re.I)
        )
        if not is_printed:
            continue
        title = sub.name.replace("_", " ").title()
        if "plastics.petg" in text:
            material = "PETG"
        elif "plastics.tpu" in text:
            material = "TPU"
        else:
            material = "Matte Charcoal PLA" if "charcoal" in first_line.lower() else "PLA"
        found.append((sub.name, title, material))
    return found


def build_schematic() -> None:
    gen_sch = ELEC_DIR / "gen_schematic.py"
    if not gen_sch.exists():
        print("[NOTE] electronics/gen_schematic.py not found; skipping schematic.")
        return
    _run([sys.executable, str(gen_sch)], "Schematic (KiCad via kiutils)")


def build_parts() -> None:
    if not PARTS_DIR.exists():
        return
    part_scripts = sorted(
        p / f"{p.name}.py" for p in PARTS_DIR.iterdir() if p.is_dir() and (p / f"{p.name}.py").exists()
    )
    for script in part_scripts:
        _run([sys.executable, str(script)], f"CAD Part: {script.parent.name}")


def build_assembly() -> None:
    scripts = _find_assembly_scripts()
    if not scripts:
        print("[NOTE] No assembly scripts found in cad/assembly/main_assembly/.")
        return
    for idx, script in enumerate(scripts):
        kind = "Main Assembly + Audits" if idx == len(scripts) - 1 else f"Sub-Assembly: {script.stem}"
        _run([sys.executable, str(script)], kind)


def build_stl() -> None:
    from build123d import export_stl

    printed = _discover_printed_parts()
    if not printed:
        print("[NOTE] No 3D-printed parts detected in cad/parts/.")
        return
    out_dir = DIST_DIR / "3d_print"
    out_dir.mkdir(parents=True, exist_ok=True)
    for part_name, _, _ in printed:
        script = PARTS_DIR / part_name / f"{part_name}.py"
        spec = importlib.util.spec_from_file_location(f"stl_{part_name}", str(script))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        shape = mod.build()
        part_stl = PARTS_DIR / part_name / f"{part_name}.stl"
        dist_stl = out_dir / f"{part_name}.stl"
        export_stl(shape, str(part_stl), tolerance=0.01, angular_tolerance=0.1)
        shutil.copy2(part_stl, dist_stl)
        print(f"Exported STL: {dist_stl} ({dist_stl.stat().st_size / 1024:.1f} KB)")


def build_drawings() -> None:
    drawings_py = SKILLS_DIR / "technical-drawing" / "scripts" / "drawings.py"
    if not drawings_py.exists():
        raise SystemExit(f"[FAIL] technical-drawing skill script not found: {drawings_py}")
    for part_name, title, material in _discover_printed_parts():
        script = PARTS_DIR / part_name / f"{part_name}.py"
        out_dir = PARTS_DIR / part_name / "drawings"
        _run(
            [
                sys.executable,
                str(drawings_py),
                str(script),
                "--out",
                str(out_dir),
                "--title",
                title,
                "--material",
                material,
            ],
            f"2D Drawing: {part_name}",
        )


def build_sop() -> None:
    sop_script = ROOT / "ai_gen_script" / "export_sop_animation.py"
    if not sop_script.exists():
        print("[NOTE] ai_gen_script/export_sop_animation.py not found; skipping SOP.")
        return
    _run([sys.executable, str(sop_script)], "SOP Animation GLBs + sop.json")


def build_bom() -> None:
    bom_py = SKILLS_DIR / "gen-bom" / "scripts" / "bom.py"
    if not bom_py.exists():
        raise SystemExit(f"[FAIL] gen-bom skill script not found: {bom_py}")
    sch_file = _find_schematic()
    if sch_file is None and (ELEC_DIR / "gen_schematic.py").exists():
        build_schematic()
        sch_file = _find_schematic()
    main_asm = _find_main_assembly()
    cmd = [
        sys.executable,
        str(bom_py),
        "--project-name",
        PROJECT_TITLE,
        "--parts-dir",
        str(PARTS_DIR),
        "--out-md",
        str(ROOT / "BOM.md"),
        "--out-csv",
        str(DIST_DIR / "BOM.csv"),
    ]
    if sch_file is not None:
        cmd.extend(["--schematic", str(sch_file)])
    if main_asm is not None:
        cmd.extend(["--assembly", str(main_asm)])
    _run(cmd, "Unified Bill of Materials (BOM.md + dist/BOM.csv)")


def build_release() -> None:
    build_schematic()
    build_assembly()
    build_stl()
    build_drawings()
    build_sop()
    build_bom()

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = DIST_DIR / f"{PROJECT_SLUG}_release.zip"

    elec_dist = DIST_DIR / "electronics"
    elec_dist.mkdir(parents=True, exist_ok=True)
    sch_file = _find_schematic()
    kicad_cli = _find_kicad_cli()
    if kicad_cli and sch_file and sch_file.exists():
        _run([kicad_cli, "sch", "export", "pdf", "-o", str(elec_dist / f"{PROJECT_SLUG}.pdf"), str(sch_file)], "Release Schematic PDF")
        _run([kicad_cli, "sch", "export", "bom", "-o", str(elec_dist / "bom.csv"), str(sch_file)], "Release KiCad BOM CSV")
        _run([kicad_cli, "sch", "export", "netlist", "-o", str(elec_dist / f"{PROJECT_SLUG}.net"), str(sch_file)], "Release Netlist")
    else:
        print("[NOTE] kicad-cli or schematic not found; skipping release schematic PDF/BOM/netlist exports.")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for step_f in sorted(ASM_DIR.glob("*.step")):
            if step_f.stem.startswith(PROJECT_SLUG):
                zf.write(step_f, f"cad/{step_f.name}")
        for part_name, _, _ in _discover_printed_parts():
            stl = DIST_DIR / "3d_print" / f"{part_name}.stl"
            if stl.exists():
                zf.write(stl, f"3d_print/{part_name}.stl")
            pdf = PARTS_DIR / part_name / "drawings" / f"{part_name}.pdf"
            if pdf.exists():
                zf.write(pdf, f"drawings/{part_name}.pdf")
        for f in sorted(elec_dist.glob("*")):
            if f.is_file():
                zf.write(f, f"electronics/{f.name}")
        sop_json = SOP_DIR / "sop.json"
        if sop_json.exists():
            zf.write(sop_json, "sop/sop.json")
        if (SOP_DIR / "models").exists():
            for glb in sorted((SOP_DIR / "models").glob("*.glb")):
                zf.write(glb, f"sop/models/{glb.name}")
        for bom_src, bom_arc in ((ROOT / "BOM.md", "BOM.md"), (DIST_DIR / "BOM.csv", "BOM.csv")):
            if bom_src.exists():
                zf.write(bom_src, bom_arc)

    print(f"\n[OK] Packaged release bundle -> {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Build {PROJECT_TITLE} hardware artifacts from source.")
    parser.add_argument("--all", action="store_true", help="Build schematic, parts, assembly, STLs, SOP GLBs, and BOM (default)")
    parser.add_argument("--schematic", action="store_true", help="Regenerate KiCad schematic files")
    parser.add_argument("--parts", action="store_true", help="Build all individual CAD part .step files")
    parser.add_argument("--assembly", action="store_true", help="Build assembly .step files + audits")
    parser.add_argument("--stl", action="store_true", help="Export 3D-print STLs for custom printed parts")
    parser.add_argument("--drawings", action="store_true", help="Regenerate 2D technical drawings (PDF + PNG)")
    parser.add_argument("--sop", action="store_true", help="Export Three.js SOP GLBs + sop.json")
    parser.add_argument("--bom", action="store_true", help="Generate complete BOM.md + dist/BOM.csv + wire cut-list")
    parser.add_argument("--release", action="store_true", help="Build everything and package dist/ release zip")
    args = parser.parse_args()

    if args.release:
        build_release()
        return

    any_flag = any([args.all, args.schematic, args.parts, args.assembly, args.stl, args.drawings, args.sop, args.bom])
    run_all = args.all or not any_flag

    if run_all or args.schematic:
        build_schematic()
    if run_all or args.parts:
        build_parts()
    if run_all or args.assembly:
        build_assembly()
    if run_all or args.stl:
        build_stl()
    if args.drawings:
        build_drawings()
    if run_all or args.sop:
        build_sop()
    if run_all or args.bom:
        build_bom()

    print("\n[DONE] Build complete.")


if __name__ == "__main__":
    main()
