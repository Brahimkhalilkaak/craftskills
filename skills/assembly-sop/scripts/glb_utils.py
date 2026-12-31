"""Reusable build123d -> GLB export helpers for the assembly-sop Three.js StepPlayer."""

from __future__ import annotations

import json
import struct
from pathlib import Path

from build123d import Shape, Unit, export_gltf


def strip_embedded_textures(glb_path: Path) -> int:
    """Strip redundant multi-MB bd_materials PNG maps from a GLB while preserving all PBR factors."""
    raw = glb_path.read_bytes()
    magic, version, _total_len = struct.unpack("<III", raw[:12])
    assert magic == 0x46546C67 and version == 2, f"Invalid GLB header in {glb_path}"
    jlen, jtype = struct.unpack("<II", raw[12:20])
    assert jtype == 0x4E4F534A
    gltf = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    if not gltf.get("images"):
        return len(raw)

    bin_hdr_off = 20 + jlen
    blen, btype = struct.unpack("<II", raw[bin_hdr_off : bin_hdr_off + 8])
    assert btype == 0x004E4942
    bin_data = raw[bin_hdr_off + 8 : bin_hdr_off + 8 + blen]

    drop_bvs = {img["bufferView"] for img in gltf.get("images", []) if "bufferView" in img}
    gltf.pop("images", None)
    gltf.pop("textures", None)
    gltf.pop("samplers", None)

    for mat in gltf.get("materials", []):
        pbr = mat.get("pbrMetallicRoughness", {})
        if "metallicRoughnessTexture" in pbr:
            pbr.pop("metallicRoughnessTexture", None)
            pbr["roughnessFactor"] = max(pbr.get("roughnessFactor", 0.35), 0.35)
        pbr.pop("baseColorTexture", None)
        mat.pop("normalTexture", None)
        mat.pop("occlusionTexture", None)
        mat.pop("emissiveTexture", None)

    old_bvs = gltf.get("bufferViews", [])
    new_bvs = []
    bv_remap: dict[int, int] = {}
    new_bin = bytearray()
    for idx, bv in enumerate(old_bvs):
        if idx in drop_bvs:
            continue
        off = bv.get("byteOffset", 0)
        length = bv["byteLength"]
        while len(new_bin) % 4 != 0:
            new_bin.append(0)
        new_bv = dict(bv)
        new_bv["byteOffset"] = len(new_bin)
        new_bin.extend(bin_data[off : off + length])
        bv_remap[idx] = len(new_bvs)
        new_bvs.append(new_bv)

    while len(new_bin) % 4 != 0:
        new_bin.append(0)

    gltf["bufferViews"] = new_bvs
    gltf["buffers"] = [{"byteLength": len(new_bin)}]
    for acc in gltf.get("accessors", []):
        if "bufferView" in acc:
            acc["bufferView"] = bv_remap[acc["bufferView"]]
        if "sparse" in acc:
            sp = acc["sparse"]
            if "indices" in sp and "bufferView" in sp["indices"]:
                sp["indices"]["bufferView"] = bv_remap[sp["indices"]["bufferView"]]
            if "values" in sp and "bufferView" in sp["values"]:
                sp["values"]["bufferView"] = bv_remap[sp["values"]["bufferView"]]

    jbytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jbytes) % 4 != 0:
        jbytes += b" "

    out_len = 12 + 8 + len(jbytes) + 8 + len(new_bin)
    out = bytearray()
    out.extend(struct.pack("<III", 0x46546C67, 2, out_len))
    out.extend(struct.pack("<II", len(jbytes), 0x4E4F534A))
    out.extend(jbytes)
    out.extend(struct.pack("<II", len(new_bin), 0x004E4942))
    out.extend(new_bin)
    glb_path.write_bytes(out)
    return len(out)


def export_stage_glb(
    shape: Shape,
    out_path: Path,
    *,
    linear_deflection: float = 0.06,
    angular_deflection: float = 0.35,
    strip_textures: bool = True,
) -> tuple[int, list[float]]:
    """Export a build123d Shape to compact binary GLB and return (size_bytes, center_three_mm)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_gltf(
        shape,
        str(out_path),
        unit=Unit.MM,
        binary=True,
        linear_deflection=linear_deflection,
        angular_deflection=angular_deflection,
    )
    size_bytes = strip_embedded_textures(out_path) if strip_textures else out_path.stat().st_size
    bb = shape.bounding_box()
    # CAD (X, Y, Z) -> Three.js (X, Z, -Y)
    center_three = [
        round((bb.min.X + bb.max.X) / 2.0, 2),
        round((bb.min.Z + bb.max.Z) / 2.0, 2),
        round(-(bb.min.Y + bb.max.Y) / 2.0, 2),
    ]
    return size_bytes, center_three
