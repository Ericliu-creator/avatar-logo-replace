"""Local-only diagnostics for an explicitly selected garment landmark."""
import argparse
import json
import math
import os
from pathlib import Path
import tempfile

import numpy as np

from avatar_logo import FF, MOV, check, inspect, interval, run


def dog(cv, image):
    f = image.astype(np.float32)
    return cv.GaussianBlur(f, (0, 0), .65)-cv.GaussianBlur(f, (0, 0), 2.0)


def patch(frame, xy, size):
    x,y = np.rint(xy).astype(int)
    w,h = size
    if x-w < 0 or y-h < 0 or x+w >= frame.shape[1] or y+h >= frame.shape[0]:
        return None
    return frame[y-h:y+h+1, x-w:x+w+1]


def finite_ints(entry, low, high, label):
    check(isinstance(entry, list) and len(entry)==2
          and all(type(v) is int and low<=v<=high for v in entry), label)
    return tuple(entry)


def read_spec(path, size, count):
    d=json.loads(path.read_text(encoding="utf-8-sig"))
    check(isinstance(d, dict) and (d.get("width"),d.get("height"))==size, "Landmark frame size mismatch")
    search=finite_ints(d.get("search_radius", [38,47]), 12, 128, "Invalid search_radius")
    anchors=d.get("anchors")
    check(isinstance(anchors,list) and len(anchors)>=2,"Provide at least two landmark anchors")
    out={}
    for a in anchors:
        check(isinstance(a,dict),"Expected a landmark anchor object")
        n=a.get("frame")
        check(type(n) is int and 0<=n<count and (not out or n>max(out)),"Anchors must be sorted and unique")
        xy=a.get("xy")
        check(isinstance(xy,list) and len(xy)==2 and all(type(v) in (int,float) and math.isfinite(v) for v in xy),
              "Expected two finite landmark coordinates")
        check(0<=xy[0]<size[0] and 0<=xy[1]<size[1], "Landmark is outside the source frame")
        h=finite_ints(a.get("patch_radius",[9,6]),3,50,"Invalid patch_radius")
        check(h[0]+4<=search[0] and h[1]+4<=search[1],"Search region must be larger than its templates")
        q=np.asarray(xy,dtype=float)
        check((q-np.asarray(h)>=0).all() and (q+np.asarray(h)<size).all(),"Landmark patch reaches frame boundary")
        out[n]=(q,h)
    hidden=d.get("hidden_intervals",[])
    check(isinstance(hidden,list),"hidden_intervals must be a list")
    gaps=[interval(i,count,"Hidden span") for i in hidden]
    check(not any(any(a<=n<=b for a,b in gaps) for n in out),"Anchor inside a hidden span")
    return out,search,gaps


def plan_landmarks(cv, frames, anchors, search, hidden):
    nframes=len(frames)
    cv.setNumThreads(2)
    bank={}
    for n,(xy,radius) in anchors.items():
        p=patch(frames[n],xy,radius)
        check(p is not None,"Landmark patch reaches crop boundary")
        p=dog(cv,p)[1:-1,1:-1]
        check(float(p.std()) >= .30, f"Landmark has too little useful contrast at frame {n}")
        bank[n]=p
    visible=np.ones(nframes,bool)
    for a,b in hidden:
        visible[a:b+1]=False
    segments=np.cumsum(np.r_[False, visible[1:]!=visible[:-1]])
    by_seg={}
    for n in anchors:
        by_seg.setdefault(segments[n],[]).append(n)
    r=[]
    for n in range(nframes):
        info=dict(frame=n,xy=None,score=None,peak_margin=None)
        if not visible[n]:
            info["status"]="hidden"
        elif n in anchors:
            info.update(status="anchor",xy=anchors[n][0].tolist())
        else:
            track=by_seg.get(segments[n],[])
            if len(track)<2 or not track[0]<n<track[-1]:
                info["status"]="outside_anchors"
            else:
                pred=np.rint([np.interp(n,track,[anchors[k][0][ax] for k in track]) for ax in range(2)])
                view=patch(frames[n],pred,search)
                if view is None:
                    info["status"]="out_of_bounds"
                else:
                    image=dog(cv,view); candidates=[]
                    for k in sorted(track,key=lambda x:abs(n-x))[:4]:
                        template=bank[k]
                        cc=cv.matchTemplate(image,template,cv.TM_CCOEFF_NORMED)
                        yy,xx=np.mgrid[:cc.shape[0],:cc.shape[1]]
                        dx=xx+(template.shape[1]-1)/2-search[0]
                        dy=yy+(template.shape[0]-1)/2-search[1]
                        ranked=cc-.00015*dx**2-.000021*dy**2-.002*abs(n-k)
                        y,x=np.unravel_index(ranked.argmax(),ranked.shape)
                        others=ranked[np.hypot(yy-y,xx-x)>=5]
                        margin=float(ranked[y,x]-(max(others) if others.size else -1.))
                        edge=x==0 or y==0 or x==cc.shape[1]-1 or y==cc.shape[0]-1
                        candidates.append((float(ranked[y,x]),float(cc[y,x]),margin,edge,
                                           pred+np.array([dx[y,x],dy[y,x]])))
                    _,score,margin,edge,xy=max(candidates,key=lambda row:row[0])
                    score,margin=round(score,5),round(margin,5)
                    info.update(score=score,peak_margin=margin)
                    if score < .70 or margin <= .06 or edge:
                        info["status"]="uncertain"
                    else:
                        info.update(status="tracked", xy=xy.tolist())
        r.append(info)
    return r


def main():
    import cv2 as cv
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("input",type=Path)
    p.add_argument("spec",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    src=args.input.absolute()
    dest=args.output.absolute()
    check(dest.suffix.lower()==".json" and not os.path.lexists(dest),"Choose a new .json output")
    size,_,count,_=inspect(src)
    anchors,search,hidden=read_spec(args.spec,size,count)
    points=np.array([q for q,_ in anchors.values()])
    pads=np.asarray(search)+6
    origin=np.maximum(0,np.floor((points.min(0)-pads)/2)*2).astype(int)
    end=np.minimum(size,np.ceil((points.max(0)+pads)/2)*2).astype(int)
    w,h=(end-origin).tolist()
    check(w*h*count <= 768*2**20,"Native crop too large; use a short isolated shot")
    relative={n:(q-origin,r) for n,(q,r) in anchors.items()}
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix=".landmark-") as tmp:
        path=Path(tmp)/"gray.bin"
        run(FF+MOV+[str(src),"-map","0:v:0","-fps_mode","passthrough","-vf",
            f"crop={w}:{h}:{origin[0]}:{origin[1]}:exact=1,format=gray","-threads","2","-f","rawvideo","-n",str(path)])
        check(path.stat().st_size==w*h*count,"Unexpected decoded frame count")
        frames=np.memmap(path,mode="r",dtype=np.uint8,shape=(count,h,w))
        result=plan_landmarks(cv,frames,relative,search,hidden)
        del frames
        for row in result:
            if row["xy"] is not None:
                row["xy"]=(np.asarray(row["xy"])+origin).tolist()
        tmp_out=Path(tmp)/"plan.json"
        tmp_out.write_text(json.dumps({"frames":result},indent=2)+"\n",encoding="utf-8")
        os.link(tmp_out,dest)


if __name__=="__main__":
    try:
        main()
    except (ValueError, TypeError, OSError, KeyError, ImportError) as exc:
        raise SystemExit(f"landmark-ncc: {exc}")
