"""Parametric electrical hookup wire generator (flexible silicone & rigid solid-core), build123d.

Generates standard AWG wires with accurate conductor & jacket diameters:
  - flexible: thicker silicone jacket, 7-strand tinned-copper stripped ends,
              smooth 3D Spline routing when waypoints are given
  - rigid:    thinner PVC jacket, solid-core chamfered stripped ends,
              multi-bend 90-degree (or arbitrary angle) tangent-arc routing
              for realistic perfboard / PCB prototyping

Includes `make_pcb_jumper(...)` for direct point-to-point perfboard wiring with
automatic 90-degree routing, vertical stripped legs through PCB holes, and
configurable routing height layers (`lift`) so wires can cross cleanly.

Usage:
    python wire.py --awg 22 --type flexible --color red --length 50
    python wire.py --awg 22 --type rigid --color green --points "0,0,0; 0,0,5; 15,0,5; 15,10,5; 15,10,0"
"""

import argparse
import math
from pathlib import Path

from build123d import (
    Align,
    Axis,
    Circle,
    Color,
    Compound,
    Cylinder,
    Line,
    Location,
    Plane,
    Pos,
    RigidJoint,
    Spline,
    ThreePointArc,
    Vector,
    Wire,
    chamfer,
    export_step,
    sweep,
)
from bd_materials import finishes, metals, plastics

