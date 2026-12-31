"""Simple offscreen CAD renderer (PyVista + Build123d) for AI visual checks.

Renders 5 standard 1K views (iso, iso_back, top, front, right) from:
  - STEP files (.step, .stp)
  - Mesh files (.stl, .obj, .ply)
  - Build123d Python scripts (.py)

Usage:
    python render.py path/to/part.step --out path/to/output_dir
    python render.py path/to/part.py --out path/to/output_dir
"""

import argparse
import importlib.util
import inspect
import sys
import tempfile
from pathlib import Path

import pyvista as pv

DEFAULT_COLOR = (0.72, 0.74, 0.78)
IMAGE_SIZE = (1024, 1024)

VIEWS = {
    "iso":      (( 1.0, -1.0, 0.8), (0.0, 0.0, 1.0)),
    "iso_back": ((-1.0,  1.0, 0.8), (0.0, 0.0, 1.0)),
    "top":      (( 0.0,  0.0, 1.0), (0.0, 1.0, 0.0)),
    "front":    (( 0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
    "right":    (( 1.0,  0.0, 0.0), (0.0, 0.0, 1.0)),
}


def _to_rgb(color):
    if isinstance(color, str):
        return color
    try:
        vals = tuple(color)
        if len(vals) >= 3:
            return tuple(float(v) for v in vals[:3])
    except TypeError:
        pass
    return DEFAULT_COLOR


def _iter_leaves(shape, parent_loc=None, color=None):
    from build123d import Compound, Location

    parent_loc = parent_loc or Location()
    color = getattr(shape, "color", None) or color
    children = list(shape.children) if isinstance(shape, Compound) else []
    if not children:
        yield parent_loc * shape, color
        return
    next_loc = parent_loc * shape.location
    for child in children:
        yield from _iter_leaves(child, next_loc, color)


def _collect_shapes(obj, color_map=None):
    items = []
    if obj is None:
        return items
    if isinstance(obj, dict):
        for key, val in obj.items():
            mapped = color_map.get(key) if color_map else None
            for leaf, c in _iter_leaves(val, color=mapped):
                items.append((leaf, _to_rgb(c)))
    elif isinstance(obj, (list, tuple)):
        for elem in obj:
            items.extend(_collect_shapes(elem, color_map))
    else:
        for leaf, c in _iter_leaves(obj):
            items.append((leaf, _to_rgb(c)))
    return items


def _find_builder(module, stem):
    for name in ("build_assembly", "build", f"make_{stem}", f"build_{stem}"):
        fn = getattr(module, name, None)
        if callable(fn):
            return fn
    candidates = [
        fn for name, fn in inspect.getmembers(module, inspect.isfunction)
        if fn.__module__ == module.__name__ and name.startswith(("make_", "build_"))
    ]
    if len(candidates) == 1:
        return candidates[0]
    raise ValueError(f"Could not find a unique build()/make_<name>() function in {module.__file__}")


def _shapes_to_meshes(items):
    from build123d import export_stl

    meshes = []
    with tempfile.TemporaryDirectory(prefix="cad_render_") as tmp:
        tmp_dir = Path(tmp)
        for i, (shape, color) in enumerate(items):
            stl_path = str(tmp_dir / f"{i}.stl")
            export_stl(shape, stl_path, tolerance=0.02, angular_tolerance=0.2)
            mesh = pv.read(stl_path)
            if mesh.n_points:
                meshes.append((mesh, color))
    return meshes


def _load_meshes(target):
    ext = target.suffix.lower()
    if ext in {".stl", ".obj", ".ply"}:
        mesh = pv.read(str(target))
        return [(mesh, DEFAULT_COLOR)] if mesh.n_points else []

    if ext in {".step", ".stp"}:
        from build123d import import_step

        return _shapes_to_meshes(_collect_shapes(import_step(str(target))))

    if ext == ".py":
        py_dir = str(target.parent)
        added = py_dir not in sys.path
        if added:
            sys.path.insert(0, py_dir)
        try:
            spec = importlib.util.spec_from_file_location(target.stem, str(target))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            result = _find_builder(module, target.stem)()
            colors = getattr(module, "COLORS", None)
            return _shapes_to_meshes(_collect_shapes(result, colors if isinstance(colors, dict) else None))
        finally:
            if added and py_dir in sys.path:
                sys.path.remove(py_dir)

    raise ValueError(f"Unsupported file type: {ext}")


def render(target, out_dir):
    """Render 5 standard 1K views of a .step, .stl, or Build123d .py file into out_dir."""
    if not out_dir:
        raise ValueError("out_dir is required; pass --out <dir> explicitly.")
    target_path = Path(target).resolve()
    meshes = _load_meshes(target_path)
    if not meshes:
        raise ValueError("No renderable geometry found.")

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    bounds = [m.bounds for m, _ in meshes]
    xmin, xmax = min(b[0] for b in bounds), max(b[1] for b in bounds)
    ymin, ymax = min(b[2] for b in bounds), max(b[3] for b in bounds)
    zmin, zmax = min(b[4] for b in bounds), max(b[5] for b in bounds)

    center = ((xmin + xmax) / 2.0, (ymin + ymax) / 2.0, (zmin + zmax) / 2.0)
    dist = 2.5 * max(((xmax - xmin) ** 2 + (ymax - ymin) ** 2 + (zmax - zmin) ** 2) ** 0.5, 1.0)

    written = []
    for name, (direction, up) in VIEWS.items():
        mag = (direction[0] ** 2 + direction[1] ** 2 + direction[2] ** 2) ** 0.5
        cam_pos = tuple(center[i] + direction[i] / mag * dist for i in range(3))

        pl = pv.Plotter(off_screen=True, window_size=IMAGE_SIZE)
        pl.set_background("white")
        for mesh, color in meshes:
            pl.add_mesh(mesh, color=color, specular=0.3)
        pl.camera_position = [cam_pos, center, up]
        pl.reset_camera()
        pl.camera.zoom(1.15)
        pl.reset_camera_clipping_range()

        file_path = out_path / f"{name}.png"
        pl.screenshot(str(file_path))
        pl.close()
        written.append(file_path)

    return written


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Render 5 standard 1K views of a CAD part or assembly.")
    parser.add_argument("target", help="Path to .step, .stl, .obj, .ply, or Build123d .py file")
    parser.add_argument("--out", dest="out_dir", required=True, help="Output directory for rendered PNGs (required)")
    args = parser.parse_args()
    for p in render(args.target, out_dir=args.out_dir):
        print(p)
