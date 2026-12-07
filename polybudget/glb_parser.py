"""Safe pure-Python binary GLB 2.0 and local-contained glTF 2.0 parser."""

from __future__ import annotations

import base64
from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path
import re
import struct
from typing import Any
from urllib.parse import unquote

from .errors import (
    InputError,
    bounded_read_bytes,
    is_reparse_or_symlink,
    parse_strict_json,
    sha256_bytes,
)
from .texture_probe import MIB, TextureInfo, probe_texture_bytes


GLB_MAGIC = b"glTF"
GLB_VERSION = 2
CHUNK_JSON = b"JSON"
CHUNK_BIN = b"BIN\x00"

MAX_GLB_BYTES = 256 * 1024 * 1024
MAX_GLTF_JSON_BYTES = 32 * 1024 * 1024
MAX_EXTERNAL_BIN_BYTES = 256 * 1024 * 1024
MAX_IMAGE_BYTES = 64 * 1024 * 1024

_COMPONENT_SIZES = {
    5120: 1,  # BYTE
    5121: 1,  # UNSIGNED_BYTE
    5122: 2,  # SHORT
    5123: 2,  # UNSIGNED_SHORT
    5125: 4,  # UNSIGNED_INT
    5126: 4,  # FLOAT
}
_TYPE_COUNTS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


@dataclass(frozen=True)
class ParsedAsset:
    """Normalized structural, geometry, texture, and extension summary of a 3D asset."""

    asset_name: str
    asset_format: str  # "glb" or "gltf"
    asset_sha256: str
    file_size_bytes: int
    file_size_mib: float
    mesh_count: int
    primitive_count: int
    draw_call_estimate: int
    triangle_count: int
    vertex_count: int
    material_count: int
    unique_materials_used: int
    attribute_signature_count: int
    texture_count: int
    image_count: int
    skin_count: int
    total_skin_joints: int
    max_skin_joints: int
    total_morph_targets: int
    max_morph_targets: int
    has_draco: bool
    has_meshopt: bool
    has_ktx2_basisu: bool
    has_mesh_compression: bool
    extensions_used: tuple[str, ...]
    extensions_required: tuple[str, ...]
    textures: tuple[TextureInfo, ...]
    total_texture_disk_bytes: int
    total_texture_vram_bytes: int
    total_texture_vram_mib: float
    max_texture_dimension: int

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["extensions_used"] = list(self.extensions_used)
        payload["extensions_required"] = list(self.extensions_required)
        payload["textures"] = [tex.to_dict() for tex in self.textures]
        return payload


def _require_list(obj: dict[str, Any], key: str, label: str) -> list[Any]:
    val = obj.get(key)
    if val is None:
        return []
    if not isinstance(val, list):
        raise InputError("E_SCHEMA", f"glTF '{key}' must be a JSON array.", label)
    return val


def _require_dict_entry(items: list[Any], index: Any, kind: str, label: str) -> dict[str, Any]:
    if type(index) is not int or not 0 <= index < len(items):
        raise InputError("E_INPUT_INVALID", f"Out-of-range glTF {kind} index: {index!r}.", label)
    entry = items[index]
    if not isinstance(entry, dict):
        raise InputError("E_SCHEMA", f"glTF {kind}[{index}] must be a JSON object.", label)
    return entry


