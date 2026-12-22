#!/usr/bin/env python3
"""Local replacement of garbled clothing marks using a supplied master PNG."""
import argparse
from bisect import bisect_right
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

if __name__ == "__main__":
    # Avoid launching a BLAS worker pool per tiny, 8x8 perspective solve.
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"

import numpy as np
from PIL import Image, ImageDraw, ImageOps

VERSION = "0.2.3"
VIDEO_TYPES = (".mp4", ".mov")
IMAGE_TYPES = (".jpg", ".jpeg", ".png")
FF = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-xerror", "-filter_threads", "2", "-threads", "2"]
MOV = ["-protocol_whitelist", "file,pipe", "-f", "mov", "-i"]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read_png(file, *, logo=False):
    with Image.open(file, formats=["PNG"]) as src:
        check(not getattr(src, "is_animated", False), "Expected a single PNG, not APNG")
        if logo:
            check(src.mode == "RGBA", "Use a master PNG with an RGBA channel")
            check(src.getchannel("A").getextrema()[1] > 0, "Logo is completely transparent")
        return src.convert("RGBA")


def read_image(file):
    with Image.open(file, formats=["PNG", "JPEG"]) as src:
        check(not getattr(src, "is_animated", False), "Animated images are not supported")
        return ImageOps.exif_transpose(src).convert("RGBA")


def artwork(logo, patch, directory):
    mark = read_png(logo, logo=True)
    if patch is None:
        return mark
    check(isinstance(patch, str), "patch must be #RRGGBB or a local PNG filename")
    if re.fullmatch(r"#[0-9a-fA-F]{6}", patch):
        mat = Image.new("RGBA", mark.size, patch)
    else:
        # A track cannot select arbitrary files from outside its own directory.
        file = (directory / patch).resolve()
        check(not Path(patch).is_absolute() and file.is_relative_to(directory.resolve())
              and file.suffix.lower() == ".png", "Patch must be a relative PNG inside the track directory")
        mat = read_png(file).resize(mark.size, Image.Resampling.LANCZOS)
    return Image.alpha_composite(mat, mark)


def validate_quad(q, size):
    check(q.shape == (4, 2) and np.isfinite(q).all(), "Expected four finite [x,y] pairs")
    check((q >= 0).all() and (q <= size).all(), f"Quad exceeds {size[0]}x{size[1]} canvas")
    edges = np.roll(q, -1, axis=0) - q
    x, y = edges.T
    crosses = x * np.roll(y, -1) - y * np.roll(x, -1)
    check((crosses > 1e-4).all(), "Quad must be convex, clockwise: TL, TR, BR, BL")


def integer_frame(n, count, label):
    check(type(n) is int and 0 <= n < count, f"{label} must be an integer in [0,{count-1}]")
    return n


def interval(item, count, label):
    check(isinstance(item, (tuple, list)) and len(item) == 2, f"{label} needs [start,end]")
    a, b = [integer_frame(x, count, label) for x in item]
    check(a <= b, f"{label} start must not exceed end")
    return a, b


def polygon_points(points, size):
    q = np.asarray(points)
    check(q.ndim == 2 and 3 <= q.shape[0] <= 128 and q.shape[1] == 2
          and q.dtype.kind in "iuf", "Occlusion polygon needs 3–128 numeric [x,y] points")
    q = q.astype(float)
    check(np.isfinite(q).all() and (q >= 0).all() and (q <= size).all(),
          "Occlusion polygon exceeds canvas bounds")
    nxt = np.roll(q, -1, axis=0)
    check(abs(np.sum(q[:, 0]*nxt[:, 1]-q[:, 1]*nxt[:, 0])) >= 1, "Occlusion polygon has no area")
    return q


