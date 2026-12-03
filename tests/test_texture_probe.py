"""Tests for zero-GPU texture header probing and VRAM estimation."""

from __future__ import annotations

from pathlib import Path
import struct
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from examples.generate_examples import (  # noqa: E402
    make_minimal_jpeg,
    make_minimal_ktx2,
    make_minimal_png,
    make_minimal_webp,
)
from polybudget.texture_probe import probe_texture_bytes  # noqa: E402


class TextureProbeTests(unittest.TestCase):
    def test_png_8bit_and_16bit_vram_estimation(self) -> None:
        png_8 = make_minimal_png(2048, 2048, bit_depth=8)
        info_8 = probe_texture_bytes(0, "albedo.png", "bufferView", "image/png", png_8)
        self.assertEqual(info_8.detected_format, "png")
        self.assertEqual((info_8.width, info_8.height), (2048, 2048))
        self.assertFalse(info_8.compressed_gpu)
        # 2048*2048 * 4 * 4/3 = 22,369,621 bytes = 21.33 MiB
        self.assertAlmostEqual(info_8.decoded_vram_mib, 21.33, places=2)
        self.assertTrue(info_8.vram_bomb)

        png_16 = make_minimal_png(1024, 1024, bit_depth=16)
        info_16 = probe_texture_bytes(1, "height16.png", "bufferView", "image/png", png_16)
        self.assertEqual((info_16.width, info_16.height), (1024, 1024))
        # 1024*1024 * 8 * 4/3 = 10.67 MiB
        self.assertAlmostEqual(info_16.decoded_vram_mib, 10.67, places=2)

    def test_jpeg_sof0_and_progressive_sof2_vram_bomb(self) -> None:
        jpg_4k = make_minimal_jpeg(4096, 4096)
        info = probe_texture_bytes(0, "bomb.jpg", "bufferView", "image/jpeg", jpg_4k)
        self.assertEqual(info.detected_format, "jpeg")
        self.assertEqual((info.width, info.height), (4096, 4096))
        self.assertAlmostEqual(info.decoded_vram_mib, 85.33, places=2)
        self.assertTrue(info.vram_bomb)

        # Build progressive SOF2 JPEG
        sof2_body = struct.pack(">BHHB", 8, 1080, 1920, 3) + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
        sof2 = b"\xff\xd8\xff\xc2" + struct.pack(">H", len(sof2_body) + 2) + sof2_body + b"\xff\xd9"
        info_p = probe_texture_bytes(1, "prog.jpg", "file", "image/jpeg", sof2)
        self.assertEqual((info_p.width, info_p.height), (1920, 1080))

    def test_webp_variants(self) -> None:
        for variant in ("VP8X", "VP8 ", "VP8L"):
            with self.subTest(variant=variant):
                raw = make_minimal_webp(1024, 512, variant=variant)
                info = probe_texture_bytes(0, f"tex_{variant}.webp", "bufferView", "image/webp", raw)
                self.assertEqual(info.detected_format, "webp")
                self.assertEqual((info.width, info.height), (1024, 512))
                self.assertFalse(info.compressed_gpu)

    def test_ktx2_basisu_and_vkformat_compressed_vram(self) -> None:
        ktx_uastc = make_minimal_ktx2(4096, 4096, vk_format=0, level_count=12, supercompression=2)
        info_u = probe_texture_bytes(0, "uastc.ktx2", "bufferView", "image/ktx2", ktx_uastc)
        self.assertEqual(info_u.detected_format, "ktx2")
        self.assertTrue(info_u.compressed_gpu)
        self.assertFalse(info_u.vram_bomb)
        # 4096*4096 * 1.0 * 4/3 = 21.33 MiB (4x smaller than RGBA8888 85.33 MiB)
        self.assertAlmostEqual(info_u.decoded_vram_mib, 21.33, places=2)

        ktx_etc1s = make_minimal_ktx2(2048, 2048, vk_format=0, level_count=1, supercompression=1)
        info_e = probe_texture_bytes(1, "etc1s.ktx2", "bufferView", "image/ktx2", ktx_etc1s)
        self.assertTrue(info_e.compressed_gpu)
        self.assertFalse(info_e.has_mipmaps_assumed)
        # 2048*2048 * 0.5 * 1.0 = 2.00 MiB
        self.assertAlmostEqual(info_e.decoded_vram_mib, 2.0, places=2)

    def test_unknown_or_corrupt_image_bytes(self) -> None:
        info = probe_texture_bytes(0, "bad.bin", "bufferView", "image/png", b"NOT_AN_IMAGE")
        self.assertIsNone(info.width)
        self.assertIsNone(info.height)
        self.assertEqual(info.decoded_vram_bytes, 0)


if __name__ == "__main__":
    unittest.main()
