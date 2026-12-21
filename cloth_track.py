"""Reference-locked cloth features for an opt-in local garment track."""
import math
import numpy as np


def inside(cv, polygon, points, min_distance=0.):
    contour = np.asarray(polygon, dtype=np.float32)
    return np.array([cv.pointPolygonTest(contour, tuple(map(float, p)), True) >= min_distance
                     for p in points], dtype=bool)


class ClothWalk:
    """Track the same source features for one anchor walk; never reseed off-cloth."""
    def __init__(self, cv, frame, cloth, badge, occluders, opt):
        self.cv, self.reference, self.options = cv, frame, opt
        self.cloth, self.badge = np.asarray(cloth), np.asarray(badge)
        self.previous, self.transform = frame, None
        mask = np.zeros(frame.shape, np.uint8)
        cv.fillConvexPoly(mask, cloth.round().astype(np.int32), 255)
        for polygon in [badge, *occluders]:
            cv.fillPoly(mask, [polygon.round().astype(np.int32)], 0)
        mask = cv.erode(mask, np.ones((15, 15), np.uint8))
        pts = cv.goodFeaturesToTrack(frame, maxCorners=100, qualityLevel=.008,
                                      minDistance=4, mask=mask, blockSize=5)
        self.start = np.empty((0, 1, 2), np.float32) if pts is None else pts
        self.current = self.start.copy()
        self.cfg = dict(winSize=(15, 15), maxLevel=2,
                        criteria=(cv.TERM_CRITERIA_EPS | cv.TERM_CRITERIA_COUNT, 30, .01))

    def step(self, after, occluders):
        cv, opt = self.cv, self.options
        n = opt["min_inliers"]
        if len(self.start) < n:
            return None
        approx, status, error = cv.calcOpticalFlowPyrLK(self.previous, after, self.current, None, **self.cfg)
        if approx is None:
            return None
        good = (status.ravel() != 0) & (error.ravel() < 26) & np.isfinite(approx).all(axis=(1, 2))
        src, pred = self.start[good], approx[good]
        if len(src) < n:
            return None
        ref_cfg = {**self.cfg, "maxLevel": 0, "flags": cv.OPTFLOW_USE_INITIAL_FLOW}
        tracked, ok, e = cv.calcOpticalFlowPyrLK(self.reference, after, src, pred.copy(), **ref_cfg)
        if tracked is None:
            return None
        good = (ok.ravel() != 0) & (e.ravel() < 24) & np.isfinite(tracked).all(axis=(1, 2))
        src, dst = src[good], tracked[good]
        if len(src) < n:
            return None
        back, bk, _ = cv.calcOpticalFlowPyrLK(after, self.reference, dst, src.copy(), **ref_cfg)
        if back is None:
            return None
        h, w = after.shape
        xy = dst[:, 0]
        good = (bk.ravel() != 0) & (np.linalg.norm((back - src)[:, 0], axis=1) <= opt["fb_max_error"])
        good &= ((xy >= 5) & (xy < (w - 5, h - 5))).all(axis=1)
        for p in occluders:
            good &= ~inside(cv, p, xy, -7.)
        src, dst = src[good], dst[good]
        if len(src) < n:
            return None
        affine, mask = cv.estimateAffine2D(src[:, 0], dst[:, 0], method=cv.RANSAC,
                                           ransacReprojThreshold=2.0, maxIters=1500, confidence=.995)
        if affine is None or mask is None or not np.isfinite(affine).all():
            return None
        inlier = mask.ravel() != 0
        xy = src[inlier, 0]
        if len(xy) < max(n, math.ceil(.65 * len(src))):
            return None
        hull = cv.convexHull(xy)
        cloth_area = abs(cv.contourArea(self.cloth.astype(np.float32)))
        if cv.contourArea(hull) < max(35., .055 * cloth_area):
            return None
        if not inside(cv, hull, self.badge.mean(axis=0, keepdims=True),
                      -max(3., .10 * np.linalg.norm(np.ptp(self.cloth, axis=0))))[0]:
            return None  # Do not extrapolate from a single distant seam or shoulder.
        basis = affine[:, :2]
        if np.linalg.det(basis) <= 0:
            return None
        singular = np.linalg.svd(basis, compute_uv=False)
        if singular.min() < .38 or singular.max() > 2.4:
            return None
        if self.transform is not None:
            step = basis @ np.linalg.inv(self.transform)
            s = np.linalg.svd(step, compute_uv=False)
            if s.min() < .78 or s.max() > 1.28:
                return None
        q = self.badge @ basis.T + affine[:, 2]
        previous_q = getattr(self, "previous_q", self.badge)
        if np.linalg.norm(q.mean(0)-previous_q.mean(0)) > max(18., .9*np.linalg.norm(np.ptp(previous_q, axis=0))):
            return None
        if not np.isfinite(q).all() or (q < 0).any() or (q > (w, h)).any():
            return None
        self.start, self.current = src[inlier], dst[inlier]
        self.previous, self.transform, self.previous_q = after, basis, q
        return q
