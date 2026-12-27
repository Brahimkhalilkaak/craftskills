"""Parametric double-sided FR4 perfboard (2.54 mm pitch), build123d.

Generates standard green double-sided plated-through-hole perfboards of any
width x height (mm) with:
  - Auto-fitted 2.54 mm plated through-hole grid & HASL pads on both sides
  - 4x unplated corner mounting holes
  - Oval edge solder pads along both short edges (between corner holes)
  - Coordinate silkscreen: letters (A..Z/AA..) along one short edge,
    numbers (1..N) along one long edge, and size label (W*HMM) on the opposite long edge

Origin: board center, PCB bottom at Z = 0, top face at Z = thickness.
Joints: "bottom" at Z = 0, "top" at Z = thickness.

Usage:
    python perfboard.py --width 50 --height 70
    python perfboard.py --width 50 --height 50 --output ./exports/perfboard_5x5cm.step
"""

import argparse
from pathlib import Path

from build123d import (
    BuildSketch,
    Circle,
    Color,
    Compound,
    GridLocations,
    Location,
    Locations,
    Mode,
    Pos,
    Rectangle,
    RigidJoint,
    Rot,
    SlotOverall,
    Text,
    export_step,
    extrude,
)
from bd_materials import finishes, metals, plastics, resins

# ---------------- default dimensions (mm) ----------------
PCB_X, PCB_Y, PCB_T = 50.0, 70.0, 1.6
PITCH = 2.54
COLS, ROWS = 18, 24                    # default 50 x 70 mm grid

HOLE_D = 1.0                           # grid through-hole diameter
PAD_D = 1.8                            # round HASL pad OD
PAD_T = 0.035

MOUNT_INSET = 2.0                      # unplated corner mounting hole center from edges
MOUNT_HOLE_D = 2.2

EDGE_PAD_W = 1.7                       # oval edge solder pads along the two short edges
EDGE_PAD_L = 3.2
EDGE_PAD_INSET = 2.0                   # center distance from short edges

MARGIN_PLAIN = 3.2                     # margin on sides without oval pads (silkscreen + corner holes)
MARGIN_OVAL = 5.2                      # margin on sides with oval pads (oval pads + letters)

COLORS = {
    "pcb": "#168f48",
    "pads": "#d8dce0",
    "silk": "#e8f2ea",
}

_TIN = finishes.tin_plate()
MATERIALS = {
    "pcb": plastics.fr4(color=COLORS["pcb"]),
    "pads": metals.copper(finish=_TIN),
    "silk": resins.custom_resin("Epoxy ink", 1500, color=COLORS["silk"]),
}
MATERIAL = MATERIALS["pcb"]