# Standard AWG table: awg -> (conductor_d_mm, silicone_od_mm, rigid_pvc_od_mm)
AWG_TABLE = {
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

WIRE_COLORS = {
    "red":    "#d62828",
    "black":  "#1f2226",
    "yellow": "#e9c46a",
    "green":  "#2a9d4f",
    "blue":   "#2563eb",
    "white":  "#f1f5f9",
    "orange": "#f77f00",
    "brown":  "#7f4f24",
    "purple": "#7b2cbf",
    "gray":   "#7d8590",
}

_TINNED_COPPER_HEX = "#cfd4d9"
_BARE_COPPER_HEX = "#c87533"


def _resolve_color(color):
    key = color.strip().lower()
    if key in WIRE_COLORS:
        return WIRE_COLORS[key]
    if key.startswith("#") and len(key) in (4, 7):
        return key
    raise ValueError(f"Unknown color '{color}'. Use a hex code (#RRGGBB) or one of: {', '.join(WIRE_COLORS)}")


def _clean_points(points):
    """Convert to Vectors and drop consecutive duplicate or collinear intermediate points."""
    raw = [Vector(*p) for p in points]
    dedup = []
    for p in raw:
        if not dedup or (p - dedup[-1]).length > 1e-4:
            dedup.append(p)
    if len(dedup) <= 2:
        return dedup

    cleaned = [dedup[0]]
    for i in range(1, len(dedup) - 1):
        v1 = (dedup[i] - cleaned[-1]).normalized()
        v2 = (dedup[i + 1] - dedup[i]).normalized()
        if v1.dot(v2) < 0.9999:
            cleaned.append(dedup[i])
    cleaned.append(dedup[-1])
    return cleaned


def _expand_orthogonal(pts):
    """Expand any diagonal 3D jump into orthogonal 90-degree steps (X -> Y -> Z)."""
    out = [pts[0]]
    for nxt in pts[1:]:
        cur = out[-1]
        if abs(nxt.X - cur.X) > 1e-4 and (abs(nxt.Y - cur.Y) > 1e-4 or abs(nxt.Z - cur.Z) > 1e-4):
            cur = Vector(nxt.X, cur.Y, cur.Z)
            out.append(cur)
        if abs(nxt.Y - cur.Y) > 1e-4 and abs(nxt.Z - cur.Z) > 1e-4:
            cur = Vector(cur.X, nxt.Y, cur.Z)
            out.append(cur)
        out.append(nxt)
    return _clean_points(out)


def _make_rigid_wire_path(pts, outer_d, bend_radius):
    """Build a C1-continuous 3D path of straight segments joined by exact tangent arcs."""
    if len(pts) == 2:
        return Wire([Line(pts[0], pts[1])])

    r_target = bend_radius if bend_radius is not None else max(1.25 * outer_d, 1.5)
    edges = []
    seg_start = pts[0]

    for i in range(1, len(pts) - 1):
        p_prev, p_cur, p_next = pts[i - 1], pts[i], pts[i + 1]
        d_in = p_cur - p_prev
        d_out = p_next - p_cur
        len_in, len_out = d_in.length, d_out.length
        v_in, v_out = d_in.normalized(), d_out.normalized()

        cos_theta = max(-0.9999, min(0.9999, (-v_in).dot(v_out)))
        theta = math.acos(cos_theta)           # interior angle between segments (pi/2 for 90 deg)
        half = theta / 2.0

        t_needed = r_target / math.tan(half)
        in_frac = 0.85 if i == 1 else 0.45
        out_frac = 0.85 if i == len(pts) - 2 else 0.45
        t_max = min(len_in * in_frac, len_out * out_frac)
        t = min(t_needed, t_max)

        if t > 1e-3:
            a = p_cur - v_in * t
            b = p_cur + v_out * t
            bis = ((-v_in) + v_out).normalized()
            r_act = t * math.tan(half)
            if r_act <= outer_d / 2.0 + 0.02:
                raise ValueError(
                    f"Bend radius ({r_act:.3f} mm) <= wire radius ({outer_d / 2.0:.3f} mm) at corner {i}; "
                    "increase lift or bend_radius to prevent self-intersecting torus faces in STEP."
                )
            d_center = t / math.cos(half)
            mid = p_cur + bis * (d_center - r_act)

            if (a - seg_start).length > 1e-4:
                edges.append(Line(seg_start, a))
            edges.append(ThreePointArc(a, mid, b))
            seg_start = b
        else:
            if (p_cur - seg_start).length > 1e-4:
                edges.append(Line(seg_start, p_cur))
            seg_start = p_cur

    if (pts[-1] - seg_start).length > 1e-4:
        edges.append(Line(seg_start, pts[-1]))
    return Wire(edges)


def _make_path_wire(points, wire_type, outer_d, bend_radius, orthogonal=False, start_tangent=None, end_tangent=None):
    pts = _clean_points(points)
    if len(pts) < 2:
        raise ValueError("points must contain at least 2 distinct waypoints")
    if orthogonal:
        pts = _expand_orthogonal(pts)
    if len(pts) == 2:
        return Wire([Line(pts[0], pts[1])])
    if wire_type == "flexible":
        if start_tangent is not None or end_tangent is not None:
            t0 = Vector(*start_tangent).normalized() if start_tangent is not None else (pts[1] - pts[0]).normalized()
            t1 = Vector(*end_tangent).normalized() if end_tangent is not None else (pts[-1] - pts[-2]).normalized()
            return Wire([Spline(pts, tangents=(t0, t1), tangent_scalars=(1.0, 1.0))])
        return Wire([Spline(pts)])
    return _make_rigid_wire_path(pts, outer_d, bend_radius)


def _end_plane(path_wire, at_end):
    u = 1.0 if at_end else 0.0
    pos = path_wire.position_at(u)
    tan = path_wire.tangent_at(u).normalized()
    normal = tan if at_end else -tan
    return Plane(origin=pos, z_dir=normal)


def _make_stripped_tip(plane, conductor_d, strip_len, wire_type):
    if strip_len <= 1e-3:
        return []

    overlap = min(0.5, strip_len * 0.5)
    if wire_type == "flexible":
        # 7-strand tinned-copper bundle (1 center + 6 outer strands)
        strand_r = conductor_d / 6.0
        pitch_r = 2.0 * strand_r * 1.02
        offsets = [(0.0, 0.0)] + [
            (pitch_r * math.cos(i * math.pi / 3.0), pitch_r * math.sin(i * math.pi / 3.0))
            for i in range(6)
        ]
        solids = []
        for ox, oy in offsets:
            c = Cylinder(strand_r, strip_len + overlap, align=(Align.CENTER, Align.CENTER, Align.MIN))
            solids.append(Location(plane) * Pos(ox, oy, -overlap) * c)
        return solids

    # Rigid: single solid copper conductor with subtle tip chamfer
    rod = Cylinder(conductor_d / 2.0, strip_len + overlap, align=(Align.CENTER, Align.CENTER, Align.MIN))
    tip_ch = min(0.15 * conductor_d, strip_len * 0.2)
    if tip_ch > 1e-3:
        rod = chamfer(rod.edges().group_by(Axis.Z)[-1], tip_ch)
    return [Location(plane) * Pos(0, 0, -overlap) * rod]


def build(
    awg=22,
    wire_type="flexible",
    color="red",
    length=50.0,
    strip_start=5.0,
    strip_end=5.0,
    points=None,
    bend_radius=None,
    orthogonal=False,
    start_tangent=None,
    end_tangent=None,
):
    if awg not in AWG_TABLE:
        raise ValueError(f"Unsupported AWG {awg}. Supported: {sorted(AWG_TABLE)}")
    wire_type = wire_type.strip().lower()
    if wire_type not in {"flexible", "rigid"}:
        raise ValueError(f"wire_type must be 'flexible' or 'rigid' (got {wire_type!r})")
    if strip_start < 0 or strip_end < 0:
        raise ValueError("strip_start and strip_end must be >= 0")

    hex_color = _resolve_color(color)
    cond_d, sil_od, pvc_od = AWG_TABLE[awg]
    outer_d = sil_od if wire_type == "flexible" else pvc_od

    if points is None:
        if length <= 0:
            raise ValueError(f"length must be > 0 (got {length})")
        jacket_len = length - strip_start - strip_end
        if jacket_len <= 0:
            raise ValueError(f"length ({length}) must be greater than strip_start + strip_end ({strip_start + strip_end})")
        path_wire = Wire([Line((strip_start, 0, 0), (strip_start + jacket_len, 0, 0))])
    else:
        path_wire = _make_path_wire(
            points, wire_type, outer_d, bend_radius,
            orthogonal=orthogonal, start_tangent=start_tangent, end_tangent=end_tangent,
        )

    # Sweep circular jacket cleanly along path
    start_plane = Plane(origin=path_wire.position_at(0.0), z_dir=path_wire.tangent_at(0.0).normalized())
    jacket_profile = Location(start_plane) * Circle(outer_d / 2.0)
    jacket = sweep(jacket_profile, path=path_wire)

    jacket_mat = (
        plastics.custom_plastic("Silicone rubber", 1150, color=hex_color)
        if wire_type == "flexible"
        else plastics.custom_plastic("PVC", 1380, color=hex_color)
    )
    jacket_c = Compound(jacket.solids(), label="jacket", material=jacket_mat)
    jacket_c.color = Color(hex_color)

    out = {"jacket": jacket_c}

    cond_solids = []
    cond_solids.extend(_make_stripped_tip(_end_plane(path_wire, at_end=False), cond_d, strip_start, wire_type))
    cond_solids.extend(_make_stripped_tip(_end_plane(path_wire, at_end=True), cond_d, strip_end, wire_type))

    if cond_solids:
        cond_mat = metals.copper(finish=finishes.tin_plate()) if wire_type == "flexible" else metals.copper()
        cond_hex = _TINNED_COPPER_HEX if wire_type == "flexible" else _BARE_COPPER_HEX
        cond_c = Compound(cond_solids, label="conductor", material=cond_mat)
        cond_c.color = Color(cond_hex)
        out["conductor"] = cond_c

    return out, path_wire


def make_wire(
    awg=22,
    wire_type="flexible",
    color="red",
    length=50.0,
    strip_start=5.0,
    strip_end=5.0,
    points=None,
    bend_radius=None,
    orthogonal=False,
    start_tangent=None,
    end_tangent=None,
):
    """Build a parametric AWG wire (flexible silicone or rigid solid-core) with start/end joints."""
    parts, path_wire = build(
        awg=awg,
        wire_type=wire_type,
        color=color,
        length=length,
        strip_start=strip_start,
        strip_end=strip_end,
        points=points,
        bend_radius=bend_radius,
        orthogonal=orthogonal,
        start_tangent=start_tangent,
        end_tangent=end_tangent,
    )
    color_tag = color.strip().lower().lstrip("#")
    label = f"wire_awg{awg}_{wire_type}_{color_tag}"
    wire = Compound(children=list(parts.values()), label=label)

    p0 = path_wire.position_at(0.0) - path_wire.tangent_at(0.0).normalized() * strip_start
    p1 = path_wire.position_at(1.0) + path_wire.tangent_at(1.0).normalized() * strip_end
    RigidJoint("start", wire, Location(p0))
    RigidJoint("end", wire, Location(p1))
    return wire


def make_pcb_jumper(
    start,
    end,
    *,
    waypoints=None,
    lift=2.5,
    lead_depth=3.6,
    pcb_z=1.6,
    side="top",
    awg=22,
    color="red",
    bend_radius=None,
    jacket_clearance=0.4,
):
    """Build a rigid 90-degree multi-bend perfboard jumper wire between two PCB hole (x, y) coordinates.

    Args:
        start: (x, y) of start perfboard hole in mm.
        end: (x, y) of destination perfboard hole in mm.
        waypoints: Optional list of intermediate (x, y) bend corners on the routing plane.
            Any diagonal step is automatically expanded into clean 90-degree bends.
        lift: Distance of the horizontal wire run from `pcb_z` (mm, always positive). Use
            different `lift` values (e.g. 1.35, 2.45) so crossing wires clear each other.
        lead_depth: How far the bare stripped leads extend from `pcb_z` into/through the
            PCB holes (mm; default 3.6 = 1.6 mm PCB + 2.0 mm solder tail).
        pcb_z: Z coordinate of the perfboard surface the jumper sits on (1.6 for top, 0.0 for bottom).
        side: "top" (routes +Z above `pcb_z`, leads go -Z) or "bottom" (routes -Z below `pcb_z`, leads go +Z).
        awg: Wire gauge (default 22 AWG solid-core).
        color: Jacket color name or #RRGGBB.
        bend_radius: Optional override for 90-degree bend radius (mm).
        jacket_clearance: Gap from `pcb_z` where insulation stops so bare wire enters the hole.
    """
    if side not in ("top", "bottom"):
        raise ValueError(f"side must be 'top' or 'bottom', got {side!r}")
    if lift <= jacket_clearance + 0.5:
        raise ValueError(f"lift ({lift}) must be > jacket_clearance + 0.5 ({jacket_clearance + 0.5})")
    sign = 1.0 if side == "top" else -1.0
    sx, sy = start[0], start[1]
    ex, ey = end[0], end[1]
    z_jacket_end = pcb_z + sign * jacket_clearance
    z_run = pcb_z + sign * lift

    # Build 2D orthogonal route on the z_run plane
    xy_pts = [(sx, sy)]
    if waypoints:
        xy_pts.extend((p[0], p[1]) for p in waypoints)
    xy_pts.append((ex, ey))

    route_3d = [(sx, sy, z_jacket_end), (sx, sy, z_run)]
    for x, y in xy_pts[1:]:
        prev_x, prev_y, _ = route_3d[-1]
        if abs(x - prev_x) > 1e-4 and abs(y - prev_y) > 1e-4:
            route_3d.append((x, prev_y, z_run))
        route_3d.append((x, y, z_run))
    route_3d.append((ex, ey, z_jacket_end))

    strip_len = jacket_clearance + lead_depth
    return make_wire(
        awg=awg,
        wire_type="rigid",
        color=color,
        strip_start=strip_len,
        strip_end=strip_len,
        points=route_3d,
        bend_radius=bend_radius,
    )


def _parse_points(text):
    pts = []
    for chunk in text.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        vals = [float(v.strip()) for v in chunk.split(",")]
        if len(vals) != 3:
            raise argparse.ArgumentTypeError(f"Point '{chunk}' must have 3 values: x,y,z")
        pts.append(tuple(vals))
    if len(pts) < 2:
        raise argparse.ArgumentTypeError("--points needs at least 2 waypoints separated by ';'")
    return pts


def main():
    ap = argparse.ArgumentParser(description="Generate a parametric AWG hookup wire (flexible silicone or rigid) STEP model.")
    ap.add_argument("--awg", type=int, default=22, choices=sorted(AWG_TABLE), help="Wire gauge (default: 22)")
    ap.add_argument("--type", dest="wire_type", default="flexible", choices=["flexible", "rigid"], help="Wire type (default: flexible)")
    ap.add_argument("--color", default="red", help=f"Jacket color name or #RRGGBB (default: red; {', '.join(WIRE_COLORS)})")
    ap.add_argument("-l", "--length", type=float, default=50.0, help="Total straight wire length in mm (default: 50.0)")
    ap.add_argument("--strip", type=float, default=5.0, help="Stripped conductor length at each end in mm (default: 5.0)")
    ap.add_argument("--points", type=_parse_points, default=None, help='3D waypoints "x,y,z; x,y,z; ..." (overrides --length)')
    ap.add_argument("--orthogonal", action="store_true", help="Expand diagonal waypoints into 90-degree orthogonal steps")
    ap.add_argument("-o", "--output", default=None, help="Output .step file path or directory")
    args = ap.parse_args()

    wire = make_wire(
        awg=args.awg,
        wire_type=args.wire_type,
        color=args.color,
        length=args.length,
        strip_start=args.strip,
        strip_end=args.strip,
        points=args.points,
        orthogonal=args.orthogonal,
    )
    suffix = "routed" if args.points else f"{args.length:g}mm"
    fname = f"{wire.label}_{suffix}.step"

    if args.output is None:
        out_path = Path(__file__).resolve().parent / fname
    else:
        p = Path(args.output)
        out_path = p if p.suffix.lower() in {".step", ".stp"} else p / fname
    out_path.parent.mkdir(parents=True, exist_ok=True)

    export_step(wire, str(out_path))
    cond_d, sil_od, pvc_od = AWG_TABLE[args.awg]
    od = sil_od if args.wire_type == "flexible" else pvc_od
    print(f"{wire.label} (OD={od} mm, cond={cond_d} mm) -> {out_path}")
    print(f"bbox {wire.bounding_box().size}  mass {wire.mass():.3f} g")


if __name__ == "__main__":
    main()
