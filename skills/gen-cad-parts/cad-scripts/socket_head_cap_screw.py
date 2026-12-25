"""Parametric metric socket head cap screw (ISO 4762 / DIN 912), build123d.

Origin: under-head bearing face center. Head toward +Z, shank toward -Z.
Joint "seat" at the origin; its +Z points out of the head (shank goes -Z).
Threads: true ISO 68-1 60-degree right-hand metric helical thread.

Usage:
    python socket_head_cap_screw.py --size M3 --length 8
    python socket_head_cap_screw.py --size M5 --length 16 --output ./exports/m5x16.step
"""

import argparse
import math
from pathlib import Path

from build123d import (
    Align,
    Axis,
    Cylinder,
    Face,
    Helix,
    Location,
    Pos,
    RegularPolygon,
    RigidJoint,
    Vector,
    Wire,
    chamfer,
    export_step,
    extrude,
    fillet,
    sweep,
)
from bd_materials import metals

MATERIAL = metals.stainless()   # A2 stainless steel, metallic silver finish

# ISO 4762 / DIN 912 nominal dimensions (mm): (d, head_d, head_h, socket_af, socket_depth, pitch)
ISO_4762 = {
    "M2":   (2.0,  3.8,  2.0,  1.5, 1.0, 0.40),
    "M2.5": (2.5,  4.5,  2.5,  2.0, 1.1, 0.45),
    "M3":   (3.0,  5.5,  3.0,  2.5, 1.3, 0.50),
    "M4":   (4.0,  7.0,  4.0,  3.0, 2.0, 0.70),
    "M5":   (5.0,  8.5,  5.0,  4.0, 2.5, 0.80),
    "M6":   (6.0, 10.0,  6.0,  5.0, 3.0, 1.00),
    "M8":   (8.0, 13.0,  8.0,  6.0, 4.0, 1.25),
    "M10":  (10.0, 16.0, 10.0, 8.0, 5.0, 1.50),
    "M12":  (12.0, 18.0, 12.0, 10.0, 6.0, 1.75),
}

# Default M3 constants (kept for backwards compatibility)
D, HEAD_D, HEAD_H, SOCKET_AF, SOCKET_DEPTH, PITCH = ISO_4762["M3"]


def _resolve_dims(length, size, d, head_d, head_h, socket_af, socket_depth, pitch):
    if length <= 0:
        raise ValueError(f"length must be > 0 (got {length})")

    if size is not None:
        key = size.strip().upper()
        if key not in ISO_4762:
            raise ValueError(f"Unknown metric size '{size}'. Choose from: {', '.join(ISO_4762)}")
        base = ISO_4762[key]
    elif d is not None:
        if d <= 0:
            raise ValueError(f"d must be > 0 (got {d})")
        match = next((vals for vals in ISO_4762.values() if math.isclose(vals[0], d, rel_tol=1e-6)), None)
        base = match if match is not None else (d, 1.8 * d, d, 0.8 * d, 0.45 * d, 0.16 * d)
    else:
        base = ISO_4762["M3"]

    d = base[0] if d is None else d
    head_d = base[1] if head_d is None else head_d
    head_h = base[2] if head_h is None else head_h
    socket_af = base[3] if socket_af is None else socket_af
    socket_depth = base[4] if socket_depth is None else socket_depth
    pitch = base[5] if pitch is None else pitch

    if d <= 0 or head_d <= 0 or head_h <= 0 or socket_af <= 0 or socket_depth <= 0 or pitch <= 0:
        raise ValueError("All geometric dimensions must be > 0")
    if head_d <= d:
        raise ValueError(f"head_d ({head_d}) must be greater than shank diameter d ({d})")
    if socket_depth >= head_h * 0.9:
        raise ValueError(f"socket_depth ({socket_depth}) must be < 90% of head_h ({head_h})")
    hex_od = 2.0 * socket_af / math.sqrt(3.0)
    if hex_od >= head_d - 0.15:
        raise ValueError(f"socket_af ({socket_af}) is too large for head_d ({head_d})")

    return d, head_d, head_h, socket_af, socket_depth, pitch


def _iso_thread_length(d, length, pitch):
    """ISO 4762 nominal threaded length b (fully threaded for short screws)."""
    if length <= 125.0:
        b = 2.0 * d + 12.0
    elif length <= 200.0:
        b = 2.0 * d + 18.0
    else:
        b = 2.0 * d + 25.0
    # Leave ~1.5*pitch runout under the head on fully-threaded screws
    max_threaded = max(0.0, length - 1.5 * pitch)
    return min(b, max_threaded)