class Occlusion:
    def __init__(self, data, size, count):
        check(isinstance(data, dict), "Each occlusion must be an object")
        self.a, self.b = interval([data.get("start"), data.get("end")], count, "Occlusion interval")
        self.ids, self.shapes, self.size = [], [], size
        keys = data.get("keyframes")
        check(isinstance(keys, list) and keys, "Occlusion needs keyframes")
        for k in keys:
            check(isinstance(k, dict), "Each occlusion keyframe needs frame and polygon")
            n = integer_frame(k.get("frame"), count, "Occlusion keyframe")
            q = polygon_points(k.get("polygon"), size)
            check(self.a <= n <= self.b and (not self.ids or n > self.ids[-1]),
                  "Occlusion keyframes must be ordered within their interval")
            check(not self.shapes or len(q) == len(self.shapes[0]),
                  "Occlusion polygon keyframes must have equal vertex counts")
            self.ids.append(n)
            self.shapes.append(q)

    def at(self, n):
        if not self.a <= n <= self.b:
            return None
        i = bisect_right(self.ids, n)
        if i == 0:
            return self.shapes[0]
        if i == len(self.ids):
            return self.shapes[-1]
        t = (n-self.ids[i-1])/(self.ids[i]-self.ids[i-1])
        return polygon_points((1-t)*self.shapes[i-1] + t*self.shapes[i], self.size)


def read_tracking(obj):
    if obj is None:
        return None
    check(isinstance(obj, dict) and obj.get("method") == "lk", 'tracking.method must be "lk"')
    known = {"method", "region_padding", "min_inliers", "fb_max_error", "failure", "max_anchor_gap"}
    check(set(obj).issubset(known), f"Unknown tracking setting(s): {', '.join(sorted(set(obj)-known))}")
    o = {"region_padding":0.45, "min_inliers":6, "fb_max_error":1.5, "failure":"error", **obj}
    for k, lo, hi in [("region_padding", 0.05, 1.5), ("fb_max_error", .25, 4.0)]:
        value = o[k]
        check(type(value) in (int, float) and lo <= value <= hi,
              f"tracking.{k} must be a number between {lo} and {hi}")
    check(type(o["min_inliers"]) is int and 4 <= o["min_inliers"] <= 48,
          "tracking.min_inliers must be an integer between 4 and 48")
    check(o["failure"] in ("error","hide"), 'tracking.failure must be "error" or "hide"')
    gap = o.get("max_anchor_gap")
    check(gap is None or (type(gap) is int and gap >= 1),
          "tracking.max_anchor_gap must be a positive integer or null")
    return o


def compressed_ranges(frames):
    spans = []
    for n in frames:
        if spans and n == spans[-1][-1]+1:
            spans[-1][-1] = n
        else:
            spans.append([n,n])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a,b in spans)


def record(n, status, q=None):
    return {"frame":n, "status":status,
            "quad":None if q is None else np.round(q, 4).tolist()}


