import unittest
import numpy as np
try:
    import cv2 as cv
except ImportError:
    cv = None

from landmark_ncc import plan_landmarks


@unittest.skipIf(cv is None, "requires optional OpenCV tracking")
class LandmarkPlanTest(unittest.TestCase):
    def test_material_bob_is_measured_between_endpoints(self):
        frames=[]
        truth={}
        for n in range(21):
            t=n/20; x=round(70+43*t);y=round(75+34*np.sin(np.pi*t)**2)
            im=np.full((224,224),220,np.uint8)
            im[:,155:]=235
            cv.line(im,(x-6,y+2),(x+6,y-2),168,2,cv.LINE_AA)
            cv.circle(im,(x+7,y-3),1,178,-1,cv.LINE_AA)
            frames.append(im);truth[n]=np.array([x,y])
        anchors={n:(truth[n],(9,6)) for n in (0,20)}
        result=plan_landmarks(cv,frames,anchors,(38,47),[])
        rows=result[1:20]
        self.assertTrue(all(x["status"]=="tracked" for x in rows), result)
        e=[np.linalg.norm(r["xy"]-truth[r["frame"]]) for r in rows]
        self.assertLessEqual(np.percentile(e,95),2.0)

    def test_hidden_span_forbids_cross_boundary_extrapolation(self):
        frames=np.full((9,224,224),220,np.uint8)
        for f in frames: cv.line(f,(68,82),(80,78),160,2,cv.LINE_AA)
        anchors={i:(np.array([74,80]),(9,6)) for i in (0,8)}
        result=plan_landmarks(cv,frames,anchors,(38,47),[(4,4)])
        self.assertEqual([x["status"] for x in result],
                         ["anchor"]+["outside_anchors"]*3+["hidden"]+["outside_anchors"]*3+["anchor"])
        self.assertTrue(all(x["xy"] is None for x in result[1:8]))