def _make_threaded_shank(d, length, pitch, head_overlap):
    """Build shank with true ISO 68-1 60-degree right-hand external metric thread."""
    r_maj = d / 2.0
    h_tri = (math.sqrt(3.0) / 2.0) * pitch
    h_thread = (17.0 / 24.0) * h_tri           # ISO 68-1 external thread depth (0.61343 * P)
    r_min = r_maj - h_thread

    tip_chamfer = min(h_thread, length * 0.25)
    thread_len = _iso_thread_length(d, length, pitch)
    if thread_len < pitch or r_min <= 0.2:
        shank = Pos(0, 0, head_overlap) * Cylinder(
            r_maj, length + head_overlap, align=(Align.CENTER, Align.CENTER, Align.MAX)
        )
        return chamfer(shank.edges().group_by(Axis.Z)[0], tip_chamfer) if tip_chamfer > 1e-3 else shank

    unthreaded_len = length - thread_len

    # ISO 68-1 trapezoidal ridge profile (60-degree flank, P/8 crest flat, right-hand helix)
    z0 = -length - 0.73 * pitch
    helix_h = thread_len + 1.46 * pitch
    helix = Helix(
        pitch=pitch,
        height=helix_h,
        radius=r_min,
        center=(0, 0, z0),
        direction=(0, 0, 1),
        lefthand=False,                        # ISO right-hand thread
    )

    r_in = max(r_min - 0.08 * pitch, 0.1)      # radial overlap into core for clean union
    w_crest = pitch / 16.0                     # half-width at major diameter (P/8 total)
    w_in = w_crest + (r_maj - r_in) / math.sqrt(3.0)  # exact 60-degree flank angle

    profile = Face(
        Wire.make_polygon(
            [
                Vector(r_in, 0, z0 - w_in),
                Vector(r_maj, 0, z0 - w_crest),
                Vector(r_maj, 0, z0 + w_crest),
                Vector(r_in, 0, z0 + w_in),
            ],
            close=True,
        )
    )
    ridge = sweep(profile, path=helix, is_frenet=True)

    # Trim ONLY the helical ridge to [-length, -unthreaded_len] with 45-degree tip chamfer
    pad = 0.2 * pitch
    env = Pos(0, 0, -unthreaded_len) * Cylinder(
        r_maj + pad, thread_len, align=(Align.CENTER, Align.CENTER, Align.MAX)
    )
    if tip_chamfer > 1e-3:
        env = chamfer(env.edges().group_by(Axis.Z)[0], tip_chamfer + pad)
    ridge = ridge & env

    # Core + unthreaded neck have staggered Z tops so no two solids share a coplanar cap
    core = Pos(0, 0, head_overlap) * Cylinder(
        r_min, length + head_overlap, align=(Align.CENTER, Align.CENTER, Align.MAX)
    )
    shank = core + ridge
    if unthreaded_len > 1e-3:
        neck = Pos(0, 0, head_overlap * 0.5) * Cylinder(
            r_maj, unthreaded_len + head_overlap * 0.5, align=(Align.CENTER, Align.CENTER, Align.MAX)
        )
        shank = shank + neck
    return shank


def make_socket_head_cap_screw(
    length=8.0,
    d=None,
    *,
    size=None,
    head_d=None,
    head_h=None,
    socket_af=None,
    socket_depth=None,
    pitch=None,
):
    """Build an ISO 4762 / DIN 912 socket head cap screw with ISO 68-1 right-hand thread."""
    d, head_d, head_h, socket_af, socket_depth, pitch = _resolve_dims(
        length, size, d, head_d, head_h, socket_af, socket_depth, pitch
    )

    head = Cylinder(head_d / 2.0, head_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    hex_od = 2.0 * socket_af / math.sqrt(3.0)
    head_fillet = min(0.1 * d, (head_d - hex_od) * 0.25, head_h * 0.2)
    if head_fillet > 1e-3:
        head = fillet(head.edges().group_by(Axis.Z)[-1], head_fillet)

    hex_socket = Pos(0, 0, head_h - socket_depth) * extrude(
        RegularPolygon(socket_af / 2.0, 6, major_radius=False), socket_depth
    )
    head -= hex_socket

    head_overlap = min(0.2 * pitch, (head_h - socket_depth) * 0.4)
    shank = _make_threaded_shank(d, length, pitch, head_overlap)

    screw = head + shank
    screw.label = f"M{d:g}x{length:g}"
    screw.material = MATERIAL
    RigidJoint("seat", screw, Location())
    return screw


make_screw = make_socket_head_cap_screw


def main():
    ap = argparse.ArgumentParser(description="Generate a metric socket head cap screw (ISO 4762 / DIN 912) STEP model.")
    ap.add_argument("-s", "--size", default="M3", help=f"Metric size (default: M3; {', '.join(ISO_4762)})")
    ap.add_argument("-l", "--length", type=float, default=8.0, help="Shank length in mm (default: 8.0)")
    ap.add_argument("-o", "--output", default=None, help="Output .step file path or directory")
    args = ap.parse_args()

    screw = make_socket_head_cap_screw(length=args.length, size=args.size)
    fname = f"socket_head_cap_screw_{screw.label.lower()}.step"

    if args.output is None:
        out_path = Path(__file__).resolve().parent / fname
    else:
        p = Path(args.output)
        out_path = p if p.suffix.lower() in {".step", ".stp"} else p / fname
    out_path.parent.mkdir(parents=True, exist_ok=True)

    export_step(screw, str(out_path))
    print(f"{screw.label} -> {out_path}")
    print(f"bbox {screw.bounding_box().size}  volume {screw.volume:.1f} mm^3")


if __name__ == "__main__":
    main()
