"""Generate deterministic, non-company cloth-motion/occlusion fixtures.

Numbers in truth.json are analytical, not estimated by the application.
Run: python fixture.py GENERATED_DIRECTORY
"""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
import subprocess
import numpy as np
import cv2

W, H, FPS, COUNT = 640, 360, 24, 60
TARGET = np.array([[220, 188], [306, 188], [306, 241], [220, 241]], np.float32)
HAND = np.array([[0,189],[25,166],[75,163],[102,173],[125,185],[249,177],
                 [255,225],[107,230],[77,238],[40,233],[12,219]], np.int32)
HAND_START, HAND_END = 25, 43

def xy(x):
    return [[float(v) for v in row] for row in x]

def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")

def fill(im, points, color):
    cv2.fillPoly(im, [np.asarray(points,np.int32)], color, lineType=cv2.LINE_AA)

def texture():
    rng = np.random.default_rng(20131216)
    base = np.zeros((H,W,4),np.uint8)
    coat = [(192,146),(259,115),(376,115),(443,147),(492,269),
            (467,354),(171,354),(148,267)]
    yy,xx=np.indices((H,W)); stripes=6*np.sin(xx*.32+yy*.13)+5*np.cos(yy*.73)
    micro = cv2.GaussianBlur(rng.normal(0,7,(H,W)),(3,3),0)
    for c,a in enumerate([103,78,64]):
        base[:,:,c] = np.round(np.clip(a+stripes+micro,0,255)).astype(np.uint8)
    alpha=np.zeros((H,W),np.uint8); fill(alpha,coat,255); base[:,:,3]=alpha
    cv2.ellipse(base,(320,87),(48,54),0,0,360,(108,164,216,255),-1,cv2.LINE_AA)
    cv2.ellipse(base,(320,61),(53,34),0,181,359,(31,34,40,255),-1,cv2.LINE_AA)
    cv2.ellipse(base,(301,86),(6,2),0,0,360,(31,34,40,255),-1,cv2.LINE_AA)
    cv2.ellipse(base,(339,86),(6,2),0,0,360,(31,34,40,255),-1,cv2.LINE_AA)
    cv2.ellipse(base,(320,107),(10,3),0,0,180,(64,72,113,255),2,cv2.LINE_AA)
    fill(base,[(278,132),(316,208),(366,132),(346,109),(295,112)],(212,222,223,255))
    fill(base,[(248,127),(281,122),(315,209),(273,161)],(68,57,52,255))
    fill(base,[(389,128),(365,121),(317,208),(354,161)],(67,55,49,255))
    cv2.line(base,(315,210),(309,345),(59,48,46,255),2,cv2.LINE_AA)
    # Purposefully moderately repeatable textile features + enough unique,
    # high-contrast landmarks around the badge to expose tracker drift.
    for _ in range(560):
        x=int(rng.integers(174,442)); y=int(rng.integers(153,344))
        if alpha[y,x]!=255 or 211<x<314 and 178<y<249 or 275<x<365 and y<189:
            continue
        a=int(rng.integers(65,168)); radius=int(rng.integers(1,4))
        cv2.circle(base,(x,y),radius,(a,a-17,a-25,255),-1,cv2.LINE_AA)
    for x,y,a in [(211,175,166),(195,212,146),(209,260,158),(317,173,171),
                  (321,252,150),(280,264,177),(248,177,147),(225,259,63),
                  (198,234,40),(329,198,124),(201,187,160),(271,251,133)]:
        cv2.rectangle(base,(x-3,y-3),(x+3,y+3),(a,a-13,a-20,255),-1,cv2.LINE_AA)
        cv2.line(base,(x-4,y+4),(x+4,y+4),(45,37,28,255),1,cv2.LINE_AA)
    cv2.rectangle(base, (220,188),(306,241),(39,40,164,255),-1,cv2.LINE_AA)
    cv2.rectangle(base,(222,190),(304,239),(72,108,213,255),1,cv2.LINE_AA)
    for piece in [[(234,199),(237,224),(248,216),(245,201)],
                  [(253,200),(260,229),(267,212)],[(276,201),(282,224),(291,206)]]:
        cv2.polylines(base,[np.array(piece)],False,(232,236,244,255),3,cv2.LINE_AA)
    return base

def motion(n):
    t=n/(COUNT-1); wave=math.sin(math.tau*t); bulge=math.sin(math.pi*t)**2
    if n in (0,COUNT-1): wave=bulge=0.0
    m=cv2.getRotationMatrix2D((263,214),13*wave,1+0.11*bulge)
    m[:,2] += [51*bulge+11*wave, -23*bulge+5*wave]
    return m