def track_step(cv, before, after, q, opt, masks_before, masks_after):
    """Estimate a bounded local affine step, failing specifically on weak evidence."""
    h, w = before.shape
    bounds = q.max(0)-q.min(0)
    if min(bounds) < 6:
        return None
    # A padded version of the user-marked quad, rather than the full torso/background.
    center = q.mean(0)
    roi = ((q-center)*(1+2*opt["region_padding"]) + center).round().astype("int32")
    mask0 = np.zeros((h,w), np.uint8)
    cv.fillConvexPoly(mask0, roi, 255)
    for poly in masks_before:
        cv.fillPoly(mask0, [poly.round().astype("int32")], 0)
    points = cv.goodFeaturesToTrack(before, maxCorners=100, qualityLevel=.012,
                                    minDistance=3, mask=mask0, blockSize=5)
    target_n = opt["min_inliers"]
    if points is None or len(points) < target_n:
        return None
    cfg = dict(winSize=(21,21), maxLevel=3,
               criteria=(cv.TERM_CRITERIA_EPS|cv.TERM_CRITERIA_COUNT, 24, .01))
    p1, good1, err = cv.calcOpticalFlowPyrLK(before, after, points, None, **cfg)
    if p1 is None:
        return None
    p0, good0, _ = cv.calcOpticalFlowPyrLK(after, before, p1, None, **cfg)
    if p0 is None:
        return None
    good = (good0[:,0] != 0) & (good1[:,0] != 0) & (err[:,0] < 26)
    good &= np.linalg.norm((p0-points)[:,0,:], axis=1) <= opt["fb_max_error"]
    target = p1[:,0,:]
    good &= np.isfinite(target).all(axis=1)
    good &= ((target >= 1) & (target <= (w-2,h-2))).all(axis=1)
    if masks_after:
        mask1 = np.full((h,w),255,np.uint8)
        for poly in masks_after:
            cv.fillPoly(mask1,[poly.round().astype("int32")],0)
        idx = np.flatnonzero(good)
        xy = target[idx].round().astype(int)
        good[idx] &= mask1[xy[:,1],xy[:,0]] > 0
    a, b = points[:,0,:][good], target[good]
    if len(a) < max(target_n, math.ceil(.32*len(points))):
        return None
    affine, inlier = cv.estimateAffine2D(a,b,method=cv.RANSAC,ransacReprojThreshold=1.6,
                                        maxIters=2000,confidence=.995,refineIters=10)
    if affine is None or inlier is None or not np.isfinite(affine).all():
        return None
    mask = inlier[:,0] != 0
    n = int(mask.sum())
    if n < max(target_n, math.ceil(.60*len(a))):
        return None
    samples = a[mask]
    if (np.ptp(samples,axis=0) < np.maximum(6.,bounds*.20)).any():
        return None
    if cv.contourArea(cv.convexHull(samples)) < max(13.,.027*np.prod(bounds)):
        return None
    basis, move = affine[:,:2], affine[:,2]
    if np.linalg.det(basis) <= 0:
        return None
    singular = np.linalg.svd(basis, compute_uv=False)
    if (singular < .72).any() or (singular > 1.38).any() or basis[0,0] < .65:
        return None
    out = q @ basis.T + move
    if np.linalg.norm(out.mean(0)-center) > max(12.,.72*np.linalg.norm(bounds)):
        return None
    try:
        validate_quad(out,(w,h))
    except ValueError:
        return None
    return out


