"""Open local Carrier layouts as FreeCAD drawings."""
from base64 import b64encode
from collections import Counter
import json
from pathlib import Path

import FreeCAD as App
import Part
from backend.layout import Layout
from backend.layout_geometry import Drawing,code,direction,unpack
from backend.stock import Stock, catalogue_near_layout
from carrier16_job import show_stock

def layout_settings(job):
    if job.LayoutFile:
        path = Path(job.LayoutFile)
        return Layout(path if path.is_absolute() else Path(job.Document.FileName).parent / path)
    return None


def note(obj,name,value):
    obj.addProperty("App::PropertyString",name,"AutoCAM")
    setattr(obj,name,value)
    obj.setEditorMode(name,1)


def v(z):
    return App.Vector(z.real,z.imag,0)


def arc_shape(centre,r,a,b,ex,ey):
    def point(t):
        u=r*direction(t)
        return v(centre+u.real*ex+u.imag*ey)
    sweep=(b-a)%360
    if abs(sweep)<1e-8:
        return Part.makeCircle(r,v(centre))
    return Part.Arc(point(a),point(a+sweep/2),point(b)).toShape()


def guides(drawing):
    edges=[Part.makeLine(v(a),v(b)) for a,b in drawing.lines if abs(a-b)>1e-8]
    edges.extend(arc_shape(*row) for row in drawing.arcs if row[1]>1e-8)
    return edges


def tool_shape(hit,table):
    tool,origin,ex,ey=hit
    def at(x,y):
        return v(origin+x*ex+y*ey)
    if tool not in table:
        return Part.Vertex(v(origin)),False
    desc,outline,_=table[tool]
    if "STAMP" in desc:
        return Part.Vertex(v(origin)),True
    edges=[]
    for tag,x,y,r,u,w in outline:
        if tag==1:
            if abs(complex(x-u,y-w))>1e-7:
                edges.append(Part.makeLine(at(x,y),at(u,w)))
        elif tag==4 and r>0:
            edges.append(Part.makeCircle(r,at(x,y)))
        elif tag==3 and r>0:
            edges.append(arc_shape(origin+x*ex+y*ey,r,u,w,ex,ey))
        else:
            return Part.Vertex(v(origin)),False
    if len(edges)==1:
        return edges[0],True
    if not edges:
        return Part.Vertex(v(origin)),False
    wires=Part.sortEdges(edges)
    return Part.makeCompound([Part.Wire(wire) for wire in wires]),True


def add_shape(doc,group,label,shapes):
    if not shapes:
        return None
    item=doc.addObject("Part::Feature","LayoutGeometry")
    item.Label=label
    item.Shape=shapes[0] if len(shapes)==1 else Part.makeCompound(shapes)
    group.addObject(item)
    return item


def raw_geometry(doc,group,drawing,table,rows,library=False):
    outline=guides(drawing)
    fallback=set()
    flat=[]
    stations={c:s for s,c,_,_ in rows}
    for i,hit in enumerate(drawing.hits,1):
        tool,p,_,_=hit
        shape,complete=tool_shape(hit,table)
        if not complete:
            fallback.add(tool)
        if library:
            flat.append(shape)
        else:
            s=stations.get(tool)
            label=f"{i:04}  "+(f"T{s}  " if s else "")+tool
            item=add_shape(doc,group,label,[shape])
            if not complete:
                item.Label+=" (centre only)"
            elif s and "STAMP" in table[tool][0]:
                item.addProperty("App::PropertyString","CarrierLayer","Carrier 16")
                item.CarrierLayer=f"T{s}_STAMP_20X20" if tool in ("219","220") else ""
    add_shape(doc,group,"Component geometry" if library else "Layout lines and arcs",outline+flat)
    for p,lines in drawing.annotations:
        label=doc.addObject("App::Annotation","LayoutNote")
        label.Label="Layout annotation"
        label.LabelText=lines or [" "]
        label.Position=v(p)
        group.addObject(label)
    return fallback


def open_layout(path):
    path=Path(path)
    data=path.read_bytes()
    drawing=Drawing(data)
    rows=Layout.station_table(data)
    table = catalogue_near_layout(path)
    doc = App.newDocument("AutoCAMLayout")
    try:
        doc.Label=path.stem
        group=doc.addObject("App::DocumentObjectGroup","AutoCAMLayout")
        group.Label="Layout drawing"
        note(group,"LayoutName",code(data,8))
        note(group,"LayoutRevision",str(unpack(data,0,"d")[0]))
        note(group,"SheetDimensionsMM"," × ".join(f"{n:g}" for n in unpack(data,261,"2d")))
        note(group,"ClampPositionsMM",", ".join(f"{n:g}" for n in unpack(data,625,"2d")))
        show_stock(group,Stock.from_layout(data))
        note(group,"StationTable",json.dumps(rows))
        # Keep the original bytes for later recovery of unplaced components.
        note(group,"SourceLayout",b64encode(data).decode())
        group.setEditorMode("SourceLayout",2)
        descriptions = {code: table[code][0] for _, code, _, _ in rows if code in table}
        if descriptions:
            note(group, "LegacyToolDescriptions", json.dumps(descriptions))
            group.setEditorMode("LegacyToolDescriptions", 2)
        expected=Counter({c:n for _,c,_,n in rows})
        placed=Counter(c for c,_,_,_ in drawing.hits)
        if expected!=placed:
            note(group,"PlacedToolCounts",json.dumps(dict(placed),sort_keys=True))
        imported=len(drawing.hits)
        fallback=raw_geometry(doc,group,drawing,table,rows)
        status=f"Drawing imported · {imported} placed tool centres. Use New punch job to plan selected features."
        if not any(drawing.root) and drawing.parts:
            status=f"Component library · {len(drawing.parts)} definitions, no placed sheet job."
            for i,(name,lists) in enumerate(drawing.parts.items()):
                drawing.render(lists)
                sub=doc.addObject("App::DocumentObjectGroup","Component")
                sub.Label=name
                group.addObject(sub)
                fallback.update(raw_geometry(doc,sub,drawing,table,rows,True))
                sub.Visibility=(i==0)
        if expected!=placed and any(drawing.root):
            status+=" Placed feature counts differ from the saved station tally."
        if fallback:
            note(group,"CentreOnlyTools",", ".join(sorted(fallback)))
        if drawing.unhandled:
            note(group,"AdditionalEntityTypes",str(dict(drawing.unhandled)))
        note(group,"ImportStatus",status)
        doc.recompute()
        return doc,group
    except Exception:
        if doc is not None:
            App.closeDocument(doc.Name)
        raise


# FreeCAD File → Open entry point.
def open(filename):
    doc,_=open_layout(filename)
    return doc


def insert(filename,docname):
    raise ValueError("Open the LYT as its own document using File → Open or Carrier 16 → Open LYT.")
