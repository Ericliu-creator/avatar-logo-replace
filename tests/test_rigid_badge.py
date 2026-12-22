import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

import avatar_logo as al
from rigid_badge import BadgeTrack


SIZE=(192,112)
SOURCE="#643745"
EDGE="#592833"
BRAND="#cc161d"


def art():
    m=Image.new("RGBA",(84,34),BRAND)
    d=ImageDraw.Draw(m)
    d.rectangle((36,7,43,27),fill="#f8f7f3")
    return m


def shape(frame, n, state, distractor=False):
    c=44+3*n
    d=ImageDraw.Draw(frame)
    # Fake jacket with a diagonal reference seam, independent of the colored badge.
    d.line((c-33,31,c-17,72),fill="#b7b8ba",width=2)
    if state=="front":
        w=max(15,36-2*n)
        points=[(c-w//2,43),(c+w//2,46),(c+w//2-2,63),(c-w//2-2,60)]
        d.polygon(points, fill=SOURCE)
        d.line((c-5,49,c-1,54,c-5,57),fill="#e5dcd9",width=2)
    elif state=="edge":
        d.polygon([(c-1,43),(c+5,43),(c+3,62),(c-3,62)],fill=EDGE)
    if distractor:
        d.rectangle((c+27,44,c+44,61),fill=SOURCE)
    return c


def config(**kwargs):
    c={"source_color":SOURCE,"edge_source_color":EDGE,"edge_color":"#98171e","color_tolerance":20,
       "anchors":[{"frame":0,"state":"front","roi":[16,34,62,38]},
                  {"frame":7,"state":"front","roi":[34,34,62,38]},
                  {"frame":8,"state":"edge","roi":[59,34,24,38]},
                  {"frame":10,"state":"hidden"},
                  {"frame":12,"state":"front","roi":[55,34,62,38]},
                  {"frame":15,"state":"front","roi":[65,34,62,38]}]}
    c.update(kwargs)
    return c


class BadgeUnit(unittest.TestCase):
    def test_moving_front_and_edge_painted_hidden_unchanged(self):
        badge=BadgeTrack(config(),SIZE,16,art().convert("RGBa"))
        for n in range(16):
            state="front" if n<8 or n>=12 else "edge" if n<10 else "hidden"
            im=Image.new("RGB",SIZE,"#e9eaec")
            c=shape(im,n,state)
            old=np.array(im)
            out=badge.apply(im,n,[],al.project)
            arr=np.asarray(im)
            if state=="hidden":
                self.assertEqual(out["status"],"hidden")
                self.assertTrue(np.array_equal(arr,old))
                continue
            self.assertEqual(out["status"],"badge_"+state)
            self.assertLess(abs(np.mean(np.asarray(out["quad"])[:,0])-c),4)
            selected=np.any(arr!=old,axis=2)
            self.assertTrue(selected.any())
            self.assertTrue(np.array_equal(arr[~selected],old[~selected]))
            # No white letters can be produced on the edge-only segment.
            if state=="edge":
                self.assertLess(arr[selected,1].max(),100)
        self.assertEqual(badge.apply(im,16,[],al.project)["status"],"outside_anchors")

    def test_two_objects_and_partial_roi_skip(self):
        cfg=config(anchors=[{"frame":0,"state":"front","roi":[17,33,78,42]}])
        badge=BadgeTrack(cfg,SIZE,1,art().convert("RGBa"))
        im=Image.new("RGB",SIZE,"#e9eaec");shape(im,0,"front",distractor=True)
        base=im.tobytes()
        self.assertEqual(badge.apply(im,0,[],al.project)["status"],"badge_ambiguous")
        self.assertEqual(im.tobytes(),base)
        cfg=config(anchors=[{"frame":0,"state":"front","roi":[42,33,36,42]}])
        badge=BadgeTrack(cfg,SIZE,1,art().convert("RGBa"))
        self.assertEqual(badge.apply(im,0,[],al.project)["status"],"badge_not_found")
        self.assertEqual(im.tobytes(),base)

    def test_anchors_do_not_cross_visibility(self):
        b=BadgeTrack(config(max_anchor_gap=2,anchors=[
            {"frame":2,"state":"front","roi":[1,2,30,40]},
            {"frame":10,"state":"hidden"},
            {"frame":12,"state":"front","roi":[60,40,60,60]},
            {"frame":15,"state":"front","roi":[65,42,65,63]}
        ]),SIZE,20,art().convert("RGBa"))
        self.assertEqual(b.at(0)[0],"outside_anchors")
        self.assertEqual(b.at(3)[1],[1,2,30,40])
        self.assertEqual(b.at(5)[0],"badge_anchor_gap")
        self.assertEqual(b.at(10)[0],"hidden")
        self.assertEqual(b.at(11)[0],"hidden")
        self.assertEqual(b.at(13)[1],[62,41,62,61])
        self.assertEqual(b.at(16)[0],"outside_anchors")

    def test_explicit_foreground_is_untouched(self):
        b=BadgeTrack(config(anchors=[{"frame":0,"state":"front","roi":[16,34,62,38]}]),SIZE,1,art().convert("RGBa"))
        im=Image.new("RGB",SIZE,"#e9eaec");shape(im,0,"front");old=np.array(im)
        q=np.array([(31.,41.),(54.,41.),(54.,65.),(31.,65.)])
        out=b.apply(im,0,[q],al.project)
        self.assertEqual(out["status"],"badge_front")
        self.assertTrue(np.array_equal(np.asarray(im)[45:60,35:50],old[45:60,35:50]))
        self.assertNotEqual(im.tobytes(),old.tobytes())

    def test_invalid_or_untimed_guidance(self):
        for bad in [config(source_color="garbage"),config(max_anchor_gap=True),
                    config(anchors=[{"frame":0,"state":"hidden","roi":[1,1,20,20]}]),
                    config(anchors=[{"frame":0,"state":"front","roi":[-2,1,20,20]}])]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                BadgeTrack(bad,SIZE,16,art().convert("RGBa"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"ffmpeg required")
class BadgeCli(unittest.TestCase):
    def test_rotating_cfr_and_vfr_audio(self):
        for variable in (False,True):
            with self.subTest(variable=variable), tempfile.TemporaryDirectory() as p:
                p=Path(p);source=p/"in.mp4";output=p/"out.mp4";report=p/"track-report.json"
                logo=p/"mark.png";art().save(logo)
                (p/"track.json").write_text(json.dumps({"width":SIZE[0],"height":SIZE[1],
                                                        "rigid_badge":config()}),encoding="utf-8")
                data=[]
                for i in range(16):
                    im=Image.new("RGB",SIZE,"#e9eaec")
                    shape(im,i,"front" if i<8 or i>11 else "edge" if i<10 else "hidden")
                    data.append(im.tobytes())
                fix=[] if not variable else al.exact_timing_flags((
                    [i*500+(i>=6)*125 for i in range(16)],al.Fraction(1,12000),16*500+125))
                args=["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","rgb24","-video_size","192x112",
                      "-framerate","24","-i","-","-f","lavfi","-i","sine=frequency=440:sample_rate=44100:duration=0.7",
                      "-map","0:v","-map","1:a","-c:a","aac","-c:v","libx264","-crf","10","-pix_fmt","yuv420p"]
                subprocess.run(args+fix+[str(source)],input=b"".join(data),check=True)
                if variable:
                    with self.assertRaisesRegex(ValueError,"Variable frame rate"):
                        al.inspect(source)
                r=subprocess.run([sys.executable,str(Path(al.__file__)),"render",str(source),str(logo),str(p/"track.json"),
                                  str(output),"--report",str(report)],capture_output=True,text=True)
                self.assertEqual(r.returncode,0,r.stderr)
                self.assertEqual(al.inspect(source,exact_timeline=True)[4],al.inspect(output,exact_timeline=True)[4])
                self.assertEqual(al.exact_audio_packets(source),al.exact_audio_packets(output))
                self.assertTrue(al.exact_audio_packets(output))
                states=[v["status"] for v in json.loads(report.read_text())["frames"]]
                self.assertEqual(states, ["badge_front"]*8+["badge_edge"]*2+["hidden"]*2+["badge_front"]*4)


if __name__=="__main__":
    unittest.main()