def motion_plan(src, track, count, temp_dir):
    """Bidirectional short-shot tracking; user keyframes always reset the estimate."""
    try:
        import cv2 as cv
    except ImportError:
        raise ValueError("Install optional tracking: pip install -r requirements-tracking.txt") from None
    cv.setNumThreads(2)
    cv.setRNGSeed(1031)
    w,h = track.size
    # Track 960px max proxy; never re-encode using this proxy.
    ratio = min(1.,960/max(w,h))
    psize = max(1,round(w*ratio)), max(1,round(h*ratio))
    scale = np.array(psize)/[w,h]
    check(psize[0] >= 32 and psize[1] >= 32, "Tracking requires minimum 32px dimensions")
    proxy = temp_dir/"grayscale.bin"
    run(FF + MOV + [str(src),"-map","0:v:0","-vsync","0","-vf",
                    f"scale={psize[0]}:{psize[1]}:flags=area,format=gray",
                    "-threads","2","-f","rawvideo","-n",str(proxy)])
    check(proxy.stat().st_size == count*psize[0]*psize[1], "Tracking proxy frame count mismatch")
    frames = np.memmap(proxy,mode="r",dtype=np.uint8,shape=(count,psize[1],psize[0]))
    exact = dict(zip(track.ids,track.quads))
    plan = [None]*count

    def walk(start, stop, sign):
        q = exact[start]*scale
        result = {}
        prior = start
        old_masks = [poly*scale for poly in track.foreground(start)]
        for n in range(start+sign,stop,sign):
            masks = [poly*scale for poly in track.foreground(n)]
            q = track_step(cv,frames[prior],frames[n],q,track.tracking,old_masks,masks)
            if q is None:
                break  # Never propagate through a lost frame; other anchor can reacquire.
            result[n] = q
            prior,old_masks = n,masks
        return result

    def take(n, *entries):
        if track.hidden(n):
            return record(n, "hidden")
        if n in exact:
            return record(n, "anchor", exact[n])
        entries = [(v,d) for v,d in entries if v is not None]
        if not entries:
            return record(n, "tracking_failed")
        gap = track.tracking.get("max_anchor_gap")
        if gap is not None and min(distance for _, distance in entries) > gap:
            return record(n, "tracking_failed")
        if len(entries) == 1:
            q = entries[0][0]
        else:
            (a,d1),(b,d2) = entries
            diagonal = np.linalg.norm(np.ptp((a+b)/2,axis=0))
            if np.max(np.linalg.norm(a-b,axis=1)) > max(3.5, .21*diagonal):
                return record(n, "tracking_failed")
            q = (a*d2+b*d1)/(d1+d2)
        q = q/scale
        try:
            validate_quad(q,track.size)
        except ValueError:
            return record(n, "tracking_failed")
        return record(n, "tracked", q)

    left,right = track.ids[0],track.ids[-1]
    a = walk(left,-1,-1)
    for n in range(left):
        plan[n] = take(n, (a.get(n),left-n))
    b = walk(right,count,1)
    for n in range(right+1,count):
        plan[n] = take(n, (b.get(n),n-right))
    for l,r in zip(track.ids,track.ids[1:]):
        a,b = walk(l,r,1),walk(r,l,-1)
        for n in range(l+1,r):
            plan[n] = take(n, (a.get(n),n-l), (b.get(n),r-n))
    for n in exact:
        plan[n] = take(n)
    del frames
    fails = [p["frame"] for p in plan if p["status"] == "tracking_failed"]
    if fails:
        summary = ("Tracking failed on frame(s) "
                   + compressed_ranges(fails)
                   + ". Add keyframes around movement/cuts or set explicit hidden_intervals.")
        if track.tracking["failure"] == "error":
            raise ValueError(summary)
        print(summary + " No overlay rendered on those frames.",file=sys.stderr)
    return plan


class Track:
    def __init__(self, file, logo, size, count, data=None):
        if data is None:
            data = json.loads(file.read_text(encoding="utf-8-sig"))
        check(isinstance(data, dict), "Expected a JSON object")
        check((data.get("width"), data.get("height")) == size,
              f"Track must match display size {size[0]}x{size[1]}")
        rigid = data.get("rigid_badge")
        self.rigid = None
        if rigid is not None:
            from rigid_badge import BadgeTrack
            check(data.get("tracking") is None and data.get("patch") is None and not data.get("keyframes"),
                  "rigid_badge is separate from legacy keyframes, tracking and patch")
            self.rigid = BadgeTrack(rigid, size, count, read_png(logo, logo=True).convert("RGBa"))
        keys = data.get("keyframes", [])
        check(isinstance(keys, list) and (keys or self.rigid is not None),
              "Expected nonempty keyframes list or rigid_badge anchors")
        self.ids, self.quads, self.size = [], [], size
        for key in keys:
            check(isinstance(key, dict), "Each keyframe needs frame and quad")
            n = key.get("frame")
            check(type(n) is int and 0 <= n < count, f"frame must be an integer in [0,{count-1}]")
            check(not self.ids or n > self.ids[-1], "Frames must be strictly increasing")
            q = np.asarray(key.get("quad"))
            check(q.dtype.kind in "iuf", "Quad coordinates must be numeric")
            q = q.astype(float)
            validate_quad(q, size)
            self.ids.append(n)
            self.quads.append(q)
        self.mark = artwork(logo, data.get("patch"), file.parent).convert("RGBa")
        self.tracking = read_tracking(data.get("tracking"))
        occ, hidden = data.get("occlusions",[]), data.get("hidden_intervals",[])
        check(isinstance(occ,list) and isinstance(hidden,list),
              "occlusions and hidden_intervals must be lists")
        self.occlusions = [Occlusion(x,size,count) for x in occ]
        self.hidden_spans = [interval(x,count,"Hidden interval") for x in hidden]

    def foreground(self,n):
        return [q for o in self.occlusions if (q := o.at(n)) is not None]

    def hidden(self,n):
        return any(a <= n <= b for a,b in self.hidden_spans)

    def manual_plan(self,n):
        return record(n,"hidden") if self.hidden(n) else record(n,"manual",self.at(n))

    def at(self, n):
        i = bisect_right(self.ids, n)
        if i == 0:
            return self.quads[0]
        if i == len(self.ids):
            return self.quads[-1]
        t = (n - self.ids[i-1]) / (self.ids[i] - self.ids[i-1])
        q = self.quads[i-1] * (1-t) + self.quads[i] * t
        validate_quad(q, self.size)  # endpoints can be valid even if the path folds
        return q


