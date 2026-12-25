"""Parametric straight through-hole female pin header socket (build123d).

Default dimensions match a 1x20, 2.54 mm pitch female header for Raspberry Pi Pico:
pitch 2.54 mm, housing width 2.40 mm, housing height 8.40 mm, solder tails 3.20 mm.

Origin: centered in X and Y (pin row along Y),
Z = 0 at the bottom of the plastic housing (seats directly on the PCB top face),
housing extends to +Z (body_h), solder tails extend to -Z (-tail_l).
Joints: "pcb_seat" at Z = 0, "socket_top" at Z = body_h.

Usage:
    python pinheader_socket.py --pins 20
    python pinheader_socket.py --pins 8 --output ./exports/header_1x8.step
"""

import argparse
from pathlib import Path

from build123d import (
    Align,
    Axis,
    Box,
    BuildSketch,
    Color,
    Compound,
    Location,
    Locations,
    Mode,
    Pos,
    Rectangle,
    RigidJoint,
    chamfer,
    export_step,
    extrude,
)
from bd_materials import finishes, metals, plastics

# ---------------- default dimensions (mm) ----------------
N_PINS = 20
ROWS = 1
PITCH = 2.54
BODY_W = 2.40                          # X width for 1 row at 2.54 mm pitch
BODY_H = 8.40                          # Z height above PCB
TAIL_L = 3.20                          # Z tail length below housing
PIN_W, PIN_T = 0.64, 0.40              # flat stamped tail cross-section
CAVITY_W = 0.95                        # square receptacle opening at top
CAVITY_DEPTH = 6.80

COLORS = {
    "housing": "#1a1a1a",
    "pins": "#d4af37",
}

_GOLD = finishes.gold_plate()
MATERIALS = {
    "housing": plastics.nylon(color=COLORS["housing"]),
    "pins": metals.brass(finish=_GOLD),
}
MATERIAL = MATERIALS["housing"]


def _resolve_and_validate(
    n_pins,
    rows,
    pitch,
    body_w,
    body_h,
    tail_l,
    pin_w,
    pin_t,
    cavity_w,
    cavity_depth,
    end_overhang,
):
    if not isinstance(n_pins, int) or n_pins < 1:
        raise ValueError(f"n_pins must be an integer >= 1 (got {n_pins!r})")
    if not isinstance(rows, int) or rows < 1:
        raise ValueError(f"rows must be an integer >= 1 (got {rows!r})")
    if pitch <= 0 or body_h <= 0 or tail_l <= 0 or pin_w <= 0 or pin_t <= 0 or cavity_w <= 0 or cavity_depth <= 0:
        raise ValueError("All geometric dimensions must be > 0")
    if end_overhang < 0:
        raise ValueError("end_overhang must be >= 0")

    if body_w is None:
        body_w = rows * pitch - (PITCH - BODY_W)

    floor_t = body_h - cavity_depth
    if floor_t < 0.3:
        raise ValueError(f"body_h - cavity_depth must be >= 0.3 mm (got {floor_t:.3f} mm)")

    if pitch - cavity_w < 0.15:
        raise ValueError(f"cavity_w ({cavity_w}) is too large for pitch ({pitch}); need >= 0.15 mm wall")

    min_body_w = (rows - 1) * pitch + cavity_w + 0.3
    if body_w < min_body_w:
        raise ValueError(f"body_w ({body_w:.3f}) is too narrow for {rows} row(s); minimum is {min_body_w:.3f} mm")

    return body_w, floor_t


def _pin_coords(n_pins, rows, pitch):
    xs = [(r - (rows - 1) / 2) * pitch for r in range(rows)]
    ys = [(i - (n_pins - 1) / 2) * pitch for i in range(n_pins)]
    return [(x, y) for x in xs for y in ys]


def make_housing(
    n_pins=N_PINS,
    rows=ROWS,
    pitch=PITCH,
    body_w=None,
    body_h=BODY_H,
    cavity_w=CAVITY_W,
    cavity_depth=CAVITY_DEPTH,
    end_overhang=0.0,
):
    body_w, floor_t = _resolve_and_validate(
        n_pins, rows, pitch, body_w, body_h, TAIL_L, PIN_W, PIN_T, cavity_w, cavity_depth, end_overhang
    )
    body_l = n_pins * pitch + 2.0 * end_overhang
    coords = _pin_coords(n_pins, rows, pitch)

    with BuildSketch() as sk:
        Rectangle(body_w, body_l)
        with Locations(coords):
            Rectangle(cavity_w, cavity_w, mode=Mode.SUBTRACT)

    upper = Pos(0, 0, floor_t) * extrude(sk.sketch, cavity_depth)
    lower = Box(body_w, body_l, floor_t, align=(Align.CENTER, Align.CENTER, Align.MIN))
    body = lower + upper

    # Safe top outer rim chamfer scaled to available wall thickness
    wall_x = (body_w - (rows - 1) * pitch - cavity_w) / 2.0
    wall_y = (pitch - cavity_w) / 2.0 + end_overhang
    top_chamfer = min(0.15, wall_x * 0.4, wall_y * 0.4, cavity_depth * 0.4)
    if top_chamfer > 1e-3:
        top_edges = body.edges().group_by(Axis.Z)[-1]
        outer_top = [
            e for e in top_edges
            if abs(e.bounding_box().center().X) >= body_w / 2.0 - 1e-3
            or abs(e.bounding_box().center().Y) >= body_l / 2.0 - 1e-3
        ]
        if outer_top:
            body = chamfer(outer_top, top_chamfer)
    return body