def _row_label(idx):
    """0-indexed -> A..Z, AA..AZ, BA.."""
    chars = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _resolve_grid(width, height, thickness, cols, rows, pitch):
    if width < 20.0 or height < 20.0:
        raise ValueError(f"Board size must be at least 20 x 20 mm (got {width} x {height})")
    if thickness <= 0 or pitch <= 0:
        raise ValueError("thickness and pitch must be > 0")

    landscape = width > height
    mx = MARGIN_OVAL if landscape else MARGIN_PLAIN
    my = MARGIN_PLAIN if landscape else MARGIN_OVAL

    if cols is None:
        cols = max(1, int((width - 2.0 * mx) // pitch) + 1)
    if rows is None:
        rows = max(1, int((height - 2.0 * my) // pitch) + 1)

    if not isinstance(cols, int) or cols < 1 or not isinstance(rows, int) or rows < 1:
        raise ValueError(f"cols and rows must be integers >= 1 (got cols={cols!r}, rows={rows!r})")

    span_x = (cols - 1) * pitch + PAD_D
    span_y = (rows - 1) * pitch + PAD_D
    if span_x >= width - 1.0:
        raise ValueError(f"{cols} columns (span {span_x:.2f} mm) do not fit in width {width} mm")
    if span_y >= height - 1.0:
        raise ValueError(f"{rows} rows (span {span_y:.2f} mm) do not fit in height {height} mm")

    return cols, rows


def _grid_coords(cols, rows, pitch=PITCH):
    xs = [(i - (cols - 1) / 2.0) * pitch for i in range(cols)]
    ys = [(j - (rows - 1) / 2.0) * pitch for j in range(rows)]
    return xs, ys


def mount_hole_positions(width=PCB_X, height=PCB_Y, inset=MOUNT_INSET):
    hx, hy = width / 2.0 - inset, height / 2.0 - inset
    return [(-hx, hy), (hx, hy), (-hx, -hy), (hx, -hy)]


def make_pcb(width=PCB_X, height=PCB_Y, thickness=PCB_T, cols=None, rows=None, pitch=PITCH):
    cols, rows = _resolve_grid(width, height, thickness, cols, rows, pitch)
    with BuildSketch() as sk:
        Rectangle(width, height)
        with GridLocations(pitch, pitch, cols, rows):
            Circle(HOLE_D / 2.0, mode=Mode.SUBTRACT)
        with Locations(*mount_hole_positions(width, height)):
            Circle(MOUNT_HOLE_D / 2.0, mode=Mode.SUBTRACT)
    return extrude(sk.sketch, thickness)


def make_pads(width=PCB_X, height=PCB_Y, thickness=PCB_T, cols=None, rows=None, pitch=PITCH):
    """Double-sided HASL pads: grid rings and short-edge oval pads (corner holes unplated)."""
    cols, rows = _resolve_grid(width, height, thickness, cols, rows, pitch)
    xs, ys = _grid_coords(cols, rows, pitch)
    zs = (thickness, -PAD_T)
    landscape = width > height

    with BuildSketch() as r_sk:
        Circle(PAD_D / 2.0)
        Circle(HOLE_D / 2.0, mode=Mode.SUBTRACT)
    grid_ring = extrude(r_sk.sketch, PAD_T)

    # Oval pads sit along the short edges, perpendicular to the edge, skipping only the corner holes
    pad_rot = 0 if landscape else 90
    with BuildSketch() as e_sk:
        SlotOverall(EDGE_PAD_L, EDGE_PAD_W, rotation=pad_rot)
    edge_pad = extrude(e_sk.sketch, PAD_T)

    oval_positions = []
    if landscape:
        hy = height / 2.0 - MOUNT_INSET
        max_y = hy - MOUNT_HOLE_D / 2.0 - EDGE_PAD_W / 2.0 - 0.5
        ex = width / 2.0 - EDGE_PAD_INSET
        if (ex - EDGE_PAD_L / 2.0) > (xs[-1] + PAD_D / 2.0 + 0.4):
            for y in ys:
                if abs(y) <= max_y:
                    oval_positions.append((-ex, y))
                    oval_positions.append((ex, y))
    else:
        hx = width / 2.0 - MOUNT_INSET
        max_x = hx - MOUNT_HOLE_D / 2.0 - EDGE_PAD_W / 2.0 - 0.5
        ey = height / 2.0 - EDGE_PAD_INSET
        if (ey - EDGE_PAD_L / 2.0) > (ys[-1] + PAD_D / 2.0 + 0.4):
            for x in xs:
                if abs(x) <= max_x:
                    oval_positions.append((x, ey))
                    oval_positions.append((x, -ey))

    solids = []
    for z in zs:
        for x in xs:
            for y in ys:
                solids.append(Pos(x, y, z) * grid_ring)
        for ox, oy in oval_positions:
            solids.append(Pos(ox, oy, z) * edge_pad)
    return Compound(solids)


def make_silk(width=PCB_X, height=PCB_Y, thickness=PCB_T, cols=None, rows=None, pitch=PITCH):
    """Coordinate markings matching standard perfboard: A..N on oval side, 1..N & W*HMM on long sides."""
    cols, rows = _resolve_grid(width, height, thickness, cols, rows, pitch)
    xs, ys = _grid_coords(cols, rows, pitch)
    landscape = width > height
    t = 0.02
    z = thickness + 0.005
    items = []

    short_mm, long_mm = (height, width) if landscape else (width, height)
    size_txt = f"{short_mm:g}*{long_mm:g}MM"

    if landscape:
        # Top (+Y): size label; Bottom (-Y): numbers 1..cols; Left (-X): letters A..rows
        y_top = ys[-1] + 1.85
        if y_top < height / 2.0 - 0.4:
            items.append(Pos(0, y_top, z) * extrude(Text(size_txt, 1.5), t))

        y_bot = ys[0] - 1.85
        if y_bot > -height / 2.0 + 0.4:
            for idx, x in enumerate(xs, 1):
                items.append(Pos(x, y_bot, z) * Rot(0, 0, 90) * extrude(Text(str(idx), 1.0), t))

        x_left = xs[0] - 1.55
        if x_left > -width / 2.0 + EDGE_PAD_INSET + EDGE_PAD_L / 2.0 + 0.2:
            for idx, y in enumerate(ys):
                lbl = _row_label(idx)
                items.append(Pos(x_left, y, z) * Rot(0, 0, 90) * extrude(Text(lbl, 0.95 if len(lbl) == 1 else 0.7), t))
    else:
        # Left (-X): size label; Right (+X): numbers 1..rows; Bottom (-Y): letters A..cols
        x_left = xs[0] - 1.85
        if x_left > -width / 2.0 + 0.4 and height >= 25.0:
            items.append(Pos(x_left, 0, z) * Rot(0, 0, 90) * extrude(Text(size_txt, 1.5), t))

        x_right = xs[-1] + 1.85
        if x_right < width / 2.0 - 0.4:
            for idx, y in enumerate(reversed(ys), 1):
                items.append(Pos(x_right, y, z) * extrude(Text(str(idx), 1.0), t))

        y_bot = ys[0] - 1.55
        if y_bot > -height / 2.0 + EDGE_PAD_INSET + EDGE_PAD_L / 2.0 + 0.2:
            for idx, x in enumerate(xs):
                lbl = _row_label(idx)
                items.append(Pos(x, y_bot, z) * extrude(Text(lbl, 0.95 if len(lbl) == 1 else 0.7), t))

    return Compound(items)


def build(width=PCB_X, height=PCB_Y, thickness=PCB_T, cols=None, rows=None, pitch=PITCH):
    cols, rows = _resolve_grid(width, height, thickness, cols, rows, pitch)
    raw = {
        "pcb": make_pcb(width, height, thickness, cols, rows, pitch),
        "pads": make_pads(width, height, thickness, cols, rows, pitch),
        "silk": make_silk(width, height, thickness, cols, rows, pitch),
    }
    out = {}
    for k, shape in raw.items():
        c = Compound(shape.solids())
        c.label, c.material = k, MATERIALS[k]
        c.color = Color(COLORS[k])
        out[k] = c
    return out


def make_perfboard(width=PCB_X, height=PCB_Y, thickness=PCB_T, cols=None, rows=None, pitch=PITCH):
    """Build a double-sided perfboard as a labeled Compound with 'bottom' and 'top' joints."""
    parts = build(width, height, thickness, cols, rows, pitch)
    label = f"perfboard_{width / 10.0:g}x{height / 10.0:g}cm"
    board = Compound(children=list(parts.values()), label=label)
    RigidJoint("bottom", board, Location())
    RigidJoint("top", board, Location((0, 0, thickness)))
    return board


make_prototype_board = make_perfboard


def main():
    ap = argparse.ArgumentParser(description="Generate a parametric double-sided FR4 perfboard (2.54 mm pitch) STEP model.")
    ap.add_argument("-W", "--width", type=float, default=PCB_X, help="Board width in mm (default: 50.0 = 5 cm)")
    ap.add_argument("-H", "--height", type=float, default=PCB_Y, help="Board height in mm (default: 70.0 = 7 cm)")
    ap.add_argument("-o", "--output", default=None, help="Output .step file path or directory")
    args = ap.parse_args()

    board = make_perfboard(width=args.width, height=args.height)
    fname = f"{board.label}.step"

    if args.output is None:
        out_path = Path(__file__).resolve().parent / fname
    else:
        p = Path(args.output)
        out_path = p if p.suffix.lower() in {".step", ".stp"} else p / fname
    out_path.parent.mkdir(parents=True, exist_ok=True)

    export_step(board, str(out_path))
    cols, rows = _resolve_grid(args.width, args.height, PCB_T, None, None, PITCH)
    print(f"{board.label} ({cols}x{rows} holes) -> {out_path}")
    print(f"bbox {board.bounding_box().size}  mass {board.mass():.3f} g")


if __name__ == "__main__":
    main()
