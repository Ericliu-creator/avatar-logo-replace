"""Minimal end-to-end CLI regressions using generated fixtures, no downloads."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "src.png"
        self.logo = self.root / "master.png"
        self.track = self.root / "target.json"
        self.out = self.root / "out.png"
        Image.new("RGB", (96, 64), "#102030").save(self.src)
        mark = Image.new("RGBA", (32, 24), "#00000000")
        mark.paste("#FF2040", (8, 6, 24, 18))
        mark.save(self.logo)
        self.corners = [[12, 8], [44, 8], [44, 32], [12, 32]]
        self.data = dict(width=96, height=64, patch="#AABBCC",
                         keyframes=[dict(frame=0, quad=self.corners)])

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(ROOT / "avatar_logo.py"), *map(str, args)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        if not ok:
            self.assertNotIn("Traceback", result.stderr)

    def render(self, ok=True):
        self.track.write_text(json.dumps(self.data))
        self.cli("render", self.src, self.logo, self.track, self.out, ok=ok)
        if not ok:
            self.assertFalse(self.out.exists())

    def test_patch_and_master(self):
        self.render()
        with Image.open(self.out) as img:
            self.assertEqual(img.getpixel((28, 20)), (255, 32, 64, 255))
            self.assertEqual(img.getpixel((14, 10)), (170, 187, 204, 255))
            self.assertEqual(img.getpixel((60, 25)), (16, 32, 48, 255))
        old = self.out.read_bytes()
        self.cli("render", self.src, self.logo, self.track, self.out, ok=False)
        self.assertEqual(old, self.out.read_bytes())

    def test_png_patch(self):
        Image.new("RGB", (32, 24), "#777777").save(self.root / "mat.png")
        self.data["patch"] = "mat.png"
        self.render()
        with Image.open(self.out) as img:
            self.assertEqual(img.getpixel((14, 10)), (119, 119, 119, 255))

    def test_transparency_and_rotated_quad(self):
        del self.data["patch"]
        self.data["keyframes"][0]["quad"] = [[20, 5], [52, 12], [44, 36], [12, 29]]
        self.render()
        with Image.open(self.out) as img:
            self.assertEqual(img.getpixel((32, 21)), (255, 32, 64, 255))
            self.assertEqual(img.getpixel((23, 9)), (16, 32, 48, 255))
            self.assertEqual(img.getpixel((51, 35)), (16, 32, 48, 255))

    def test_minified_fine_detail_does_not_form_stripes(self):
        # Two 2px bands are far too fine for the projected resolution. The
        # interior should settle at the average, not pick up a periodic beat.
        mark = Image.new("RGBA", (768, 384), (31, 19, 41, 255))
        for x in range(0, mark.width, 4):
            mark.paste((255, 19, 41, 255), (x, 0, x+2, mark.height))
        mark.save(self.logo)
        self.data.pop("patch")
        self.data["keyframes"][0]["quad"] = [
            [22.21, 15.30], [80.91, 17.48], [79.50, 43.21], [22.83, 48.80]
        ]
        self.render()
        with Image.open(self.out) as img:
            self.assertLessEqual(np.abs(np.asarray(img)[30:39, 48:66, 0].astype(int) - 143).max(), 4)
            self.assertEqual(img.getpixel((5, 5)), (16, 32, 48, 255))

    def test_minified_transparent_detail_has_no_hidden_color_halo(self):
        # The red RGB under zero alpha must not leak while prefiltering.
        mark = Image.new("RGBA", (512, 256), (255, 0, 0, 0))
        for x in range(0, mark.width, 4):
            mark.paste((8, 232, 48, 255), (x, 0, x+2, mark.height))
        mark.save(self.logo)
        self.data.pop("patch")
        self.data["keyframes"][0]["quad"] = [
            [15.30, 12.10], [73.12, 14.00], [72.81, 40.55], [13.45, 44.77]
        ]
        self.render()
        with Image.open(self.out) as img:
            for r, g, b, a in np.asarray(img)[21:34, 34:54].astype(int).reshape(-1, 4):
                self.assertLessEqual(abs(r-12), 3)
                self.assertLessEqual(abs(g-132), 4)
                self.assertLessEqual(abs(b-48), 2)
                self.assertEqual(a, 255)

    def test_reject_wrong_size(self):
        self.data.update(width=95)
        self.render(False)

    def test_reject_inverted_quad(self):
        self.corners.reverse()
        self.render(False)

    def test_reject_unsafe_patch(self):
        self.data.update(patch="../other.png")
        self.render(False)

    def test_reject_invisible_master(self):
        Image.new("RGBA", (32, 24)).save(self.logo)
        self.render(False)

    def test_video_motion_audio_and_frame_command(self):
        self.src = self.root / "movie.mp4"
        self.out = self.root / "output.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=black:size=96x64:rate=12:duration=1", "-f", "lavfi", "-i",
                        "sine=frequency=400:duration=1", "-c:v", "libx264", "-c:a", "aac", str(self.src)],
                       check=True)
        self.data["keyframes"].append(dict(frame=10, quad=[[x+44, y] for x, y in self.corners]))
        self.render()
        def digest(file):
            return hashlib.sha256(subprocess.check_output(
                ["ffmpeg", "-v", "error", "-i", str(file), "-map", "0:a:0", "-c", "copy",
                 "-f", "adts", "-"])).digest()
        self.assertEqual(digest(self.src), digest(self.out))
        self.cli("frame", self.out, 5, self.root / "middle.png")
        with Image.open(self.root / "middle.png") as img:
            self.assertGreater(img.getpixel((50, 20))[0], 210)
            self.assertLess(img.getpixel((18, 20))[0], 30)
        self.cli("frame", self.out, 12, self.root / "past.png", ok=False)
        self.assertFalse((self.root / "past.png").exists())


if __name__ == "__main__":
    unittest.main()
