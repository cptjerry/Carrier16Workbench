"""Match planar DXF contours to fixed Carrier 16 tools."""
from math import atan2, degrees, hypot, isclose
import re

if __package__:
    from .machine_profile import fitted_slot_axis
else:
    from machine_profile import fitted_slot_axis


def near(a, b):
    return isclose(a, b, abs_tol=1e-6, rel_tol=0)


def catalog(header, layout=None):
    result = []
    for line in header:
        m = re.fullmatch(r"\(FIT (.*?) IN STN T(\d\d)(?: AT ANGLE ([\d.]+))?\)", line)
        if not m:
            continue
        desc, station, setting = m.groups()
        square = re.fullmatch(r"([\d.]+) MM SQUARE(?: AT ([\d.]+) DEG)?",desc)
        other = re.fullmatch(r"([\d.]+)\s*(?:MM )?X ([\d.]+)\s*MM (RECTANGLE|SLOT)",desc)
        if square:
            result.append(("SQUARE",float(square[1]),float(square[1]),float(square[2] or setting or 0),station))
        elif other:
            angle = None
            if other[3] == "SLOT":
                angle = fitted_slot_axis(layout, station, float(other[1]), float(other[2]), setting)
                needs_resolution = (station == "04" and layout and layout.slot) or (
                    setting is not None and float(setting) not in (0, 90))
                if needs_resolution and angle is None:
                    raise ValueError(f"Unverified T{station} slot rotation or tool identity in setup.")
            if layout and other[3]=="RECTANGLE" and station=="13" and layout.rect_angle in (0,90):
                angle=layout.rect_angle
            result.append((other[3],min(float(other[1]),float(other[2])),max(float(other[1]),float(other[2])),angle,station))
    return result


def contour(entity, tools):
    if entity.dxftype() != "LWPOLYLINE" or not entity.closed or len(entity)!=4:
        raise ValueError("Expected a closed four-vertex punch contour.")
    d=entity.dxf
    if tuple(d.extrusion)!=(0,0,1) or d.elevation or d.thickness or d.const_width:
        raise ValueError("Contour must be a flat zero-width XY polyline.")
    vertices=list(entity.get_points("xyseb"))
    if any(v[2] or v[3] for v in vertices):
        raise ValueError("Variable-width contour.")
    pts=[complex(*v[:2]) for v in vertices]
    edges=[pts[(i+1)%4]-pts[i] for i in range(4)]
    if min(map(abs,edges))<1e-6 or abs(edges[0]+edges[2])>1e-6 or abs(edges[1]+edges[3])>1e-6:
        raise ValueError("Contour is not rectangular or obround.")
    turn=edges[0].conjugate()*edges[1]
    if abs(turn.real)>1e-7*abs(turn):
        raise ValueError("Contour corners must be square.")
    bulges=[v[4] for v in vertices]
    if any(bulges):
        arcs=[i for i,b in enumerate(bulges) if b]
        if len(arcs)!=2 or arcs[1]-arcs[0]!=2 or any(not near(bulges[i],1 if turn.imag>0 else -1) for i in arcs):
            raise ValueError("Slot ends must be two outward semicircles.")
        i=arcs[0]; short=abs(edges[i]); axis=edges[(i+1)%4]; long=abs(axis)+short
        kind="SLOT"
        extent_x=abs(axis.real)/2+short/2; extent_y=abs(axis.imag)/2+short/2
    else:
        axis=max(edges,key=abs);long=abs(axis);short=min(map(abs,edges))
        kind="SQUARE" if near(short,long) else "RECTANGLE"
        extent_x=(max(p.real for p in pts)-min(p.real for p in pts))/2
        extent_y=(max(p.imag for p in pts)-min(p.imag for p in pts))/2
    angle=degrees(atan2(axis.imag,axis.real))
    # The installation angle of a rectangular tool requires confirmation.
    # Require the operator's physical long-axis setting explicitly on the layer.
    layer=re.fullmatch(r"T(\d\d)_AXIS_(-?\d+(?:\.\d+)?)",d.layer.upper().removeprefix("EDGE_NOTCH_"))
    matches=[]
    for shape,w,h,rotation,station in tools:
        if shape!=kind or not near(w,short) or not near(h,long):
            continue
        if layer and layer[1]!=station:
            continue
        if rotation is not None and layer and not near((float(layer[2])-rotation+90)%180-90,0):
            continue
        if rotation is None:
            if not layer or layer[1]!=station:
                continue
            rotation=float(layer[2])
        period=90 if kind=="SQUARE" else 180
        if near((angle-rotation+period/2)%period-period/2,0):
            matches.append(station)
    if len(matches)!=1:
        raise ValueError(f"No unique fitted tool for {kind} {short:g} x {long:g} at {angle:g} degrees. For slots/rectangles specify the verified Tnn_AXIS_angle layer.")
    center=sum(pts)/4
    return center.real,center.imag,extent_x,extent_y,matches[0]


def overlaps_stock(entity, width, height):
    """Positive-area intersection of a convex punch polygon and the sheet."""
    points = [(x,y) for x,y in entity.get_points("xy")]
    corners = [(0,0),(width,0),(width,height),(0,height)]
    axes = [(1,0),(0,1)]
    for (x,y),(u,v) in zip(points,points[1:]+points[:1]):
        axes.append((v-y,x-u))
    for a,b in axes:
        punch = [a*x+b*y for x,y in points]
        stock = [a*x+b*y for x,y in corners]
        if min(max(punch),max(stock))-max(min(punch),min(stock)) <= 1e-7*hypot(a,b):
            return False
    return True


def slot_overlaps_stock(entity,width,height):
    """An obround intersects the stock if its centreline comes within one radius."""
    points=entity.get_points("xyb")
    ends=[]
    for i,(x,y,bulge) in enumerate(points):
        if bulge:
            u,v,_=points[(i+1)%4]
            ends.append(complex((x+u)/2,(y+v)/2))
            radius=hypot(u-x,v-y)/2
    if len(ends)!=2:
        raise ValueError("Expected a two-ended obround.")
    a,b=ends
    delta=b-a
    def distance_to_segment(p):
        t=max(0,min(1,((p-a).conjugate()*delta).real/abs(delta)**2))
        return abs(p-a-t*delta)
    def distance_to_sheet(p):
        return hypot(max(-p.real,p.real-width,0),max(-p.imag,p.imag-height,0))
    # Clip the centreline to the stock rectangle, including crossings where
    # neither endpoint is inside and all four corners are far from the line.
    low,high=0.,1.
    for origin,step,limit in ((a.real,delta.real,width),(a.imag,delta.imag,height)):
        if abs(step)<1e-12:
            if not 0<=origin<=limit:
                high=-1
        else:
            t0,t1=sorted((-origin/step,(limit-origin)/step))
            low,high=max(low,t0),min(high,t1)
    if low<=high:
        return True
    corners=[0j,complex(width,0),complex(width,height),complex(0,height)]
    return min(distance_to_sheet(a),distance_to_sheet(b),
               *(distance_to_segment(c) for c in corners)) < radius-1e-7