def minification_size(source_size, inverse, positions):
    """Prefilter only source axes that shrink throughout the projected quad."""
    a, b, c, d, e, f, g, h = inverse
    x, y = positions.T
    denom = g*x + h*y + 1
    # Leave unusual mappings alone rather than evaluating near a pole.
    if np.min(denom) <= 1e-8:
        return source_size
    u, v = (a*x+b*y+c)/denom, (d*x+e*y+f)/denom
    sx = np.min(np.hypot(a-g*u, b-h*u)/denom)
    sy = np.min(np.hypot(d-g*v, e-h*v)/denom)
    # Retain some headroom for the perspective pass. Use the least compressed
    # part of each axis so a receding edge does not blur the near side.
    return tuple(n if step <= 1.35 else max(1, math.ceil(n*1.35/step))
                 for n, step in zip(source_size, (sx, sy)))


def project(frame, mark, quad, foreground=()):
    """Mutate only the target crop. Coordinates describe pixel edges, not centres."""
    lo = np.floor(quad.min(axis=0)).astype(int)
    hi = np.ceil(quad.max(axis=0)).astype(int)
    # Supersample small patches, then decimate in premultiplied-alpha space.
    size = tuple(map(int, hi - lo))
    ss = 2 if max(size) <= 512 else 1
    w, h = mark.size
    mapped = (quad-lo)*ss
    A, b = [], []
    for (x, y), (u, v) in zip(mapped, [(0, 0), (w, 0), (w, h), (0, h)]):
        A.extend([[x, y, 1, 0, 0, 0, -u*x, -u*y], [0, 0, 0, x, y, 1, -v*x, -v*y]])
        b.extend([u, v])
    inverse = np.linalg.solve(A, b)
    # A bilinear perspective pass only samples a small source neighborhood;
    # even 2x output supersampling cannot undo aliasing after severe shrinkage.
    # Filter the premultiplied master before that pass, not the finished frame.
    samples = np.vstack((mapped, mapped.mean(axis=0)))
    filtered_size = minification_size((w, h), inverse, samples)
    if filtered_size != (w, h):
        mark = mark.resize(filtered_size, Image.Resampling.LANCZOS, reducing_gap=2.0)
        inverse[:3] *= filtered_size[0] / w
        inverse[3:6] *= filtered_size[1] / h
    decal = mark.transform(
        tuple(d*ss for d in size), Image.Transform.PERSPECTIVE, inverse,
        resample=Image.Resampling.BILINEAR)
    if ss != 1:
        decal = decal.resize(size, Image.Resampling.LANCZOS)
    decal = decal.convert("RGBA")
    if foreground:
        # Preserve original foreground entirely by zeroing replacement opacity under its mask.
        keep_out = Image.new("L",size)
        draw = ImageDraw.Draw(keep_out)
        for poly in foreground:
            draw.polygon([tuple(p-lo) for p in poly],fill=255)
        a = decal.getchannel("A")
        a.paste(0,mask=keep_out)
        decal.putalpha(a)
    if frame.mode == "RGBA":
        frame.alpha_composite(decal, dest=tuple(map(int, lo)))
    else:
        frame.paste(decal, tuple(map(int, lo)), decal.getchannel("A"))
    return frame


