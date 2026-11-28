"""Geometric checks for the Carrier 16 hold-downs in sheet coordinates."""
import math

# CARR16.CFG HDX, HDY and HDR. All three positions are relative to the anchor.
HOLD_DOWNS = [(-360,605,25), (360,-45,25), (-360,-45,25)]


def pad_candidates(anchor, sheet, prior_footprints):
    """Fully on-sheet pads separated from all earlier punch bounding boxes."""
    x,y = anchor
    width,height = sheet
    result = []
    for i,(dx,dy,r) in enumerate(HOLD_DOWNS, 1):
        cx,cy = x+dx,y+dy
        if not (r <= cx <= width-r and r <= cy <= height-r):
            continue
        if all(math.hypot(max(abs(cx-px)-rx,0),max(abs(cy-py)-ry,0)) > r
               for px,py,rx,ry in prior_footprints):
            result.append(i)
    return result
