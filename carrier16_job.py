"""Persistent job settings and geometric preview, using native FreeCAD objects."""
import json
import re
import FreeCAD as App
import Part


from backend.stock import Stock


def show_stock(job, stock):
    for name, value in (("StockMaterial",stock.material), ("StockThicknessMM",stock.thickness),
                        ("DieClearanceMM",stock.clearance)):
        if name not in job.PropertiesList:
            job.addProperty("App::PropertyString", name, "Stock")
            job.setEditorMode(name, 1)
        setattr(job, name, "" if value is None else str(value))


def new_job(doc, drawing, reference, width, height):
    obj = doc.addObject("App::FeaturePython", "Carrier16Job")
    obj.Label = "Carrier 16 setup"
    for name, value in (("DrawingDXF", drawing), ("ReferenceC1M", reference)):
        obj.addProperty("App::PropertyFile", name, "Source")
        setattr(obj, name, str(value))
    obj.addProperty("App::PropertyFile","LayoutFile","Source")
    obj.addProperty("App::PropertyLinkList","NativeFeatures","Source")
    obj.addProperty("App::PropertyBool","UseNativeFeatures","Source")
    for name, value in (("SheetWidth", width), ("SheetHeight", height)):
        obj.addProperty("App::PropertyLength", name, "Stock")
        setattr(obj, name, value)
    obj.addProperty("App::PropertyBool", "UnitlessDXFisMM", "Source")
    obj.addProperty("App::PropertyLinkList", "PreviewObjects", "Review")
    obj.setEditorMode("PreviewObjects", 1)
    show_stock(obj, Stock())
    return obj


def preview(doc, job, text):
    lines = text.splitlines()
    start = lines.index("M61") + 1
    clamps = re.fullmatch(r"\(SET CLAMPS AT ([\d.]+), ([\d.]+)\)",lines[start-3])
    if not clamps:
        raise ValueError("Unrecognised clamp settings.")
    hits = {}
    station = None
    point = None
    modal_x = modal_y = None
    ox = oy = 0.
    phase = 0
    anchors = []
    offsets = [(ox,oy)]
    i = start
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.startswith("G0"):
            break
        if line.startswith(("/", "(")):
            continue
        tool = re.fullmatch(r"T(\d\d)\1M06", line)
        xy = re.fullmatch(r"(?:X(-?[\d.]+))?(?:Y(-?[\d.]+))?", line) if line.startswith(("X","Y")) else None
        if tool:
            station = tool[1]
            modal_x = modal_y = None
        elif xy:
            if xy[1] is not None:
                modal_x = float(xy[1])
            if xy[2] is not None:
                modal_y = float(xy[2])
            if modal_x is None or modal_y is None:
                raise ValueError("Missing initial machine coordinate in preview.")
            point = App.Vector(modal_x-ox, modal_y-oy, 0)
        elif line == "G91" and point is not None:
            anchors.append(point)
            xshift = re.fullmatch(r"G55V11A(-?[\d.]+)", lines[i])
            if not xshift:
                raise ValueError("Unrecognised reposition shift.")
            ox += float(xshift[1])
            i += 1
            lift = re.fullmatch(r"G55V12A([\d.]+)",lines[i])
            if lift:
                oy += float(lift[1])
                i += 1
            if lines[i:i+2] != [("G59P10014" if lift else "G59P10015"),"G90"]:
                raise ValueError("Unrecognised reposition cycle.")
            i += 2
            phase += 1
            offsets.append((ox,oy))
            point = station = None
            modal_x = modal_y = None
        elif line == "M12" and station and point is not None:
            hits.setdefault((phase,station), []).append(point)
            point = None
        else:
            raise ValueError(f"Unrecognised preview instruction {line}.")
    if not hits:
        raise ValueError("No punch hits.")
    for obj in job.PreviewObjects:
        doc.removeObject(obj.Name)
    objects = []
    def show(label, shape):
        item = doc.addObject("Part::Feature", "CarrierPreview")
        item.Label = label
        item.Shape = shape
        objects.append(item)
        return item

    def rectangle(x1,y1,x2,y2):
        return Part.makePolygon([App.Vector(x,y,0) for x,y in
                                 [(x1,y1),(x2,y1),(x2,y2),(x1,y2),(x1,y1)]])
    outline = rectangle(0,0,job.SheetWidth.Value,job.SheetHeight.Value)
    material = getattr(job,"StockMaterial","") or "material unknown"
    thickness = getattr(job,"StockThicknessMM","")
    if thickness and float(thickness)>0:
        blank = Part.Face(outline).extrude(App.Vector(0,0,-float(thickness)))
        body = show(f"Stock · {material} · {thickness} mm", blank)
        if body.ViewObject:
            body.ViewObject.Transparency = 85
    else:
        show(f"Sheet outline · {material} · thickness unknown",outline)
    profile = json.loads(getattr(job,"ProfileSetup","") or "{}")
    for stage,(ox,oy) in enumerate(offsets):
        for idx,x in enumerate(map(float, clamps.groups()),1):
            if profile.get("grip_phases"):
                state = "designated to grip" if idx in profile["grip_phases"][stage] else "rail position only"
                show(f"Phase {stage+1} clamp {idx} outline ({state})",rectangle(x-40-ox,-oy,x+40-ox,8-oy))
            item = show(f"Phase {stage+1} clamp X{x:g}", rectangle(x-115-ox,-oy,x+115-ox,100-oy))
            if item.ViewObject:
                item.ViewObject.LineColor = (1.,.25,.1)
    for stage,point in enumerate(anchors,1):
        show(f"Reposition {stage}",Part.Vertex(point))
        if profile:
            from backend.workholding import HOLD_DOWNS
            for pad,(dx,dy,r) in enumerate(HOLD_DOWNS,1):
                centre = App.Vector(point.x+dx,point.y+dy,0)
                show(f"Reposition {stage} hold-down {pad} outline", Part.makeCircle(r,centre))
    for (stage,station), points in hits.items():
        item = show(f"T{station} • phase {stage+1} • {len(points)} hit centres", Part.makeCompound([Part.Vertex(p) for p in points]))
        if item.ViewObject:
            item.ViewObject.PointSize = 6
    job.PreviewObjects = objects
    doc.recompute()
    return sum(map(len,hits.values()))
