---
name: route-proto-pcb
description: Rules for routing clean, physically accurate, CAD-safe point-to-point wires on a perfboard/protoboard prototype.
---

# Routing Rules
- Match the KiCad netlist 1:1 and name every 3D wire solid with its exact electronic signal/pin name (`3.3V`, `GND`, `SCL`, `SDA`, `BTN_1`, `BAT+`, etc.).
- Anchor every wire into its own dedicated plated perfboard hole adjacent to the target header/socket pin—never share a hole between two leads or leave ends floating—with the stripped core extending through the PCB and linked to the component pin by an underside solder bridge.
- Route on-board connections using rigid jumpers (`make_pcb_jumper`) lying flat along the 2.54 mm grid in clean 90° Manhattan paths around components, separating crossings onto distinct lift layers rather than cutting diagonally or colliding.
- Never trap rigid jumpers beneath soldered modules; use the bottom side of double-sided perfboards (`side="bottom"`, `pcb_z=0.0`) with flush-cut pin tails (`~0.65 mm`) so every wire and solder joint remains visible and easy to desolder.
- Route off-board harnesses using flexible wires (`wire_type="flexible"`) with `start_tangent` and `end_tangent` clamped strictly perpendicular to each PCB pad face, using minimal smooth waypoints (no redundant collinear helper points near endpoints) so insulation seats flush with zero tilt or spline oscillation.
- Never clip wires through component bodies, pin header walls, or module housings—route around board edges or through open inter-header tunnels (e.g., beneath a module's open end between its pin rows), and model mating connector plugs separately so off-board leads plug directly into their headers.
- Keep every bend radius strictly greater than the wire outer radius (`bend_r > outer_d / 2`, e.g. 28 AWG with `lift >= 1.35 mm` / `2.45 mm` for rigid jumpers, and `tangent_scalars=(1.0, 1.0)` for flexible splines) so STEP viewers like SolidCraft never cull self-intersecting faces.
- Verify every assembly before finishing: confirm zero wire-to-wire and wire-to-component collisions (prefer `distance_to` on clamped B-spline wires to avoid slow OCCT booleans), `abs(vol / lateral_area - outer_r / 2) < 0.005` on every flexible wire, STEP round-trip `is_valid` on all solids, and visual inspection of top, isometric, pad-entry close-up, and underside solder-bridge renders.
