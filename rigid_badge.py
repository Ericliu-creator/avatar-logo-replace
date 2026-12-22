"""Opt-in guided contour tracking of a real, already visible rigid badge.

This does not recover cloth deformation, identify a garment, or infer visibility.
A user chooses a color and bounds the search in one continuous shot.
"""
from bisect import bisect_right
import math
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def parse_color(value, label):
    require(isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value),
            f"{label} must be #RRGGBB")
    return np.array([int(value[i:i+2], 16) for i in (1, 3, 5)], dtype=float)


def color_score(rgb, ref):
    d = rgb.astype(float)-ref
    # Joint color/luminance distance; less sensitive to neutral exposure shifts.
    r, g, b = np.moveaxis(d, -1, 0)
    return np.sqrt(.62*(r-g)**2 + .62*(r-b)**2 + .35*(.299*r+.587*g+.114*b)**2)


def components(mask):
    """8-connected run-length labeling, without optional native dependencies."""
    items, parents, prev = [], [], []
    def find(p):
        while parents[p] != p:
            parents[p] = parents[parents[p]]
            p = parents[p]
        return p
    for y, row in enumerate(mask):
        stops = np.flatnonzero(np.diff(np.r_[False, row, False]))
        here = []
        k = 0
        for a, b in zip(stops[::2], stops[1::2]):
            a, b = int(a), int(b)
            here.append((a, b, len(items)))
            items.append((y, a, b))
            parents.append(len(parents))
            idx = here[-1][2]
            while k < len(prev) and prev[k][1] < a:
                k += 1
            j = k
            while j < len(prev) and prev[j][0] <= b:
                parents[find(idx)] = find(prev[j][2])
                j += 1
        prev = here
    all_runs = {}
    for i, run in enumerate(items):
        all_runs.setdefault(find(i), []).append(run)
    return sorted(all_runs.values(), key=lambda a: -sum(b-x for _,x,b in a))


