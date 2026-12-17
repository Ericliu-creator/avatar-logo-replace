"""Black-box regression tests for avatar_logo.py v0.2.

Run with OpenCV, NumPy and ffmpeg available:
    python regress.py /path/to/avatar_logo.py /new/temp/directory
Do not relax thresholds to account for a reproducible tracking or masking bug.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import cv2
import numpy as np
from fixture import COUNT, W, H, generate, dump

def require(condition, message):
    if not condition:
        raise AssertionError(message)

def jsonread(path):
    return json.loads(path.read_text(encoding="utf-8"))

def raw_frames(path):
    p=subprocess.run(["ffmpeg","-v","error","-i",str(path),"-threads","1",
                      "-f","rawvideo","-pix_fmt","bgr24","-"],check=True,capture_output=True)
    return np.frombuffer(p.stdout,np.uint8).reshape(-1,H,W,3)

def audio_hash(path):
    p=subprocess.run(["ffmpeg","-v","error","-i",str(path),"-map","0:a:0",
                      "-c","copy","-f","adts","-"],check=True,capture_output=True)
    require(len(p.stdout)>1000,"audio unexpectedly missing")
    return hashlib.sha256(p.stdout).hexdigest()

def region(points, *, erode=0, dilate=0):
    m=np.zeros((H,W),np.uint8)
    cv2.fillPoly(m,[np.rint(points).astype(np.int32)],1)
    if erode: m=cv2.erode(m,np.ones((2*erode+1,2*erode+1),np.uint8))
    if dilate: m=cv2.dilate(m,np.ones((2*dilate+1,2*dilate+1),np.uint8))
    return m!=0

def raster_diff(a,b):
    return np.mean(np.abs(a.astype(np.float32)-b.astype(np.float32)), axis=-1)

class Suite:
    def __init__(self, engine, destination):
        self.engine=engine.resolve()
        self.d=destination.resolve()
        generate(self.d)
        self.truth=jsonread(self.d/"truth.json")
        self.log={}

    def render(self, source, track, label, *, expected_failure_at=None):
        out=self.d/f"{label}.mp4"; report=self.d/f"{label}.json"
        cmd=[sys.executable,str(self.engine),"render",str(self.d/f"{source}.mp4"),
             str(self.d/"fictional_mark.png"),str(self.d/f"{track}.json"),str(out),
             "--report",str(report)]
        result=subprocess.run(cmd,text=True,capture_output=True,timeout=120)
        self.log[label]={"code":result.returncode,"stdout":result.stdout,
                         "stderr":result.stderr}
        if expected_failure_at is not None:
            require(result.returncode!=0,f"{label}: supposed to fail closed")
            require(f"Tracking failed on frame(s) {expected_failure_at}" in result.stderr,
                    f"{label}: failed for an unexpected reason: {result.stderr}")
            require(not out.exists(),f"{label}: partial output incorrectly returned")
            require(not report.exists(),f"{label}: successful report on failed render")
            return None,None
        require(result.returncode==0, f"{label}: {result.stderr or result.stdout}")
        require(out.exists() and report.exists(), f"{label}: missing video/report")
        return out, jsonread(report)["frames"]

    def error_summary(self,name,frames):
        require(len(frames)==COUNT,f"{name} frame count mismatch")
        require([r["frame"] for r in frames]==list(range(COUNT)),f"{name} report order")
        truth=np.asarray(self.truth["corners"],np.float64)
        got=np.asarray([r["quad"] for r in frames],np.float64)
        error=np.linalg.norm(got-truth,axis=-1)
        summary={"mean_px":round(float(error.mean()),3),
                 "p95_px":round(float(np.quantile(error,0.95)),3),
                 "max_px":round(float(error.max()),3)}
        self.log[name]["placement_error"]=summary
        return summary

    def run(self):
        manual,lin=self.render("cloth","manual","result_manual")
        s=self.error_summary("result_manual",lin)
        require(s["mean_px"]>17, f"fixture failed to expose v0.1 drift {s}")
        require(all(i["status"] in ("manual","anchor") for i in lin),"manual mode changed")
        require(np.allclose([i["quad"] for i in lin],lin[0]["quad"],atol=1e-6),
                "v0.1 compatibility: identical endpoints should remain stationary")

        auto,tracked=self.render("cloth","tracked","result_tracked")
        s=self.error_summary("result_tracked",tracked)
        require(s["mean_px"] <= 2.25 and s["p95_px"] <= 4, f"tracking drift {s}")
        require(sum(i["status"]=="tracked" for i in tracked)>=COUNT-2,
                "cool clip expected all intermediate frames tracked")
        a=raw_frames(self.d/"cloth.mp4"); b=raw_frames(auto)
        require(a.shape==b.shape==(COUNT,H,W,3),"video format or count changed")
        require(audio_hash(self.d/"cloth.mp4")==audio_hash(auto),"audio packets changed")
        d=raster_diff(a,b)
        outside=[]; inside=[]
        for i,q in enumerate(self.truth["corners"]):
            outside.append(float(d[i][~region(q,dilate=10)].mean()))
            inside.append(float(d[i][region(q,erode=9)].mean()))
        self.log["result_tracked"]["raster_mae"]={"outside_max_over_frames":max(outside),
                                                 "inside_min_over_frames":min(inside)}
        require(max(outside)<3.1 and min(inside)>18,
                f"expected active and localized overlay; outside={max(outside):.3f}, "
                f"inside={min(inside):.3f}")

        masked,tracked_hand=self.render("hand","masked","result_masked")
        hs=self.error_summary("result_masked",tracked_hand)
        require(hs["mean_px"]<=3.2 and hs["p95_px"]<=6, f"drift around hand {hs}")
        # Ground-truth manual anchors decouple the counterfactual from any
        # unmasked tracker failure: it asks only what painting over a hand looks like.
        no_mask=jsonread(self.d/"manual.json")
        no_mask["keyframes"]=[{"frame":n,"quad":q} for n,q in enumerate(self.truth["corners"])]
        dump(self.d/"unmasked_counterfactual.json",no_mask)
        counter,_=self.render("hand","unmasked_counterfactual","result_counter")
        hand_src=raw_frames(self.d/"hand.mp4")
        d_ok=raster_diff(hand_src,raw_frames(masked)); d_bad=raster_diff(hand_src,raw_frames(counter))
        good=[]; bad=[]
        for k in self.truth["hand"]:
            n=k["frame"]
            core=region(k["polygon"],erode=8)&region(self.truth["corners"][n],erode=8)
            if core.sum()>=100:
                good.extend(d_ok[n][core]); bad.extend(d_bad[n][core])
        require(len(good)>500,"fixture failed to create substantial hand/mark overlap")
        gm,bm=float(np.mean(good)),float(np.mean(bad))
        self.log["result_masked"]["hand_mae"]={"masked_mean":round(gm,3),
             "unmasked_mean":round(bm,3),"sampled_pixels":len(good)}
        require(gm<5 and bm>22 and gm<bm*0.22,
                f"foreground must stay in front: masked {gm:.3f}, unmasked {bm:.3f}")

        # Limit cumulative drift even with successful feature matches.
        limited = jsonread(self.d/"tracked.json")
        limited["tracking"].update({"max_anchor_gap": 6, "failure": "hide"})
        dump(self.d/"bounded.json", limited)
        _, bounded = self.render("cloth", "bounded", "result_bounded")
        anchors = [k["frame"] for k in limited["keyframes"]]
        for row in bounded:
            far = min(abs(row["frame"] - a) for a in anchors) > 6
            require((row["status"] == "tracking_failed") == far,
                    f"anchor-distance guard mismatch at {row['frame']}")
            if far:
                require(row["quad"] is None, "unsafe extrapolation leaked a quad")

        # Whole-hand case: deleting the badge interval is a safer visible result
        # than trying to infer a pose from a completely hidden garment.
        hidden,hr=self.render("whole_hand","hidden","result_hidden")
        require([row["frame"] for row in hr if row["status"]=="hidden"]==list(range(33,38)),
                "hide interval mismatch")
        require(all(row["quad"] is None for row in hr[33:38]),"hidden track leaked a quad")
        dh=raster_diff(raw_frames(self.d/"whole_hand.mp4"),raw_frames(hidden))
        for i in range(33,38):
            require(float(dh[i].mean())<3.1,"hidden frame painted unexpectedly")
        for i in (32,38):
            require(float(dh[i][region(self.truth["corners"][i],erode=9)].mean())>14,
                    "hidden leak into adjacent visible frame")

        self.render("no_features","failure_error","result_flat_error",expected_failure_at=1)
        self.render("cut","failure_error","result_cut_error",expected_failure_at=14)
        hide,fr=self.render("no_features","failure_hide","result_flat_hide")
        require(len(fr)==12,"tracking failure policy shortened timeline")
        require(all(x["quad"] is None and x["status"]=="tracking_failed" for x in fr[1:]),
                "featureless frames hid failure information")
        blank=raw_frames(self.d/"no_features.mp4")
        require(float(raster_diff(blank,raw_frames(hide))[1:].mean())<3.1,
                "failed frames may not be visibly modified")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine",type=Path);parser.add_argument("output",type=Path)
    ns=parser.parse_args()
    suite=Suite(ns.engine,ns.output)
    try:
        suite.run()
    finally:
        dump(ns.output/"regression.json",suite.log)
        for key,value in suite.log.items():
            print(key,{k:v for k,v in value.items() if k not in ("stdout","stderr")})

