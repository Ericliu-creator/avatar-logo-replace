import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
import numpy as np
try:
    import cv2 as cv
except ImportError:
    cv = None

from cloth_track import ClothWalk


@unittest.skipIf(cv is None, "requires optional OpenCV tracking")
class ClothLocalTests(unittest.TestCase):
    def setUp(self):
        cv.setNumThreads(1)
        cv.setRNGSeed(1031)
        self.rng = np.random.default_rng(775)
        self.frame = np.full((280, 400), 220, np.uint8)
        self.cloth = np.array([[95., 56.], [290., 56.], [290., 224.], [95., 224.]])
        self.badge = np.array([[160., 120.], [211., 120.], [211., 141.], [160., 141.]])
        self.options = {"min_inliers": 6, "fb_max_error": 1.5}
        for x, y in self.rng.uniform([107, 67], [279, 213], (160, 2)).round().astype(int):
            cv.ellipse(self.frame, (x, y), (2, 1), 25, 0, 360, 187, -1, cv.LINE_AA)

    def test_transform_follows_reference_through_nonlinear_turn(self):
        walk = ClothWalk(cv, self.frame, self.cloth, self.badge, [], self.options)
        errors = []
        truths = []
        for n in range(21):
            t = n / 20
            p = np.sin(np.pi*t)**2
            affine = np.array([[1-.17*p, .018*p, 8*t+32*p],
                              [-.028*p, 1+.024*p, 4*t-5*p]])
            frame = cv.warpAffine(self.frame, affine, (400,280), flags=cv.INTER_LINEAR, borderValue=220)
            true = self.badge @ affine[:, :2].T + affine[:, 2]
            # The moving high-contrast strip is outside the fabric-selection mask.
            frame[10:27, 22+n*3:104+n*3] = 80
            truths.append(true)
            if n == 0:
                continue
            result = walk.step(frame, [])
            self.assertIsNotNone(result, f"lost frame {n}")
            errors.extend(np.linalg.norm(result-true, axis=1))
        baseline = [np.linalg.norm(q-((1-n/20)*truths[0]+n/20*truths[-1]), axis=1)
                    for n,q in enumerate(truths)]
        self.assertLess(float(np.percentile(errors, 95)), 3.)
        self.assertLess(max(errors), 6.)
        self.assertGreater(float(np.max(baseline)), 8.)

    def test_cli_plan_preserves_hidden_gaps_without_rendering(self):
        from PIL import Image
        script = Path(__file__).resolve().parents[1] / "avatar_logo.py"
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            video = d / "fictional.mp4"
            logo = d / "fictional.png"
            track = d / "track.json"
            plan = d / "plan.json"
            Image.new("RGBA", (30,12), (190,0,20,255)).save(logo)
            sp.run(["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","gray","-s","800x560","-r","24",
                    "-i","-","-c:v","libx264","-crf","10","-pix_fmt","yuv420p",str(video)],
                   input=b"".join(np.pad(self.frame, ((140,140),(200,200)),
                                          mode="constant", constant_values=220).tobytes()
                                  for _ in range(11)), check=True)
            keys = [{"frame":n,"quad":(self.badge+[200,140]).tolist(),
                     "cloth_quad":(self.cloth+[200,140]).tolist()} for n in (0,5,10)]
            track.write_text(json.dumps({"width":800,"height":560,"keyframes":keys,
                                         "hidden_intervals":[[4,6]],
                                         "tracking":{"method":"cloth_lk","failure":"error"}}))
            run = sp.run([sys.executable,str(script),"plan",str(video),str(logo),str(track),str(plan)],
                         capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stderr)
            result = json.loads(plan.read_text())
            self.assertEqual(result["counts"],{"anchor":2,"hidden":3,"tracked":6})
            self.assertEqual(result["frames"][0]["quad"],keys[0]["quad"])
            self.assertTrue(all(result["frames"][i]["quad"] is None for i in range(4,7)))
            self.assertEqual(len(list(d.glob("*.mp4"))),1)

    def test_low_texture_and_occluded_frames_fail_closed(self):
        blank = np.full_like(self.frame, 225)
        walk = ClothWalk(cv, blank, self.cloth, self.badge, [], self.options)
        self.assertIsNone(walk.step(blank, []))
        walk = ClothWalk(cv, self.frame, self.cloth, self.badge, [], self.options)
        self.assertIsNone(walk.step(self.frame, [self.cloth]))


if __name__ == "__main__":
    unittest.main()