def _decode_data_uri(uri: str, limit: int, label: str) -> bytes:
    header, sep, payload = uri.partition(",")
    if not sep:
        raise InputError("E_INPUT_INVALID", f"Malformed data URI in {label}.", label)
    if ";base64" not in header.lower():
        raise InputError("E_INPUT_INVALID", f"Only base64 data URIs are supported ({label}).", label)
    if len(payload) > ((limit * 4) // 3) + 16:
        raise InputError("E_IO", f"Data URI exceeds {limit} bytes limit ({label}).", label)
    try:
        raw = base64.b64decode(payload, validate=True)
    except ValueError as exc:
        raise InputError("E_INPUT_INVALID", f"Invalid base64 data URI ({label}): {exc}", label) from exc
    if len(raw) > limit:
        raise InputError("E_IO", f"Decoded data URI exceeds {limit} bytes limit ({label}).", label)
    return raw


def _resolve_contained_uri(package_root: Path, uri: str, label: str) -> tuple[Path, str]:
    """Resolve a relative glTF URI strictly inside `package_root` without symlink escapes."""
    if not isinstance(uri, str) or not uri.strip() or "\x00" in uri:
        raise InputError("E_UNSAFE_PATH", f"Invalid empty or NUL URI in {label}.", label)

    decoded = unquote(uri.strip())
    if "\\" in decoded or decoded.startswith("/") or decoded.startswith("//"):
        raise InputError("E_UNSAFE_PATH", f"Unsafe absolute or backslash URI '{uri}'.", uri)
    if len(decoded) >= 2 and decoded[1] == ":" and decoded[0].isalpha():
        raise InputError("E_UNSAFE_PATH", f"Unsafe Windows drive URI '{uri}'.", uri)
    if _SCHEME_RE.match(decoded):
        raise InputError("E_UNSAFE_PATH", f"External URI scheme refused: '{uri}'.", uri)

    parts = [p for p in decoded.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise InputError("E_UNSAFE_PATH", f"Path traversal URI refused: '{uri}'.", uri)

    current = package_root
    for segment in parts:
        current = current / segment
        if is_reparse_or_symlink(current):
            raise InputError(
                "E_UNSAFE_PATH",
                f"Refusing symlink/reparse point in external asset path: '{'/'.join(parts)}'.",
                "/".join(parts),
            )

    try:
        resolved = current.resolve()
        rel = resolved.relative_to(package_root)
    except (OSError, ValueError) as exc:
        raise InputError("E_UNSAFE_PATH", f"URI escapes package directory: '{uri}'.", uri) from exc

    rel_posix = rel.as_posix()
    if not resolved.exists() or not resolved.is_file():
        raise InputError("E_INPUT_INVALID", f"Referenced external file not found: '{rel_posix}'.", rel_posix)
    return resolved, rel_posix


def _validate_buffer_views_and_accessors(
    model: dict[str, Any],
    buffer_lengths: list[int],
    label: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    buffer_views = _require_list(model, "bufferViews", label)
    accessors = _require_list(model, "accessors", label)

    validated_views: list[dict[str, Any]] = []
    for idx, bv in enumerate(buffer_views):
        if not isinstance(bv, dict):
            raise InputError("E_SCHEMA", f"bufferView[{idx}] must be an object.", label)
        buf_idx = bv.get("buffer")
        if type(buf_idx) is not int or not 0 <= buf_idx < len(buffer_lengths):
            raise InputError("E_INPUT_INVALID", f"bufferView[{idx}] references invalid buffer {buf_idx!r}.", label)
        byte_offset = bv.get("byteOffset", 0)
        byte_length = bv.get("byteLength")
        if type(byte_offset) is not int or byte_offset < 0:
            raise InputError("E_INPUT_INVALID", f"bufferView[{idx}] invalid byteOffset.", label)
        if type(byte_length) is not int or byte_length < 0:
            raise InputError("E_INPUT_INVALID", f"bufferView[{idx}] invalid byteLength.", label)
        if byte_offset + byte_length > buffer_lengths[buf_idx]:
            raise InputError(
                "E_INPUT_INVALID",
                f"bufferView[{idx}] exceeds buffer[{buf_idx}] bounds.",
                label,
            )
        if "byteStride" in bv:
            stride = bv["byteStride"]
            if type(stride) is not int or not (4 <= stride <= 252) or stride % 4 != 0:
                raise InputError("E_INPUT_INVALID", f"bufferView[{idx}] invalid byteStride.", label)
        validated_views.append(bv)

    validated_accessors: list[dict[str, Any]] = []
    for idx, acc in enumerate(accessors):
        if not isinstance(acc, dict):
            raise InputError("E_SCHEMA", f"accessor[{idx}] must be an object.", label)
        comp_type = acc.get("componentType")
        acc_type = acc.get("type")
        count = acc.get("count")
        if comp_type not in _COMPONENT_SIZES:
            raise InputError("E_INPUT_INVALID", f"accessor[{idx}] invalid componentType {comp_type!r}.", label)
        if acc_type not in _TYPE_COUNTS:
            raise InputError("E_INPUT_INVALID", f"accessor[{idx}] invalid type {acc_type!r}.", label)
        if type(count) is not int or count < 1:
            raise InputError("E_INPUT_INVALID", f"accessor[{idx}] count must be >= 1.", label)

        elem_size = _COMPONENT_SIZES[comp_type] * _TYPE_COUNTS[acc_type]
        if "bufferView" in acc:
            bv_idx = acc["bufferView"]
            if type(bv_idx) is not int or not 0 <= bv_idx < len(validated_views):
                raise InputError("E_INPUT_INVALID", f"accessor[{idx}] out-of-range bufferView {bv_idx!r}.", label)
            bv = validated_views[bv_idx]
            bv_len = bv["byteLength"]
            acc_offset = acc.get("byteOffset", 0)
            if type(acc_offset) is not int or acc_offset < 0:
                raise InputError("E_INPUT_INVALID", f"accessor[{idx}] invalid byteOffset.", label)
            stride = bv.get("byteStride", elem_size)
            if stride < elem_size:
                raise InputError("E_INPUT_INVALID", f"accessor[{idx}] stride smaller than element size.", label)
            needed = acc_offset + (count - 1) * stride + elem_size
            if needed > bv_len:
                raise InputError("E_INPUT_INVALID", f"accessor[{idx}] exceeds bufferView[{bv_idx}] bounds.", label)

        if "sparse" in acc:
            sparse = acc["sparse"]
            if not isinstance(sparse, dict):
                raise InputError("E_SCHEMA", f"accessor[{idx}].sparse must be an object.", label)
            sp_count = sparse.get("count")
            if type(sp_count) is not int or not (1 <= sp_count <= count):
                raise InputError("E_INPUT_INVALID", f"accessor[{idx}] invalid sparse count.", label)
            for sub_key in ("indices", "values"):
                sub = sparse.get(sub_key)
                if not isinstance(sub, dict):
                    raise InputError("E_SCHEMA", f"accessor[{idx}].sparse.{sub_key} missing.", label)
                sbv = sub.get("bufferView")
                if type(sbv) is not int or not 0 <= sbv < len(validated_views):
                    raise InputError("E_INPUT_INVALID", f"accessor[{idx}].sparse.{sub_key} bad bufferView.", label)

        validated_accessors.append(acc)

    return validated_views, validated_accessors


def _count_primitive_triangles(mode: int, count: int) -> int:
    if mode == 4:  # TRIANGLES
        return count // 3
    if mode in (5, 6):  # TRIANGLE_STRIP / TRIANGLE_FAN
        return max(0, count - 2)
    return 0


def _collect_scene_mesh_instances(model: dict[str, Any], label: str) -> list[int]:
    """Validate the node forest and return mesh indices in the active scene."""
    nodes = _require_list(model, "nodes", label)
    meshes = _require_list(model, "meshes", label)
    scenes = _require_list(model, "scenes", label)

    # glTF requires disjoint strict trees, including nodes unused by any scene.
    parents: list[int | None] = [None] * len(nodes)
    for node_idx in range(len(nodes)):
        node = _require_dict_entry(nodes, node_idx, "node", label)
        if "mesh" in node:
            mesh_idx = node["mesh"]
            if type(mesh_idx) is not int or not 0 <= mesh_idx < len(meshes):
                raise InputError("E_INPUT_INVALID", f"node[{node_idx}] references invalid mesh {mesh_idx!r}.", label)
        children = node.get("children", [])
        if not isinstance(children, list):
            raise InputError("E_SCHEMA", f"node[{node_idx}].children must be an array.", label)
        for child_idx in children:
            if type(child_idx) is not int or not 0 <= child_idx < len(nodes):
                raise InputError("E_INPUT_INVALID", f"node[{node_idx}] invalid child {child_idx!r}.", label)
            if parents[child_idx] is not None:
                raise InputError("E_INPUT_INVALID", f"node[{child_idx}] is referenced more than once as a child.", label)
            parents[child_idx] = node_idx

    pending = [idx for idx, parent in enumerate(parents) if parent is None]
    validated_count = 0
    while pending:
        node_idx = pending.pop()
        validated_count += 1
        pending.extend(nodes[node_idx].get("children", []))
    if validated_count != len(nodes):
        raise InputError("E_INPUT_INVALID", "Cycle detected in glTF node hierarchy.", label)

    for scene_idx in range(len(scenes)):
        scene = _require_dict_entry(scenes, scene_idx, "scene", label)
        roots = scene.get("nodes", [])
        if not isinstance(roots, list):
            raise InputError("E_SCHEMA", f"scene[{scene_idx}].nodes must be an array.", label)
        seen_roots: set[int] = set()
        for root_idx in roots:
            _require_dict_entry(nodes, root_idx, "node", label)
            if parents[root_idx] is not None or root_idx in seen_roots:
                raise InputError("E_INPUT_INVALID", f"scene[{scene_idx}] references a non-root or repeated node {root_idx}.", label)
            seen_roots.add(root_idx)

    def walk(node_idx: int, out_meshes: list[int]) -> None:
        node = nodes[node_idx]
        if "mesh" in node:
            out_meshes.append(node["mesh"])
        for child_idx in node.get("children", []):
            walk(child_idx, out_meshes)

    instanced_meshes: list[int] = []
    if scenes:
        scene_idx = model.get("scene", 0)
        scene = _require_dict_entry(scenes, scene_idx, "scene", label)
        roots = scene.get("nodes", [])
        if not isinstance(roots, list):
            raise InputError("E_SCHEMA", f"scene[{scene_idx}].nodes must be an array.", label)
        for root_idx in roots:
            walk(root_idx, instanced_meshes)
    else:
        for node in nodes:
            if isinstance(node, dict) and "mesh" in node:
                instanced_meshes.append(node["mesh"])

    return instanced_meshes


def parse_asset(path: Path) -> ParsedAsset:
    """Safely parse a `.glb` or `.gltf` asset and probe embedded/local textures."""
    raw_path = Path(path)
    label = raw_path.name or "."

    if is_reparse_or_symlink(raw_path):
        raise InputError("E_UNSAFE_PATH", f"Refusing symlink/reparse input asset: {label}", label)
    if not raw_path.exists():
        raise InputError("E_INPUT_INVALID", f"Asset path does not exist: {label}", label)
    if not raw_path.is_file():
        raise InputError("E_INPUT_INVALID", f"Asset path must be a regular file: {label}", label)

    ext = raw_path.suffix.lower()
    if ext not in (".glb", ".gltf"):
        raise InputError(
            "E_INPUT_INVALID",
            f"Unsupported asset extension '{raw_path.suffix}'; expected .glb or .gltf.",
            label,
        )

    asset_root = raw_path.parent.resolve()
    bin_blobs: list[bytes] = []
    total_disk_bytes = 0
    hasher = hashlib.sha256()

    if ext == ".glb":
        raw_glb = bounded_read_bytes(raw_path, MAX_GLB_BYTES, label)
        total_disk_bytes = len(raw_glb)
        hasher.update(raw_glb)

        if len(raw_glb) < 20:
            raise InputError("E_INPUT_INVALID", "GLB file too short (< 20 bytes).", label)
        magic, version, total_len = struct.unpack_from("<4sII", raw_glb, 0)
        if magic != GLB_MAGIC:
            raise InputError("E_INPUT_INVALID", "Invalid GLB magic header (expected 'glTF').", label)
        if version != GLB_VERSION:
            raise InputError("E_INPUT_INVALID", f"Unsupported GLB version {version} (expected 2).", label)
        if total_len != len(raw_glb):
            raise InputError(
                "E_INPUT_INVALID",
                f"GLB header length ({total_len}) does not match file length ({len(raw_glb)}).",
                label,
            )

        json_len, json_type = struct.unpack_from("<I4s", raw_glb, 12)
        if json_type != CHUNK_JSON:
            raise InputError("E_INPUT_INVALID", "First GLB chunk must be JSON.", label)
        if json_len % 4 != 0 or 20 + json_len > total_len:
            raise InputError("E_INPUT_INVALID", "Malformed GLB JSON chunk bounds or alignment.", label)

        model = parse_strict_json(raw_glb[20 : 20 + json_len], label)
        if not isinstance(model, dict):
            raise InputError("E_SCHEMA", "GLB JSON root must be an object.", label)

        offset = 20 + json_len
        bin_chunk: bytes | None = None
        while offset < total_len:
            if offset + 8 > total_len:
                raise InputError("E_INPUT_INVALID", "Truncated GLB chunk header.", label)
            chunk_len, chunk_type = struct.unpack_from("<I4s", raw_glb, offset)
            offset += 8
            if chunk_len % 4 != 0 or offset + chunk_len > total_len:
                raise InputError("E_INPUT_INVALID", "Malformed GLB chunk length or alignment.", label)
            if chunk_type == CHUNK_JSON:
                raise InputError("E_INPUT_INVALID", "Duplicate GLB JSON chunk is invalid.", label)
            if chunk_type == CHUNK_BIN:
                if bin_chunk is not None:
                    raise InputError("E_INPUT_INVALID", "Duplicate GLB BIN chunk is invalid.", label)
                bin_chunk = raw_glb[offset : offset + chunk_len]
            offset += chunk_len

        buffers = _require_list(model, "buffers", label)
        buffer_lengths: list[int] = []
        for idx, buf in enumerate(buffers):
            if not isinstance(buf, dict):
                raise InputError("E_SCHEMA", f"buffers[{idx}] must be an object.", label)
            declared_len = buf.get("byteLength")
            if type(declared_len) is not int or declared_len < 0:
                raise InputError("E_INPUT_INVALID", f"buffers[{idx}] invalid byteLength.", label)
            uri = buf.get("uri")
            if uri is None:
                if idx != 0 or bin_chunk is None:
                    raise InputError("E_INPUT_INVALID", f"buffers[{idx}] references missing GLB BIN chunk.", label)
                if declared_len > len(bin_chunk):
                    raise InputError("E_INPUT_INVALID", "buffers[0].byteLength exceeds GLB BIN chunk length.", label)
                bin_blobs.append(bin_chunk)
            elif isinstance(uri, str) and uri.startswith("data:"):
                decoded = _decode_data_uri(uri, MAX_EXTERNAL_BIN_BYTES, f"buffers[{idx}]")
                if declared_len > len(decoded):
                    raise InputError("E_INPUT_INVALID", f"buffers[{idx}] byteLength exceeds data URI.", label)
                bin_blobs.append(decoded)
            else:
                raise InputError("E_UNSAFE_PATH", f"GLB buffer[{idx}] cannot reference external URI.", label)
            buffer_lengths.append(declared_len)
    else:
        raw_gltf = bounded_read_bytes(raw_path, MAX_GLTF_JSON_BYTES, label)
        total_disk_bytes = len(raw_gltf)
        hasher.update(raw_gltf)
        model = parse_strict_json(raw_gltf, label)
        if not isinstance(model, dict):
            raise InputError("E_SCHEMA", "glTF JSON root must be an object.", label)

        seen_external: set[Path] = set()
        buffers = _require_list(model, "buffers", label)
        buffer_lengths = []
        for idx, buf in enumerate(buffers):
            if not isinstance(buf, dict):
                raise InputError("E_SCHEMA", f"buffers[{idx}] must be an object.", label)
            declared_len = buf.get("byteLength")
            if type(declared_len) is not int or declared_len < 0:
                raise InputError("E_INPUT_INVALID", f"buffers[{idx}] invalid byteLength.", label)
            uri = buf.get("uri")
            if not isinstance(uri, str):
                raise InputError("E_INPUT_INVALID", f"glTF buffers[{idx}] requires a uri.", label)
            if uri.startswith("data:"):
                blob = _decode_data_uri(uri, MAX_EXTERNAL_BIN_BYTES, f"buffers[{idx}]")
            else:
                resolved, rel_posix = _resolve_contained_uri(asset_root, uri, f"buffers[{idx}]")
                blob = bounded_read_bytes(resolved, MAX_EXTERNAL_BIN_BYTES, rel_posix)
                if resolved not in seen_external:
                    seen_external.add(resolved)
                    total_disk_bytes += len(blob)
                    hasher.update(rel_posix.encode("utf-8"))
                    hasher.update(blob)
            if declared_len > len(blob):
                raise InputError("E_INPUT_INVALID", f"buffers[{idx}].byteLength exceeds actual buffer size.", label)
            bin_blobs.append(blob)
            buffer_lengths.append(declared_len)

    asset_meta = model.get("asset")
    if not isinstance(asset_meta, dict) or not str(asset_meta.get("version", "")).startswith("2."):
        raise InputError("E_SCHEMA", "glTF asset.version must be 2.x.", label)

    buffer_views, accessors = _validate_buffer_views_and_accessors(model, buffer_lengths, label)

    meshes = _require_list(model, "meshes", label)
    materials = _require_list(model, "materials", label)
    textures = _require_list(model, "textures", label)
    images = _require_list(model, "images", label)
    skins = _require_list(model, "skins", label)

    ext_used: set[str] = set()
    ext_required: set[str] = set()
    for item in _require_list(model, "extensionsUsed", label):
        if isinstance(item, str):
            ext_used.add(item)
    for item in _require_list(model, "extensionsRequired", label):
        if isinstance(item, str):
            ext_required.add(item)

    for bv in buffer_views:
        bv_ext = bv.get("extensions", {})
        if isinstance(bv_ext, dict):
            ext_used.update(bv_ext.keys())
    for mat in materials:
        if isinstance(mat, dict) and isinstance(mat.get("extensions"), dict):
            ext_used.update(mat["extensions"].keys())
    for tex in textures:
        if isinstance(tex, dict) and isinstance(tex.get("extensions"), dict):
            ext_used.update(tex["extensions"].keys())

    # Analyze each mesh independently first
    mesh_stats: list[tuple[int, int, int]] = []  # (primitives, triangles, vertices)
    total_primitives = 0
    total_triangles_unique = 0
    total_vertices_unique = 0
    used_materials: set[int] = set()
    attr_signatures: set[tuple[tuple[str, ...], int | None]] = set()
    total_morph_targets = 0
    max_morph_targets = 0
    has_draco = "KHR_draco_mesh_compression" in ext_used or "KHR_draco_mesh_compression" in ext_required

    for mesh_idx, mesh in enumerate(meshes):
        if not isinstance(mesh, dict):
            raise InputError("E_SCHEMA", f"meshes[{mesh_idx}] must be an object.", label)
        primitives = mesh.get("primitives")
        if not isinstance(primitives, list) or not primitives:
            raise InputError("E_SCHEMA", f"meshes[{mesh_idx}].primitives must be a non-empty array.", label)

        m_tris = 0
        m_verts = 0
        for prim_idx, prim in enumerate(primitives):
            if not isinstance(prim, dict):
                raise InputError("E_SCHEMA", f"meshes[{mesh_idx}].primitives[{prim_idx}] must be an object.", label)
            attrs = prim.get("attributes")
            if not isinstance(attrs, dict) or not attrs:
                raise InputError(
                    "E_SCHEMA",
                    f"meshes[{mesh_idx}].primitives[{prim_idx}].attributes must be a non-empty object.",
                    label,
                )

            prim_exts = prim.get("extensions", {})
            if isinstance(prim_exts, dict):
                ext_used.update(prim_exts.keys())
                if "KHR_draco_mesh_compression" in prim_exts:
                    has_draco = True

            mode = prim.get("mode", 4)
            if type(mode) is not int or not 0 <= mode <= 6:
                raise InputError("E_INPUT_INVALID", f"Invalid primitive mode {mode!r}.", label)

            vert_count = 0
            if "POSITION" in attrs:
                pos_acc = _require_dict_entry(accessors, attrs["POSITION"], "accessor", label)
                vert_count = pos_acc["count"]
            else:
                first_acc_idx = next(iter(attrs.values()))
                first_acc = _require_dict_entry(accessors, first_acc_idx, "accessor", label)
                vert_count = first_acc["count"]

            if "indices" in prim:
                idx_acc = _require_dict_entry(accessors, prim["indices"], "accessor", label)
                tri_count = _count_primitive_triangles(mode, idx_acc["count"])
            else:
                tri_count = _count_primitive_triangles(mode, vert_count)

            mat_idx = prim.get("material")
            if mat_idx is not None:
                _require_dict_entry(materials, mat_idx, "material", label)
                used_materials.add(mat_idx)

            targets = prim.get("targets", [])
            if not isinstance(targets, list):
                raise InputError("E_SCHEMA", f"meshes[{mesh_idx}].primitives[{prim_idx}].targets must be an array.", label)
            t_len = len(targets)
            total_morph_targets += t_len
            max_morph_targets = max(max_morph_targets, t_len)

            attr_signatures.add((tuple(sorted(str(k) for k in attrs.keys())), mat_idx))
            total_primitives += 1
            m_tris += tri_count
            m_verts += vert_count

        total_triangles_unique += m_tris
        total_vertices_unique += m_verts
        mesh_stats.append((len(primitives), m_tris, m_verts))

    instanced_meshes = _collect_scene_mesh_instances(model, label)
    if instanced_meshes:
        draw_calls = sum(mesh_stats[m_idx][0] for m_idx in instanced_meshes)
        scene_tris = sum(mesh_stats[m_idx][1] for m_idx in instanced_meshes)
        scene_verts = sum(mesh_stats[m_idx][2] for m_idx in instanced_meshes)
    else:
        draw_calls = total_primitives
        scene_tris = total_triangles_unique
        scene_verts = total_vertices_unique

    # Skins
    total_skin_joints = 0
    max_skin_joints = 0
    for s_idx, skin in enumerate(skins):
        if not isinstance(skin, dict):
            raise InputError("E_SCHEMA", f"skins[{s_idx}] must be an object.", label)
        joints = skin.get("joints", [])
        if not isinstance(joints, list):
            raise InputError("E_SCHEMA", f"skins[{s_idx}].joints must be an array.", label)
        total_skin_joints += len(joints)
        max_skin_joints = max(max_skin_joints, len(joints))

    # Probe images
    probed_textures: list[TextureInfo] = []
    seen_image_paths: set[Path] = set()
    for img_idx, img in enumerate(images):
        if not isinstance(img, dict):
            raise InputError("E_SCHEMA", f"images[{img_idx}] must be an object.", label)
        img_name = str(img.get("name") or f"image_{img_idx}")[:64]
        mime = str(img.get("mimeType") or "")
        if "bufferView" in img:
            bv = _require_dict_entry(buffer_views, img["bufferView"], "bufferView", label)
            buf_idx = bv["buffer"]
            start = bv.get("byteOffset", 0)
            length = bv["byteLength"]
            slice_bytes = memoryview(bin_blobs[buf_idx])[start : start + length]
            probed = probe_texture_bytes(
                index=img_idx,
                name=img_name,
                source_type="bufferView",
                declared_mime=mime,
                raw=slice_bytes,
                disk_bytes=length,
            )
            probed_textures.append(probed)
        elif "uri" in img:
            uri = img["uri"]
            if not isinstance(uri, str):
                raise InputError("E_SCHEMA", f"images[{img_idx}].uri must be a string.", label)
            if uri.startswith("data:"):
                raw_img = _decode_data_uri(uri, MAX_IMAGE_BYTES, f"images[{img_idx}]")
                probed = probe_texture_bytes(
                    index=img_idx,
                    name=img_name,
                    source_type="data_uri",
                    declared_mime=mime,
                    raw=raw_img,
                    disk_bytes=len(raw_img),
                )
            else:
                if ext == ".glb":
                    raise InputError("E_UNSAFE_PATH", f"GLB images[{img_idx}] cannot reference external URI.", label)
                resolved, rel_posix = _resolve_contained_uri(asset_root, uri, f"images[{img_idx}]")
                raw_img = bounded_read_bytes(resolved, MAX_IMAGE_BYTES, rel_posix)
                if resolved not in seen_image_paths:
                    seen_image_paths.add(resolved)
                    total_disk_bytes += len(raw_img)
                    hasher.update(rel_posix.encode("utf-8"))
                    hasher.update(raw_img)
                probed = probe_texture_bytes(
                    index=img_idx,
                    name=rel_posix,
                    source_type="file",
                    declared_mime=mime,
                    raw=raw_img,
                    disk_bytes=len(raw_img),
                )
            probed_textures.append(probed)
        else:
            raise InputError("E_INPUT_INVALID", f"images[{img_idx}] missing both bufferView and uri.", label)

    has_meshopt = (
        "EXT_meshopt_compression" in ext_used
        or "KHR_meshopt_compression" in ext_used
        or "EXT_meshopt_compression" in ext_required
    )
    has_ktx2 = (
        "KHR_texture_basisu" in ext_used
        or "KHR_texture_basisu" in ext_required
        or any(t.detected_format == "ktx2" for t in probed_textures)
    )

    total_tex_disk = sum(t.disk_bytes for t in probed_textures)
    total_tex_vram = sum(t.decoded_vram_bytes for t in probed_textures)
    max_dim = max(
        (max(t.width or 0, t.height or 0) for t in probed_textures),
        default=0,
    )

    return ParsedAsset(
        asset_name=label,
        asset_format=ext.lstrip("."),
        asset_sha256=hasher.hexdigest() if ext == ".gltf" else sha256_bytes(raw_glb),
        file_size_bytes=total_disk_bytes,
        file_size_mib=round(total_disk_bytes / MIB, 3),
        mesh_count=len(meshes),
        primitive_count=total_primitives,
        draw_call_estimate=draw_calls,
        triangle_count=scene_tris,
        vertex_count=scene_verts,
        material_count=len(materials),
        unique_materials_used=len(used_materials),
        attribute_signature_count=len(attr_signatures),
        texture_count=len(textures),
        image_count=len(probed_textures),
        skin_count=len(skins),
        total_skin_joints=total_skin_joints,
        max_skin_joints=max_skin_joints,
        total_morph_targets=total_morph_targets,
        max_morph_targets=max_morph_targets,
        has_draco=has_draco,
        has_meshopt=has_meshopt,
        has_ktx2_basisu=has_ktx2,
        has_mesh_compression=has_draco or has_meshopt,
        extensions_used=tuple(sorted(ext_used)),
        extensions_required=tuple(sorted(ext_required)),
        textures=tuple(probed_textures),
        total_texture_disk_bytes=total_tex_disk,
        total_texture_vram_bytes=total_tex_vram,
        total_texture_vram_mib=round(total_tex_vram / MIB, 2),
        max_texture_dimension=max_dim,
    )
