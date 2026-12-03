"""Zero-GPU texture header probing and decoded GPU VRAM estimation."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import struct
from typing import Any


MIPMAP_CHAIN_FACTOR = 4.0 / 3.0
MIB = 1024 * 1024

_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_KTX2_SIG = b"\xabKTX 20\xbb\r\n\x1a\n"
_JPEG_SOF_MARKERS = {
    0xC0, 0xC1, 0xC2, 0xC3,
    0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB,
    0xCD, 0xCE, 0xCF,
}

# Vulkan VkFormat ranges for common GPU block-compressed texture formats
_VK_4BPP_FORMATS = {
    131, 132, 133, 134,  # BC1 RGB/RGBA
    139, 140,            # BC4
    147, 148, 149, 150,  # ETC2 R8G8B8 / A1
    153, 154,            # EAC R11
}
_VK_8BPP_FORMATS = {
    135, 136, 137, 138,  # BC2 / BC3
    141, 142, 143, 144,  # BC5 / BC6H
    145, 146,            # BC7
    151, 152,            # ETC2 R8G8B8A8
    155, 156,            # EAC R11G11
    157, 158,            # ASTC 4x4
    159, 160,            # ASTC 5x4
}


@dataclass(frozen=True)
class TextureInfo:
    """Probed image dimensions, disk size, and estimated decoded GPU VRAM."""

    index: int
    name: str
    source_type: str
    declared_mime: str
    detected_format: str
    width: int | None
    height: int | None
    disk_bytes: int
    decoded_vram_bytes: int
    decoded_vram_mib: float
    compressed_gpu: bool
    has_mipmaps_assumed: bool
    amplification_ratio: float
    vram_bomb: bool
    note: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _probe_png(raw: bytes | memoryview) -> tuple[int | None, int | None, float, str]:
    if len(raw) < 26 or bytes(raw[:8]) != _PNG_SIG or bytes(raw[12:16]) != b"IHDR":
        return None, None, 4.0, "Malformed PNG header"
    width, height, bit_depth, color_type = struct.unpack_from(">IIBB", raw, 16)
    if width == 0 or height == 0:
        return None, None, 4.0, "PNG has zero dimension"
    bpp = 8.0 if bit_depth == 16 else 4.0
    note = f"PNG {width}x{height} ({bit_depth}-bit, color_type={color_type}) -> RGBA8888+mips"
    if bit_depth == 16:
        note = f"PNG {width}x{height} (16-bit) -> RGBA16+mips"
    return width, height, bpp, note


def _probe_jpeg(raw: bytes | memoryview) -> tuple[int | None, int | None, float, str]:
    length = len(raw)
    if length < 4 or raw[0] != 0xFF or raw[1] != 0xD8:
        return None, None, 4.0, "Malformed JPEG header"
    offset = 2
    while offset + 1 < length:
        if raw[offset] != 0xFF:
            offset += 1
            continue
        while offset < length and raw[offset] == 0xFF:
            offset += 1
        if offset >= length:
            break
        marker = raw[offset]
        offset += 1
        if marker in (0x00, 0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if marker in (0xD9, 0xDA):
            break
        if offset + 2 > length:
            break
        seg_len = struct.unpack_from(">H", raw, offset)[0]
        if seg_len < 2 or offset + seg_len > length:
            break
        if marker in _JPEG_SOF_MARKERS and seg_len >= 8:
            precision, height, width, components = struct.unpack_from(">BHHB", raw, offset + 2)
            if width > 0 and height > 0:
                return (
                    width,
                    height,
                    4.0,
                    f"JPEG {width}x{height} ({components}ch, {precision}-bit) -> RGBA8888+mips",
                )
            break
        offset += seg_len
    return None, None, 4.0, "JPEG SOF dimension marker not found"


def _probe_webp(raw: bytes | memoryview) -> tuple[int | None, int | None, float, str]:
    if len(raw) < 25 or bytes(raw[:4]) != b"RIFF" or bytes(raw[8:12]) != b"WEBP":
        return None, None, 4.0, "Malformed WebP header"
    chunk = bytes(raw[12:16])
    if chunk == b"VP8X" and len(raw) >= 30:
        width = int.from_bytes(raw[24:27], "little") + 1
        height = int.from_bytes(raw[27:30], "little") + 1
        return width, height, 4.0, f"WebP(VP8X) {width}x{height} -> RGBA8888+mips"
    if chunk == b"VP8 " and len(raw) >= 30 and bytes(raw[23:26]) == b"\x9d\x01\x2a":
        w_raw, h_raw = struct.unpack_from("<HH", raw, 26)
        width = w_raw & 0x3FFF
        height = h_raw & 0x3FFF
        if width > 0 and height > 0:
            return width, height, 4.0, f"WebP(VP8) {width}x{height} -> RGBA8888+mips"
    if chunk == b"VP8L" and len(raw) >= 25 and raw[20] == 0x2F:
        bits = struct.unpack_from("<I", raw, 21)[0]
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
        return width, height, 4.0, f"WebP(VP8L) {width}x{height} -> RGBA8888+mips"
    return None, None, 4.0, "WebP dimensions could not be decoded"


def _probe_ktx2(
    raw: bytes | memoryview,
) -> tuple[int | None, int | None, float, bool, bool, int, str]:
    if len(raw) < 80 or bytes(raw[:12]) != _KTX2_SIG:
        return None, None, 1.0, False, True, 1, "Malformed KTX2 header"
    vk_format, _type_size, width, height, depth, layers, faces, level_count, supercomp = (
        struct.unpack_from("<9I", raw, 12)
    )
    if width == 0 or height == 0:
        return None, None, 1.0, False, True, 1, "KTX2 has zero dimension"

    slice_mult = max(1, depth) * max(1, layers) * max(1, faces)
    has_mips = level_count != 1

    if vk_format == 0:
        # BasisU universal container (supercompressionScheme 1=BasisLZ/ETC1S, 2=Zstd/UASTC, 0=UASTC)
        if supercomp == 1:
            bpp = 0.5
            codec = "BasisLZ/ETC1S"
        else:
            bpp = 1.0
            codec = "BasisU/UASTC"
        compressed_gpu = True
        note = f"KTX2({codec}) {width}x{height} (mips={'yes' if has_mips else '1'})"
    elif vk_format in _VK_4BPP_FORMATS:
        bpp = 0.5
        compressed_gpu = True
        note = f"KTX2(vkFormat={vk_format}, 4bpp) {width}x{height}"
    elif vk_format in _VK_8BPP_FORMATS:
        bpp = 1.0
        compressed_gpu = True
        note = f"KTX2(vkFormat={vk_format}, 8bpp) {width}x{height}"
    else:
        bpp = 4.0
        compressed_gpu = False
        note = f"KTX2(uncompressed vkFormat={vk_format}) {width}x{height}"

    return width, height, bpp, compressed_gpu, has_mips, slice_mult, note


def probe_texture_bytes(
    index: int,
    name: str,
    source_type: str,
    declared_mime: str,
    raw: bytes | memoryview,
    disk_bytes: int | None = None,
) -> TextureInfo:
    """Inspect image header bytes and estimate decoded GPU VRAM."""
    actual_disk_bytes = len(raw) if disk_bytes is None else disk_bytes
    detected_format = "unknown"
    width: int | None = None
    height: int | None = None
    bpp = 4.0
    compressed_gpu = False
    has_mips = True
    slice_mult = 1
    note = "Unrecognized texture format"

    head = bytes(raw[:16])
    if head.startswith(_PNG_SIG):
        detected_format = "png"
        width, height, bpp, note = _probe_png(raw)
    elif head[:2] == b"\xff\xd8":
        detected_format = "jpeg"
        width, height, bpp, note = _probe_jpeg(raw)
    elif len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        detected_format = "webp"
        width, height, bpp, note = _probe_webp(raw)
    elif head.startswith(_KTX2_SIG):
        detected_format = "ktx2"
        width, height, bpp, compressed_gpu, has_mips, slice_mult, note = _probe_ktx2(raw)
    else:
        if declared_mime == "image/png":
            detected_format = "png"
            note = "Declared image/png but PNG signature missing"
        elif declared_mime == "image/jpeg":
            detected_format = "jpeg"
            note = "Declared image/jpeg but JPEG SOI marker missing"
        elif declared_mime == "image/webp":
            detected_format = "webp"
            note = "Declared image/webp but RIFF/WEBP header missing"
        elif declared_mime == "image/ktx2":
            detected_format = "ktx2"
            note = "Declared image/ktx2 but KTX2 identifier missing"

    if width is not None and height is not None:
        mip_factor = MIPMAP_CHAIN_FACTOR if has_mips else 1.0
        vram_bytes = int(round(width * height * slice_mult * bpp * mip_factor))
    else:
        vram_bytes = 0

    vram_mib = round(vram_bytes / MIB, 2)
    amp_ratio = round(vram_bytes / max(1, actual_disk_bytes), 2) if vram_bytes > 0 else 0.0
    is_bomb = (not compressed_gpu) and (vram_mib >= 16.0) and (amp_ratio >= 8.0)

    return TextureInfo(
        index=index,
        name=name,
        source_type=source_type,
        declared_mime=declared_mime,
        detected_format=detected_format,
        width=width,
        height=height,
        disk_bytes=actual_disk_bytes,
        decoded_vram_bytes=vram_bytes,
        decoded_vram_mib=vram_mib,
        compressed_gpu=compressed_gpu,
        has_mipmaps_assumed=has_mips,
        amplification_ratio=amp_ratio,
        vram_bomb=is_bomb,
        note=note,
    )