def run(args):
    result = sp.run(args, stdout=sp.PIPE, stderr=sp.PIPE)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip() or f"{args[0]} failed")
    return result.stdout


def probe(file, *opts):
    return json.loads(run(["ffprobe", "-v", "error", *opts, "-of", "json", *MOV, str(file)]))


def inspect(file, *, exact_timeline=False):
    info = probe(file, "-show_streams", "-show_format")
    vids = [s for s in info["streams"] if s["codec_type"] == "video"]
    check(len(vids) == 1 and not vids[0].get("disposition", {}).get("attached_pic"),
          "Input must contain one video track and no cover image")
    v = vids[0]
    check(not any(e.get("rotation", 0) for e in v.get("side_data_list", []))
          and not float(v.get("tags", {}).get("rotate", 0)), "Normalize rotated video first")
    check(v.get("sample_aspect_ratio", "1:1") in ("1:1", "N/A", "0:1"), "Use square pixels")
    check(v.get("color_transfer") not in ("smpte2084", "arib-std-b67"), "Convert HDR to SDR first")
    size = v["width"], v["height"]
    check(max(size) <= 8192 and all(n % 2 == 0 for n in size), "Use even dimensions up to 8192")
    fps = Fraction(v["avg_frame_rate"])
    check(0 < fps <= 240, "Unknown or unsupported frame rate")
    # Check actual timestamps, not just r_frame_rate: quietly losing VFR desynchronises speech.
    pts = probe(file, "-select_streams", "v:0", "-show_entries", "frame=best_effort_timestamp")["frames"]
    check(pts and all("best_effort_timestamp" in f for f in pts), "Missing frame timestamps")
    tb = Fraction(v["time_base"])
    first = int(pts[0]["best_effort_timestamp"])
    tol = min(0.2 / float(fps), max(float(tb)*1.1, 0.0001))
    offset = float(info["format"].get("start_time", 0)) - float(first*tb)
    if exact_timeline:
        ts = [int(f["best_effort_timestamp"]) for f in pts]
        end = v.get("duration_ts", 0)
        check(first == 0 and tb.numerator == 1 and tb.denominator <= 1000000,
              "Rigid badge mode requires video to start at PTS 0 in an integer MP4 time scale")
        check(type(end) is int and end > ts[-1] and all(b>a for a,b in zip(ts,ts[1:])),
              "Rigid badge mode requires strictly ordered video timestamps and known duration")
        return size, fps, len(pts), offset, (ts, tb, end)
    for i, f in enumerate(pts):
        t = float((int(f["best_effort_timestamp"])-first)*tb)
        check(abs(t - i/float(fps)) <= tol, f"Variable frame rate at frame {i}; use a CFR master")
    return size, fps, len(pts), offset


def exact_timing_flags(timeline):
    """Encode in source frame order, restoring exact MP4 PTS and durations."""
    pts, tb, end = timeline
    durations = [b-a for a,b in zip(pts,pts[1:]+[end])]
    def stepped(values, linear):
        a = [n-linear*i for i,n in enumerate(values)]
        return f"{a[0]}+N*{linear}" + "".join(
            f"{b-a:+d}*gte(N,{i})" for i,(a,b) in enumerate(zip(a,a[1:]),1) if a!=b)
    # Usually a single expression for CFR, one change event for each VFR interval.
    video_pts = stepped(pts, durations[0])
    video_duration = stepped(durations, 0)
    expr = f"setts=pts='{video_pts}':dts='{video_pts}':duration='{video_duration}':time_base={tb}"
    check(len(expr) < 48000, "Long VFR timestamp expression; split at shot boundaries and process shorter clips")
    return ["-bf","0","-fps_mode","passthrough","-enc_time_base:v",str(tb),
            "-bsf:v",expr,"-video_track_timescale",str(tb.denominator)]