def hull(points):
    pts = sorted(set(map(tuple, points)))
    def cross(o, a, b):
        return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and cross(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return np.array(half(pts)+half(pts[::-1]), dtype=float)


def fit_line(pts):
    a,b=pts.T
    c=np.median(a)
    x=a-c
    fit=np.polyfit(x,b,1)
    resid=b-(fit[0]*x+fit[1])
    keep=np.abs(resid-np.median(resid))<=max(1.,2.6*np.median(np.abs(resid-np.median(resid))))
    if keep.sum()>=4:
        fit=np.polyfit(x[keep],b[keep],1)
    return np.array([fit[0],fit[1]-fit[0]*c])


def fitted_quad(mask, outline):
    """Fit a bounded convex quadrilateral to the actual visible contour."""
    p=hull(outline)
    if len(p)<3:
        return None,None
    e=np.roll(p,-1,axis=0)-p
    angles=(np.arctan2(e[:,1],e[:,0])+np.pi/4)%(np.pi/2)-np.pi/4
    u=np.c_[np.cos(angles),np.sin(angles)]
    v=np.c_[-u[:,1],u[:,0]]
    A,B=p@u.T,p@v.T
    t=np.argmin(np.ptp(A,axis=0)*np.ptp(B,axis=0))
    basis=np.stack([u[t],v[t]]).T
    lo=np.array([A[:,t].min(),B[:,t].min()])
    hi=np.array([A[:,t].max(),B[:,t].max()])
    if min(hi-lo)<1:
        return None,None
    yy,xx=np.where(mask)
    points=np.c_[xx+.5,yy+.5]@basis
    def edge(axis,low):
        a,b=points[:,axis],points[:,1-axis]
        inner=np.arange(math.ceil(lo[axis]+.16*(hi[axis]-lo[axis])),
                        math.floor(hi[axis]-.16*(hi[axis]-lo[axis]))+1)
        result=[]
        for c in inner:
            rows=b[np.abs(a-c)<.67]
            if len(rows):
                result.append([c,rows.min()-.43 if low else rows.max()+.43])
        return fit_line(np.array(result)) if len(result)>=6 else None
    top,bot,left,right=[edge(a,b) for a,b in ((0,True),(0,False),(1,True),(1,False))]
    if any(f is None or abs(f[0])>.48 for f in (top,bot,left,right)):
        q=np.array([lo,[hi[0],lo[1]],hi,[lo[0],hi[1]]])
    else:
        def meet(ab,cd):
            a,b=ab;c,d=cd
            x=(c*b+d)/(1.-a*c)
            return [x,a*x+b]
        q=np.array([meet(top,left),meet(top,right),meet(bot,right),meet(bot,left)])
    q=q@basis.T
    d=np.roll(q,-1,axis=0)-q
    turn=d[:,0]*np.roll(d[:,1],-1)-d[:,1]*np.roll(d[:,0],-1)
    if (turn<=.05).any() or (q<0).any() or (q>mask.shape[::-1]).any():
        return None,None
    return q,hi-lo


def candidate(runs, shape, state):
    pixels=sum(b-a for _,a,b in runs)
    if pixels < (25 if state=="front" else 5):
        return None
    rows={}
    for y,a,b in runs:
        aa,bb=rows.get(y,(a,b))
        rows[y]=(min(aa,a),max(bb,b))
    H,W=shape
    x0=min(a for a,b in rows.values())
    x1=max(b for a,b in rows.values())
    y0,y1=min(rows),max(rows)+1
    if x0<=0 or y0<=0 or x1>=W or y1>=H:
        return None  # Do not guess an edge when the selected ROI clips it.
    if pixels > .78*W*H:
        return None
    point=[]
    mask=np.zeros(shape,dtype=bool)
    for y,(a,b) in rows.items():
        mask[y,a:b]=True  # fills interior ink holes, not separate components
        point.extend(((a,y),(b,y),(a,y+1),(b,y+1)))
    q,span=fitted_quad(mask,point)
    if q is None:
        return None
    a,b=sorted(span)
    compact=mask.sum()/np.prod(span)
    support=pixels/mask.sum()
    if compact<.65 or support<.42:
        return None
    if state=="front" and (a<5 or b<9 or b/a>7.5):
        return None
    if state=="edge" and (a>11 or b<5 or b/a<1.65):
        return None
    return pixels,mask,q


class BadgeTrack:
    def __init__(self, config, size, count, mark):
        label="rigid_badge"
        require(isinstance(config,dict), f"{label} must be an object")
        fields={"source_color","edge_source_color","face_color","edge_color",
                "color_tolerance","failure","max_anchor_gap","anchors"}
        require(set(config)<=fields, f"Unknown {label} setting(s): {', '.join(sorted(set(config)-fields))}")
        self.source=parse_color(config.get("source_color"), label+".source_color")
        self.edge_source=parse_color(config["edge_source_color"], label+".edge_source_color") if "edge_source_color" in config else self.source
        self.tol=config.get("color_tolerance",26)
        require(type(self.tol) in (int,float) and 5<=self.tol<=55,
                f"{label}.color_tolerance must be between 5 and 55")
        self.failure=config.get("failure","hide")
        require(self.failure in ("hide","error"), f'{label}.failure must be "hide" or "error"')
        self.gap=config.get("max_anchor_gap",24)
        require(type(self.gap) is int and 1<=self.gap<=120,
                f"{label}.max_anchor_gap must be an integer in [1,120]")
        self.mark=mark
        if "face_color" in config:
            self.face=parse_color(config["face_color"],label+".face_color")
        else:
            a=np.asarray(mark.convert("RGBA"))
            h,w=a.shape[:2]
            yy,xx=np.indices((h,w))
            ring=(xx<w*.22)|(xx>=w*.78)|(yy<h*.22)|(yy>=h*.78)
            points=a[ring&(a[:,:,3]>=240),:3]
            require(len(points)>=max(1,int(.06*w*h)),
                    f"Set {label}.face_color for artwork with a transparent border")
            self.face=np.median(points,axis=0)
        self.edge=parse_color(config["edge_color"], label+".edge_color") if "edge_color" in config else self.face
        self.anchors=[]
        items=config.get("anchors")
        require(isinstance(items,list) and items, f"{label}.anchors needs visible search areas")
        for item in items:
            require(isinstance(item,dict) and set(item)<= {"frame","state","roi","source_color"},
                    "Badge anchors need frame, state and (when visible) roi")
            n=item.get("frame"); state=item.get("state"); roi=item.get("roi")
            require(type(n) is int and 0<=n<count and (not self.anchors or n>self.anchors[-1][0]),
                    "Badge anchor frames must be valid and strictly increasing")
            require(state in ("front","edge","hidden"), 'Badge anchor state must be "front", "edge", or "hidden"')
            if state=="hidden":
                require("roi" not in item and "source_color" not in item, "Hidden badge anchor needs no ROI or color")
                color=None
            else:
                require(isinstance(roi,list) and len(roi)==4 and all(type(v) is int for v in roi),
                        "Visible badge anchor needs roi [x,y,width,height] (integer pixels)")
                x,y,w,h=roi
                require(0<=x and 0<=y and 5<=w<=size[0]-x and 5<=h<=size[1]-y and w*h<=size[0]*size[1]*.45,
                        "Badge ROI must be a local area inside the video (at least 5x5)")
                color=parse_color(item["source_color"],"anchor.source_color") if "source_color" in item else (
                    self.edge_source if state=="edge" else self.source)
            self.anchors.append((n,state,roi,color))
        require(any(state=="front" for _,state,_,_ in self.anchors), "Badge clip needs at least one front anchor")
        self.ids=[k[0] for k in self.anchors]

    def at(self, n):
        if not self.ids[0]<=n<=self.ids[-1]:
            return "outside_anchors",None,None
        i=bisect_right(self.ids,n)-1
        k,state,region,color=self.anchors[i]
        if state=="hidden":
            return "hidden",None,None
        to=self.anchors[i+1] if i+1<len(self.anchors) else None
        if to is not None and to[1]==state:
            j,_,r,c=to
            if min(n-k,j-n)>self.gap:
                return "badge_anchor_gap",None,None
            k0=(n-k)/(j-k)
            # Interpolate search windows only: not the estimated badge position.
            region=[round(a*(1-k0)+b*k0) for a,b in zip(region,r)]
            color=color*(1-k0)+c*k0
        elif n-k>self.gap:
            return "badge_anchor_gap",None,None
        return state,region,color

    def apply(self, frame, n, foreground, project, hidden=False):
        state,roi,seed=self.at(n)
        result={"frame":n,"status":state,"quad":None}
        if hidden or state=="hidden":
            result["status"]="hidden"
            return result
        if roi is None:
            return result
        result["roi"]=roi
        x,y,w,h=roi
        area=(x,y,x+w,y+h)
        img=frame.crop(area)
        pixels=np.asarray(img)
        score=color_score(pixels,seed)
        raw=score<=self.tol
        # Tiny sampling gaps from compact codecs, limited to this user-selected ROI.
        if state=="front":
            raw=np.asarray(Image.fromarray(raw.astype("uint8")*255).filter(
                ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3)))>0
        found=[]
        groups=components(raw)
        if len(groups)>160:
            result["status"]="badge_ambiguous"
            return result
        for group in groups:
            z=candidate(group,raw.shape,state)
            if z is not None:
                found.append(z)
        if not found:
            result["status"]="badge_not_found"
            return result
        n0,mask,q=found[0]
        if any(a>=max(8 if state=="edge" else 22,.27*n0) for a,_,_ in found[1:]):
            result["status"]="badge_ambiguous"
            return result
        # Recover an optional small exposure change without changing the source's silhouette.
        chroma=score[mask]<=self.tol
        samples=pixels[mask][chroma]
        Y=np.array([.299,.587,.114])
        light=float(np.clip((np.median(samples,axis=0)@Y+32)/(seed@Y+32),.76,1.20)) if len(samples) else 1.
        base=self.face if state=="front" else self.edge
        base=tuple(np.rint(np.clip(base*light,0,255)).astype(int))
        layer=Image.new("RGB",(w,h),base)
        if state=="front":
            project(layer,self.mark,q)
        draw=Image.fromarray(mask.astype("uint8")*255)
        # Keep antialiasing anchored to the old visible surface; never paint outside it.
        blur=np.asarray(draw.filter(ImageFilter.GaussianBlur(.52)))
        strength=np.where(mask,np.maximum(196,blur),0).astype("uint8")
        alpha=Image.fromarray(strength)
        for poly in foreground:
            ImageDraw.Draw(alpha).polygon([tuple(p-[x,y]) for p in poly],fill=0)
        frame.paste(layer,(x,y),alpha)
        result["status"]="badge_"+state
        result["quad"]=np.round(q+[x,y],4).tolist()
        return result