def make_pins(
    n_pins=N_PINS,
    rows=ROWS,
    pitch=PITCH,
    body_h=BODY_H,
    tail_l=TAIL_L,
    pin_w=PIN_W,
    pin_t=PIN_T,
    cavity_depth=CAVITY_DEPTH,
):
    if not isinstance(n_pins, int) or n_pins < 1:
        raise ValueError(f"n_pins must be an integer >= 1 (got {n_pins!r})")
    if not isinstance(rows, int) or rows < 1:
        raise ValueError(f"rows must be an integer >= 1 (got {rows!r})")
    if pitch <= 0 or body_h <= 0 or tail_l <= 0 or pin_w <= 0 or pin_t <= 0 or cavity_depth <= 0:
        raise ValueError("All geometric dimensions must be > 0")
    floor_t = body_h - cavity_depth
    if floor_t < 0.3:
        raise ValueError(f"body_h - cavity_depth must be >= 0.3 mm (got {floor_t:.3f} mm)")

    coords = _pin_coords(n_pins, rows, pitch)

    # Downward solder tail + internal stem anchored inside the housing floor
    stem_h = min(1.2, floor_t * 0.8)
    tail = Pos(0, 0, -tail_l) * Box(pin_t, pin_w, tail_l + stem_h, align=(Align.CENTER, Align.CENTER, Align.MIN))

    tip_chamfer = min(0.12, min(pin_t, pin_w) * 0.35, tail_l * 0.25)
    if tip_chamfer > 1e-3:
        tail = chamfer(tail.edges().group_by(Axis.Z)[0], tip_chamfer)

    return Compound([Pos(x, y, 0) * tail for x, y in coords])


def build(
    n_pins=N_PINS,
    rows=ROWS,
    pitch=PITCH,
    body_w=None,
    body_h=BODY_H,
    tail_l=TAIL_L,
    pin_w=PIN_W,
    pin_t=PIN_T,
    cavity_w=CAVITY_W,
    cavity_depth=CAVITY_DEPTH,
    end_overhang=0.0,
):
    raw = {
        "housing": make_housing(
            n_pins=n_pins,
            rows=rows,
            pitch=pitch,
            body_w=body_w,
            body_h=body_h,
            cavity_w=cavity_w,
            cavity_depth=cavity_depth,
            end_overhang=end_overhang,
        ),
        "pins": make_pins(
            n_pins=n_pins,
            rows=rows,
            pitch=pitch,
            body_h=body_h,
            tail_l=tail_l,
            pin_w=pin_w,
            pin_t=pin_t,
            cavity_depth=cavity_depth,
        ),
    }
    out = {}
    for k, shape in raw.items():
        c = Compound(shape.solids())
        c.label, c.material = k, MATERIALS[k]
        c.color = Color(COLORS[k])
        out[k] = c
    return out


def make_pinheader_socket(
    n_pins=N_PINS,
    rows=ROWS,
    pitch=PITCH,
    body_w=None,
    body_h=BODY_H,
    tail_l=TAIL_L,
    pin_w=PIN_W,
    pin_t=PIN_T,
    cavity_w=CAVITY_W,
    cavity_depth=CAVITY_DEPTH,
    end_overhang=0.0,
):
    """Build a rows x n_pins straight female pin header socket with joints."""
    parts = build(
        n_pins=n_pins,
        rows=rows,
        pitch=pitch,
        body_w=body_w,
        body_h=body_h,
        tail_l=tail_l,
        pin_w=pin_w,
        pin_t=pin_t,
        cavity_w=cavity_w,
        cavity_depth=cavity_depth,
        end_overhang=end_overhang,
    )
    sock = Compound(children=list(parts.values()), label=f"pinheader_socket_{rows}x{n_pins}")
    RigidJoint("pcb_seat", sock, Location())
    RigidJoint("socket_top", sock, Location((0, 0, body_h)))
    return sock


def main():
    ap = argparse.ArgumentParser(description="Generate a straight female pin header socket STEP model.")
    ap.add_argument("-n", "--pins", type=int, default=N_PINS, help="Number of pins (default: 20)")
    ap.add_argument("-o", "--output", default=None, help="Output .step file path or directory")
    args = ap.parse_args()

    sock = make_pinheader_socket(n_pins=args.pins)

    if args.output is None:
        out_path = Path(__file__).resolve().parent / f"{sock.label}.step"
    else:
        p = Path(args.output)
        out_path = p if p.suffix.lower() in {".step", ".stp"} else p / f"{sock.label}.step"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    export_step(sock, str(out_path))
    bb = sock.bounding_box()
    print(f"{sock.label} -> {out_path}")
    print("bbox", bb.size, "min", bb.min, "max", bb.max)


if __name__ == "__main__":
    main()