def exact_audio_packets(file):
    """In rigid badge mode compare all packet checksums and audio timing."""
    packets = probe(file, "-select_streams", "a", "-show_packets", "-show_data_hash", "sha256",
                    "-show_entries", "packet=stream_index,data_hash,pts_time,dts_time,duration_time").get("packets", [])
    tracks={}
    for p in packets:
        tracks.setdefault(p["stream_index"],[]).append(tuple(p.get(k) for k in
                       ("data_hash","pts_time","dts_time","duration_time")))
    return [tracks[k] for k in sorted(tracks)]


def audio_check(file):
    """Hash every demuxed audio packet per track, without re-encoding or resampling."""
    packets = probe(file, "-select_streams", "a", "-show_packets", "-show_data_hash", "sha256",
                    "-show_entries", "packet=stream_index,data_hash,pts_time").get("packets", [])
    digests, starts = {}, {}
    for p in packets:
        i = p["stream_index"]
        digests.setdefault(i, hashlib.sha256()).update(p["data_hash"].encode())
        starts.setdefault(i, float(p["pts_time"]))
    return [(digests[i].digest(), starts[i]) for i in sorted(digests)]


def render_video(src, logo, track, out):
    obj = json.loads(track.read_text(encoding="utf-8-sig"))
    check(isinstance(obj,dict), "Expected a JSON object")
    rigid = obj.get("rigid_badge") is not None
    inspected = inspect(src,exact_timeline=rigid)
    size, fps, count, offset = inspected[:4]
    w, h = size
    path = Track(track,logo,size,count,obj)
    plan = ([] if rigid else motion_plan(src,path,count,out.parent) if path.tracking
            else [path.manual_plan(n) for n in range(count)])
    dec = FF + MOV + [str(src), "-map", "0:v:0", "-vsync", "0", "-threads", "2", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    resync = [] if rigid else ["-itsoffset", f"{offset:.9f}"]
    enc = FF + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{w}x{h}",
                "-framerate", str(fps), "-i", "-"] + resync + MOV + [
                str(src), "-map", "0:v:0", "-map", "1:a?", "-c:a", "copy", "-c:v", "libx264",
                "-threads", "2", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                "-map_metadata", "-1", "-map_chapters", "-1"] + (
                exact_timing_flags(inspected[4]) if rigid else []) + ["-n", str(out)]
    failed=[]
    with sp.Popen(dec, stdout=sp.PIPE) as reader:
        try:
            with sp.Popen(enc, stdin=sp.PIPE) as writer:
                try:
                    for n in range(count):
                        buf = reader.stdout.read(w*h*3)
                        check(len(buf) == w*h*3, f"Decode failed at frame {n}")
                        frame = Image.frombytes("RGB", size, buf)
                        if rigid:
                            r=path.rigid.apply(frame,n,path.foreground(n),project,hidden=path.hidden(n))
                            plan.append(r)
                            if r["status"] in ("badge_not_found","badge_ambiguous","badge_anchor_gap"):
                                failed.append(n)
                                check(path.rigid.failure != "error",
                                      f"Rigid badge: {r['status']} at frame {n}. Refine ROI or visibility anchors")
                        else:
                            q = plan[n]["quad"]
                            if q is not None:
                                project(frame,path.mark,np.asarray(q),path.foreground(n))
                        writer.stdin.write(frame.tobytes())
                    check(not reader.stdout.read(1), "Decoded more frames than expected")
                    writer.stdin.close()
                    check(writer.wait() == 0, "Encode failed; check libx264 and MP4 audio compatibility")
                finally:
                    if writer.poll() is None:
                        writer.kill()
            check(reader.wait() == 0, "FFmpeg decode failed")
        finally:
            if reader.poll() is None:
                reader.kill()
    if rigid:
        check(any(r["status"]=="badge_front" for r in plan),
              "No reliable front badge detected; use tighter color/ROI anchors")
        if failed:
            print("Rigid badge left the source unchanged on frame(s) " + compressed_ranges(failed)
                  + ". Inspect the report and refine anchors if needed.",file=sys.stderr)
        res = inspect(out,exact_timeline=True)
        check((res[0],res[2],res[4]) == (size,count,inspected[4]), "Output video timestamps or duration changed")
        a,b=exact_audio_packets(src),exact_audio_packets(out)
        check(a==b,"Original audio packets/timing changed; try an MP4 with compatible audio")
        print(f"{count} original frame timestamps verified; {len(a)} audio track(s) copied and checked")
    else:
        check(inspect(out)[:3] == (size, fps, count), "Output video timing mismatch")
        a, b = audio_check(src), audio_check(out)
        check(len(a) == len(b) and all(x == y and abs(s + offset - t) <= .002
                                      for (x, s), (y, t) in zip(a, b)),
              "Input audio could not be preserved exactly with its timing; try an MP4 with AAC")
        print(f"{count} frames @ {fps} fps; {len(a)} audio track(s) copied and checked")
    return plan


