"""Serialise selected planar FreeCAD wires in job order for the existing planner."""
import math


def xy(v):
    if abs(v.z)>1e-7:
        raise ValueError("Place native punch geometry on the global XY plane.")
    return [v.x,v.y]


def records(objects):
    if not objects:
        raise ValueError("Select punch geometry in machining order.")
    result=[]
    for obj in objects:
        if not hasattr(obj,"Shape") or obj.Shape.isNull():
            raise ValueError(f"{obj.Label} has no geometry.")
        shape=obj.Shape.copy()
        # A sketch in a transformed Part or Body can have a parent placement.
        shape.Placement=obj.getGlobalPlacement().multiply(obj.Placement.inverse()).multiply(shape.Placement)
        layer=getattr(obj,"CarrierLayer","") or "0"
        if shape.Solids or shape.Faces:
            raise ValueError(f"{obj.Label}: select planar punch wires or a sketch.")
        if not shape.Edges:
            if len(shape.Vertexes)!=1:
                raise ValueError("Point operation needs one vertex.")
            result.append(["POINT",layer,xy(shape.Vertexes[0].Point)])
            continue
        wires=list(shape.Wires)
        grouped=sum(len(w.Edges) for w in wires)
        if grouped != len(shape.Edges):
            # An isolated Part circle may be a single edge with no owning wire.
            if not wires and len(shape.Edges)==1:
                import Part
                wires=[Part.Wire(shape.Edges)]
            else:
                raise ValueError(f"{obj.Label}: join open edges into closed wires.")
        for wire in wires:
            edges=wire.OrderedEdges
            if not wire.isClosed():
                raise ValueError(f"{obj.Label}: open contour.")
            if len(edges)==1 and edges[0].Curve.TypeId=="Part::GeomCircle":
                circle=edges[0].Curve
                if abs(abs(circle.Axis.z)-1)>1e-9:
                    raise ValueError("Round punch must be in the XY plane.")
                result.append(["CIRCLE",layer,[*xy(circle.Center),circle.Radius]])
                continue
            pts=[]
            for edge in edges:
                start=edge.valueAt(edge.FirstParameter)
                end=edge.valueAt(edge.LastParameter)
                if edge.Orientation=="Reversed":
                    start,end=end,start
                a,b=xy(start),xy(end)
                curve=edge.Curve
                if curve.TypeId=="Part::GeomCircle":
                    mid=xy(edge.valueAt((edge.FirstParameter+edge.LastParameter)/2))
                    if abs(abs(curve.Axis.z)-1)>1e-9 or abs(edge.Length/curve.Radius-math.pi)>1e-7:
                        raise ValueError("Only semicircular slot ends are supported.")
                    cross=(mid[0]-a[0])*(b[1]-a[1])-(mid[1]-a[1])*(b[0]-a[0])
                    bulge=1 if cross>0 else -1
                elif curve.TypeId=="Part::GeomLine":
                    bulge=0
                else:
                    raise ValueError(f"Unsupported curve {curve.TypeId}.")
                pts.append([a[0],a[1],bulge])
            result.append(["POLY",layer,pts])
    return result
