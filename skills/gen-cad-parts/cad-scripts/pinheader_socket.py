"""Parametric straight through-hole pin header / socket generator (build123d).

Supports three standard 2.54 mm pitch variants:
  - "square_female" (default): standard 8.40 mm tall box female receptacle header
  - "round_female": low-profile 3.00 mm breakaway machined/tulip round-pin female socket
                    (overall 7.43 mm: 3.00 mm housing + 1.20 mm shoulder + 3.23 mm Ø0.50 tail)
  - "round_male":   breakaway machined/tulip round-pin male header
                    (overall 11.96 mm: 4.00 mm upper Ø0.60 pin w/ 0.90 mm Ø1.80 collar +
                     3.00 mm housing + 4.96 mm lower Ø0.50 mating pin w/ tapered collar)

Origin: centered in X and Y (pin row along Y).
  - square_female / round_female: Z = 0 at PCB seating plane, housing +Z, solder tails -Z.
  - round_male: Z = 0 at bottom of plastic housing, housing +Z (0..body_h),
                upper PCB pin +Z, lower mating pin -Z.

Usage:
    python pinheader_socket.py --pins 20
    python pinheader_socket.py --pins 7 --variant round_female
    python pinheader_socket.py --pins 7 --variant round_male
"""

import argparse
from pathlib import Path