def hand(n):
    if not HAND_START <= n <= HAND_END: return None
    # Start outside the badge at f25 and cross its center before f43.
    left = 378 - int(158*(n-HAND_START)/(HAND_END-HAND_START))
    return HAND + np.array([left,0])

def make_foreground():
    b=np.zeros((72,116,4),np.uint8)
    # Fictional icon + individually authored letter strokes (no third-party fonts).
    fill(b,[(9,37),(24,17),(39,37),(24,56)],(235,225,40,255))
    fill(b,[(17,37),(24,28),(31,37),(24,46)],(0,0,0,0))
    strokes = [
        [(50,51),(50,26),(64,51),(64,26)],
        [(72,51),(79,26),(86,51)],[(75,42),(83,42)],
        [(92,26),(92,51),(106,51)]]
    for p in strokes:
        cv2.polylines(b,[np.array(p)],False,(244,247,250,255),4,cv2.LINE_AA)
    return b

def write_clip(path, frames, *, audio=True):
    args=["ffmpeg","-hide_banner","-loglevel","error","-y",
          "-f","rawvideo","-pix_fmt","bgr24","-s",f"{W}x{H}","-r",str(FPS),"-i","-"]
    if audio: args += ["-f","lavfi","-i","sine=frequency=523.25:sample_rate=48000",
                       "-c:a","aac","-b:a","96k","-shortest"]
    args += ["-c:v","libx264","-threads","2","-pix_fmt","yuv420p","-crf","14",str(path)]
    subprocess.run(args,input=b"".join(im.tobytes() for im in frames),check=True)

def generate(destination):
    destination.mkdir(parents=True,exist_ok=True)
    subject = texture()
    back=np.full((H,W,3),(45,41,34),np.uint8)
    clips=[[],[]]
    truths=[]; polygons=[]
    for n in range(COUNT):
        m=motion(n)
        warped=cv2.warpAffine(subject,m,(W,H),flags=cv2.INTER_LINEAR)
        alpha=warped[:,:,3,None]/255.0
        frame=np.round(warped[:,:,:3]*alpha+back*(1-alpha)).astype(np.uint8)
        truths.append(xy(cv2.transform(TARGET[None,:,:],m)[0]))
        clips[0].append(frame)
        visible=frame.copy()
        p=hand(n)
        if p is not None:
            fill(visible,p,(113,173,224))
            cv2.polylines(visible,[p],True,(76,131,181),1,cv2.LINE_AA)
            polygons.append({"frame":n,"polygon":p.tolist()})
        clips[1].append(visible)
    cv2.imwrite(str(destination/"fictional_mark.png"),make_foreground())
    write_clip(destination/"cloth.mp4",clips[0])
    write_clip(destination/"hand.mp4",clips[1])
    whole=[]
    for i,frame in enumerate(clips[0]):
        f=frame.copy()
        if 33 <= i <= 37:
            cover=[[145,195],[172,164],[251,145],[398,137],[459,154],
                   [478,184],[478,278],[323,283],[235,297],[160,274]]
            fill(f,cover,(113,173,224))
            cv2.line(f,(232,162),(393,149),(103,158,215),2,cv2.LINE_AA)
        whole.append(f)
    write_clip(destination/"whole_hand.mp4",whole)
    flat=np.full_like(clips[0][0],(83,75,63))
    write_clip(destination/"no_features.mp4",[flat]*12,audio=False)
    write_clip(destination/"cut.mp4",clips[0][:14]+[flat]*(COUNT-14),audio=False)
    tracking={"method":"lk","region_padding":0.45,"min_inliers":6,
              "fb_max_error":1.5,"failure":"error"}
    setup={"width":W,"height":H,"patch":"#404e67",
           "keyframes":[{"frame":i,"quad":truths[i]} for i in (0,COUNT-1)]}
    dump(destination/"manual.json",setup)
    dump(destination/"tracked.json",{**setup,"tracking":tracking})
    # End/reset anchors are independent exact points. Do not supply an oracle
    # anchor per frame; in-between garment positions remain unknown.
    dump(destination/"masked.json",{**setup,"tracking":tracking,"occlusions":[{
        "start":HAND_START,"end":HAND_END,"keyframes":[polygons[0],polygons[-1]]}]})
    dump(destination/"hidden.json",{**setup,"tracking":tracking,
        "keyframes":[{"frame":i,"quad":truths[i]} for i in (0,32,38,COUNT-1)],
        "hidden_intervals":[[33,37]]})
    single={**setup,"keyframes":[setup["keyframes"][0]],"tracking":tracking}
    dump(destination/"failure_error.json",single)
    dump(destination/"failure_hide.json",{**single,"tracking":{**tracking,"failure":"hide"}})
    dump(destination/"truth.json",{"corners":truths,"hand":polygons})

if __name__ == "__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("destination",type=Path)
    generate(ap.parse_args().destination)