def extract(src, number, out):
    check(number >= 0, "Frame must be nonnegative")
    if src.suffix.lower() in IMAGE_TYPES:
        check(number == 0, "Only frame 0 exists for an image")
        read_image(src).save(out)
    else:
        run(FF + MOV + [str(src), "-map", "0:v:0", "-vf", f"select=eq(n\\,{number})",
                        "-frames:v", "1", "-n", str(out)])
        check(out.is_file(), "Frame not found")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=VERSION)
    cmds = p.add_subparsers(required=True, dest="cmd")
    render = cmds.add_parser("render", help="Replace a logo on an image or video (VFR in rigid badge mode)")
    frame = cmds.add_parser("frame", help="Extract a zero-based reference frame to PNG")
    for sub in (render, frame):
        sub.add_argument("input", type=Path)
        if sub is render:
            sub.add_argument("logo", type=Path)
            sub.add_argument("track", type=Path)
        else:
            sub.add_argument("number", type=int)
        sub.add_argument("output", type=Path)
    render.add_argument("--report", type=Path, help="Write per-frame status and quadrilateral JSON")
    args = p.parse_args()
    src, dst = args.input.absolute(), args.output.absolute()
    kind = src.suffix.lower()
    check(src.is_file() and kind in IMAGE_TYPES + VIDEO_TYPES, "Expected a local PNG/JPEG/MP4/MOV")
    ext = ".mp4" if args.cmd == "render" and kind in VIDEO_TYPES else ".png"
    check(dst.suffix.lower() == ext, f"Output must end in {ext}")
    check(not os.path.lexists(dst), f"Refusing to overwrite {dst}")
    dest_report = args.report.absolute() if args.cmd == "render" and args.report else None
    if dest_report:
        check(dest_report.suffix.lower() == ".json","Report must end in .json")
        check(not os.path.lexists(dest_report),f"Refusing to overwrite {dest_report}")
        check(dest_report.parent.is_dir(), "Report parent directory must exist")
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".logo-") as tmp:
        out = Path(tmp) / ("result" + ext)
        if args.cmd == "frame":
            extract(src, args.number, out)
        elif kind in IMAGE_TYPES:
            img = read_image(src)
            path = Track(args.track, args.logo, img.size, 1)
            check(path.tracking is None and path.rigid is None,"Tracking only applies to video; use manual frame 0")
            frames = [path.manual_plan(0)]
            q = frames[0]["quad"]
            if q is not None:
                project(img,path.mark,np.asarray(q),path.foreground(0))
            img.save(out)
        else:
            frames = render_video(src,args.logo,args.track,out)
        if dest_report:
            with tempfile.TemporaryDirectory(dir=dest_report.parent,prefix=".logo-report-") as repdir:
                rep = Path(repdir)/"report.json"
                rep.write_text(json.dumps({"version":VERSION,"frames":frames},indent=2)+"\n",encoding="utf-8")
                os.link(rep,dest_report)
        os.link(out, dst)  # publish atomically; never replace a file created during the render
    print(dst)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, OSError, ArithmeticError, KeyError, np.linalg.LinAlgError) as exc:
        sys.exit(f"avatar-logo: {exc}")