from build123d import (
    Align,
    Axis,
    Box,
    BuildSketch,
    Circle,
    Color,
    Compound,
    Cone,
    Cylinder,
    Location,
    Locations,
    Mode,
    Polygon,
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
BODY_W = 2.40                          # X width for 1 row square_female at 2.54 mm pitch
BODY_H = 8.40                          # Z height above PCB for square_female
TAIL_L = 3.20                          # Z tail length below housing for square_female
PIN_W, PIN_T = 0.64, 0.40              # flat stamped tail cross-section
CAVITY_W = 0.95                        # square receptacle opening at top
CAVITY_DEPTH = 6.80

# Machined round-pin header defaults (from engineering drawings)
ROUND_BODY_W = 2.54                    # 2.54 mm wide V-notched breakaway segments
ROUND_BODY_H = 3.00                    # 3.00 mm insulator height
ROUND_NOTCH = 0.35                     # 45-deg breakaway corner chamfer per segment
ROUND_FEMALE_SHOULDER_H = 1.20         # exposed machined barrel below housing (Z=0..1.20)
ROUND_FEMALE_TAIL_L = 3.23             # Ø0.50 round solder tail (total = 3.00+1.20+3.23 = 7.43 mm)
ROUND_FEMALE_TAIL_D = 0.50
ROUND_FEMALE_BARREL_D = 1.74
ROUND_MALE_UPPER_L = 4.00              # total pin + collar above housing (+Z)
ROUND_MALE_COLLAR_H = 0.90             # Ø1.80 gold shoulder above housing
ROUND_MALE_COLLAR_D = 1.80
ROUND_MALE_UPPER_D = 0.60
ROUND_MALE_LOWER_L = 4.96              # total taper + Ø0.50 mating pin below housing (total 11.96 mm)
ROUND_MALE_LOWER_D = 0.50

VALID_VARIANTS = ("square_female", "round_female", "round_male")

COLORS = {
    "housing": "#1a1a1a",
    "pins": "#d4af37",
    "sleeves": "#d5dae0",
}

_GOLD = finishes.gold_plate()
_TIN = finishes.tin_plate()
MATERIALS = {
    "housing": plastics.nylon(color=COLORS["housing"]),
    "pins": metals.brass(finish=_GOLD),
    "sleeves": metals.brass(finish=_TIN),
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


def _make_round_housing(n_pins, rows, pitch, body_w, body_h, bore_d, z0=0.0):
    """Build breakaway V-notched octagonal plastic insulator strip for machined round headers."""
    coords = _pin_coords(n_pins, rows, pitch)
    cell_w = body_w / rows if rows > 1 else body_w
    hx = cell_w / 2.0
    hy = pitch / 2.0
    c = min(ROUND_NOTCH, hx * 0.35, hy * 0.35)
    oct_pts = [
        (-hx + c, -hy),
        (hx - c, -hy),
        (hx, -hy + c),
        (hx, hy - c),
        (hx - c, hy),
        (-hx + c, hy),
        (-hx, hy - c),
        (-hx, -hy + c),
    ]
    with BuildSketch() as sk:
        with Locations(coords):
            Polygon(*oct_pts, align=None)
        # Thin internal spine guarantees one single manifold solid across all segments
        if n_pins > 1:
            for r in range(rows):
                rx = (r - (rows - 1) / 2.0) * pitch
                with Locations([(rx, 0)]):
                    Rectangle(cell_w - 2.0 * c, (n_pins - 1) * pitch)
        if rows > 1:
            for i in range(n_pins):
                ry = (i - (n_pins - 1) / 2.0) * pitch
                with Locations([(0, ry)]):
                    Rectangle((rows - 1) * pitch, pitch - 2.0 * c)
        with Locations(coords):
            Circle(bore_d / 2.0, mode=Mode.SUBTRACT)

    return Pos(0, 0, z0) * extrude(sk.sketch, body_h)


def _make_round_female_parts(
    n_pins=N_PINS,
    rows=ROWS,
    pitch=PITCH,
    body_w=None,
    body_h=ROUND_BODY_H,
    shoulder_h=ROUND_FEMALE_SHOULDER_H,
    tail_l=ROUND_FEMALE_TAIL_L,
    tail_d=ROUND_FEMALE_TAIL_D,
    barrel_d=ROUND_FEMALE_BARREL_D,
):
    """Build machined round-pin female tulip socket (Z=0 at PCB seat, top at shoulder_h+body_h)."""
    if body_w is None:
        body_w = rows * ROUND_BODY_W
    coords = _pin_coords(n_pins, rows, pitch)
    housing = _make_round_housing(n_pins, rows, pitch, body_w, body_h, barrel_d + 0.04, z0=shoulder_h)

    # Single machined tin/silver outer barrel + tapered base + Ø0.50 round solder tail
    taper_h = min(0.35, shoulder_h * 0.35)
    tail_cyl = Pos(0, 0, -tail_l) * Cylinder(
        tail_d / 2.0, tail_l + 0.02, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    tail_cyl = chamfer(tail_cyl.edges().group_by(Axis.Z)[0], min(0.10, tail_d * 0.25))
    taper = Pos(0, 0, 0.0) * Cone(
        tail_d / 2.0, barrel_d / 2.0, taper_h, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    barrel = Pos(0, 0, taper_h) * Cylinder(
        barrel_d / 2.0, shoulder_h - taper_h + body_h + 0.03,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    )
    top_z = shoulder_h + body_h + 0.03
    # Internal bore & top countersunk tulip entry funnel
    inner_bore = Pos(0, 0, shoulder_h + 0.40) * Cylinder(
        0.48, body_h, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    funnel = Pos(0, 0, top_z - 0.55) * Cone(
        0.48, barrel_d / 2.0 - 0.14, 0.60, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    sleeve_one = (tail_cyl + taper + barrel) - inner_bore - funnel

    # Gold-plated internal tulip clip ring visible inside the countersunk funnel
    clip_outer = Pos(0, 0, shoulder_h + 0.65) * Cylinder(
        0.54, body_h - 0.90, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    clip_inner = Pos(0, 0, shoulder_h + 0.60) * Cylinder(
        0.31, body_h - 0.80, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    clip_one = clip_outer - clip_inner

    sleeves = Compound([Pos(x, y, 0) * sleeve_one for x, y in coords])
    clips = Compound([Pos(x, y, 0) * clip_one for x, y in coords])

    return {"housing": housing, "sleeves": sleeves, "pins": clips}


def _make_round_male_parts(
    n_pins=N_PINS,
    rows=ROWS,
    pitch=PITCH,
    body_w=None,
    body_h=ROUND_BODY_H,
    upper_l=ROUND_MALE_UPPER_L,
    collar_h=ROUND_MALE_COLLAR_H,
    collar_d=ROUND_MALE_COLLAR_D,
    upper_d=ROUND_MALE_UPPER_D,
    lower_l=ROUND_MALE_LOWER_L,
    lower_d=ROUND_MALE_LOWER_D,
):
    """Build machined round-pin male header (Z=0 at bottom of housing, upper +Z, mating pin -Z)."""
    if body_w is None:
        body_w = rows * ROUND_BODY_W
    coords = _pin_coords(n_pins, rows, pitch)
    housing = _make_round_housing(n_pins, rows, pitch, body_w, body_h, 1.56, z0=0.0)

    # Single turned gold-plated brass pin (exact dimensions from drawing: 11.96 mm overall)
    core = Pos(0, 0, 0.0) * Cylinder(0.76, body_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    # Upper Ø1.80 x 0.90 mm machined collar + Ø0.60 mm solder pin up to body_h + upper_l
    up_collar = Pos(0, 0, body_h) * Cylinder(
        collar_d / 2.0, collar_h, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    up_collar = chamfer(up_collar.edges().group_by(Axis.Z)[-1], 0.15)
    up_pin_h = upper_l - collar_h
    up_pin = Pos(0, 0, body_h + collar_h) * Cylinder(
        upper_d / 2.0, up_pin_h, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    up_pin = chamfer(up_pin.edges().group_by(Axis.Z)[-1], min(0.12, upper_d * 0.25))

    # Lower tapered collar (0.90 mm) + Ø0.50 mm mating pin down to -lower_l
    low_taper_h = min(0.90, lower_l * 0.35)
    low_taper = Pos(0, 0, -low_taper_h) * Cone(
        lower_d / 2.0, 0.78, low_taper_h, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    low_pin = Pos(0, 0, -lower_l) * Cylinder(
        lower_d / 2.0, lower_l - low_taper_h + 0.02, align=(Align.CENTER, Align.CENTER, Align.MIN)
    )
    low_pin = chamfer(low_pin.edges().group_by(Axis.Z)[0], min(0.10, lower_d * 0.25))

    pin_one = core + up_collar + up_pin + low_taper + low_pin
    pins = Compound([Pos(x, y, 0) * pin_one for x, y in coords])

    return {"housing": housing, "pins": pins}


def build(
    n_pins=N_PINS,
    rows=ROWS,
    pitch=PITCH,
    body_w=None,
    body_h=None,
    tail_l=None,
    pin_w=PIN_W,
    pin_t=PIN_T,
    cavity_w=CAVITY_W,
    cavity_depth=CAVITY_DEPTH,
    end_overhang=0.0,
    variant="square_female",
):
    if variant not in VALID_VARIANTS:
        raise ValueError(f"Unsupported variant {variant!r}; expected one of {VALID_VARIANTS}")

    if variant == "square_female":
        bh = BODY_H if body_h is None else body_h
        tl = TAIL_L if tail_l is None else tail_l
        raw = {
            "housing": make_housing(
                n_pins=n_pins,
                rows=rows,
                pitch=pitch,
                body_w=body_w,
                body_h=bh,
                cavity_w=cavity_w,
                cavity_depth=cavity_depth,
                end_overhang=end_overhang,
            ),
            "pins": make_pins(
                n_pins=n_pins,
                rows=rows,
                pitch=pitch,
                body_h=bh,
                tail_l=tl,
                pin_w=pin_w,
                pin_t=pin_t,
                cavity_depth=cavity_depth,
            ),
        }
    elif variant == "round_female":
        bh = ROUND_BODY_H if body_h is None else body_h
        tl = ROUND_FEMALE_TAIL_L if tail_l is None else tail_l
        raw = _make_round_female_parts(
            n_pins=n_pins,
            rows=rows,
            pitch=pitch,
            body_w=body_w,
            body_h=bh,
            tail_l=tl,
        )
    else:  # round_male
        bh = ROUND_BODY_H if body_h is None else body_h
        raw = _make_round_male_parts(
            n_pins=n_pins,
            rows=rows,
            pitch=pitch,
            body_w=body_w,
            body_h=bh,
        )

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
    body_h=None,
    tail_l=None,
    pin_w=PIN_W,
    pin_t=PIN_T,
    cavity_w=CAVITY_W,
    cavity_depth=CAVITY_DEPTH,
    end_overhang=0.0,
    variant="square_female",
):
    """Build a rows x n_pins straight pin header/socket with joints.

    Variants:
      - "square_female" (default): standard box female receptacle header
      - "round_female": breakaway machined/tulip round-pin female socket
      - "round_male": breakaway machined/tulip round-pin male pin header
    """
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
        variant=variant,
    )
    prefix = "pinheader_socket" if variant == "square_female" else f"pinheader_{variant}"
    sock = Compound(children=list(parts.values()), label=f"{prefix}_{rows}x{n_pins}")

    if variant == "square_female":
        bh = BODY_H if body_h is None else body_h
        RigidJoint("pcb_seat", sock, Location())
        RigidJoint("socket_top", sock, Location((0, 0, bh)))
    elif variant == "round_female":
        bh = ROUND_BODY_H if body_h is None else body_h
        RigidJoint("pcb_seat", sock, Location())
        RigidJoint("socket_top", sock, Location((0, 0, ROUND_FEMALE_SHOULDER_H + bh)))
    else:  # round_male
        bh = ROUND_BODY_H if body_h is None else body_h
        RigidJoint("housing_bottom", sock, Location())
        RigidJoint("housing_top", sock, Location((0, 0, bh)))
        RigidJoint("pcb_seat", sock, Location((0, 0, bh + ROUND_MALE_COLLAR_H)))
        RigidJoint("mate_seat", sock, Location((0, 0, -0.50)))
    return sock


def main():
    ap = argparse.ArgumentParser(description="Generate a straight pin header / socket STEP model.")
    ap.add_argument("-n", "--pins", type=int, default=N_PINS, help="Number of pins (default: 20)")
    ap.add_argument("--rows", type=int, default=ROWS, help="Number of rows (default: 1)")
    ap.add_argument(
        "--variant",
        choices=VALID_VARIANTS,
        default="square_female",
        help="Header style (default: square_female)",
    )
    ap.add_argument("-o", "--output", default=None, help="Output .step file path or directory")
    args = ap.parse_args()

    sock = make_pinheader_socket(n_pins=args.pins, rows=args.rows, variant=args.variant)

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
