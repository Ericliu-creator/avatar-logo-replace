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
from PIL import Image, ImageOps

VERSION = "0.1.0"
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


class Track:
    def __init__(self, file, logo, size, count):
        data = json.loads(file.read_text(encoding="utf-8-sig"))
        check(isinstance(data, dict), "Expected a JSON object")
        check((data.get("width"), data.get("height")) == size,
              f"Track must match display size {size[0]}x{size[1]}")
        keys = data.get("keyframes")
        check(isinstance(keys, list) and keys, "Expected nonempty keyframes list")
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


def project(frame, mark, quad):
    """Mutate only the target crop. Coordinates describe pixel edges, not centres."""
    lo = np.floor(quad.min(axis=0)).astype(int)
    hi = np.ceil(quad.max(axis=0)).astype(int)
    # Supersample small patches, then decimate in premultiplied-alpha space.
    size = tuple(map(int, hi - lo))
    ss = 2 if max(size) <= 512 else 1
    w, h = mark.size
    A, b = [], []
    for (x, y), (u, v) in zip((quad-lo)*ss, [(0, 0), (w, 0), (w, h), (0, h)]):
        A.extend([[x, y, 1, 0, 0, 0, -u*x, -u*y], [0, 0, 0, x, y, 1, -v*x, -v*y]])
        b.extend([u, v])
    inverse = np.linalg.solve(A, b)
    decal = mark.transform(
        tuple(d*ss for d in size), Image.Transform.PERSPECTIVE, inverse,
        resample=Image.Resampling.BILINEAR)
    if ss != 1:
        decal = decal.resize(size, Image.Resampling.LANCZOS)
    decal = decal.convert("RGBA")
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


def inspect(file):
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
    for i, f in enumerate(pts):
        t = float((int(f["best_effort_timestamp"])-first)*tb)
        check(abs(t - i/float(fps)) <= tol, f"Variable frame rate at frame {i}; use a CFR master")
    offset = float(info["format"].get("start_time", 0)) - float(first*tb)
    return size, fps, len(pts), offset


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
    size, fps, count, offset = inspect(src)
    w, h = size
    path = Track(track, logo, size, count)
    dec = FF + MOV + [str(src), "-map", "0:v:0", "-vsync", "0", "-threads", "2", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    enc = FF + ["-f", "rawvideo", "-pix_fmt", "rgb24", "-video_size", f"{w}x{h}",
                "-framerate", str(fps), "-i", "-", "-itsoffset", f"{offset:.9f}"] + MOV + [
                str(src), "-map", "0:v:0", "-map", "1:a?", "-c:a", "copy", "-c:v", "libx264",
                "-threads", "2", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                "-map_metadata", "-1", "-map_chapters", "-1", "-n", str(out)]
    with sp.Popen(dec, stdout=sp.PIPE) as reader:
        try:
            with sp.Popen(enc, stdin=sp.PIPE) as writer:
                try:
                    for n in range(count):
                        buf = reader.stdout.read(w*h*3)
                        check(len(buf) == w*h*3, f"Decode failed at frame {n}")
                        frame = Image.frombytes("RGB", size, buf)
                        writer.stdin.write(project(frame, path.mark, path.at(n)).tobytes())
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
    check(inspect(out)[:3] == (size, fps, count), "Output video timing mismatch")
    a, b = audio_check(src), audio_check(out)
    check(len(a) == len(b) and all(x == y and abs(s + offset - t) <= .002
                                  for (x, s), (y, t) in zip(a, b)),
          "Input audio could not be preserved exactly with its timing; try an MP4 with AAC")
    print(f"{count} frames @ {fps} fps; {len(a)} audio track(s) copied and checked")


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
    render = cmds.add_parser("render", help="Replace a logo on an image or CFR video")
    frame = cmds.add_parser("frame", help="Extract a zero-based reference frame to PNG")
    for sub in (render, frame):
        sub.add_argument("input", type=Path)
        if sub is render:
            sub.add_argument("logo", type=Path)
            sub.add_argument("track", type=Path)
        else:
            sub.add_argument("number", type=int)
        sub.add_argument("output", type=Path)
    args = p.parse_args()
    src, dst = args.input.absolute(), args.output.absolute()
    kind = src.suffix.lower()
    check(src.is_file() and kind in IMAGE_TYPES + VIDEO_TYPES, "Expected a local PNG/JPEG/MP4/MOV")
    ext = ".mp4" if args.cmd == "render" and kind in VIDEO_TYPES else ".png"
    check(dst.suffix.lower() == ext, f"Output must end in {ext}")
    check(not os.path.lexists(dst), f"Refusing to overwrite {dst}")
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".logo-") as tmp:
        out = Path(tmp) / ("result" + ext)
        if args.cmd == "frame":
            extract(src, args.number, out)
        elif kind in IMAGE_TYPES:
            img = read_image(src)
            path = Track(args.track, args.logo, img.size, 1)
            project(img, path.mark, path.at(0)).save(out)
        else:
            render_video(src, args.logo, args.track, out)
        os.link(out, dst)  # publish atomically; never replace a file created during the render
    print(dst)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, OSError, ArithmeticError, KeyError, np.linalg.LinAlgError) as exc:
        sys.exit(f"avatar-logo: {exc}")
