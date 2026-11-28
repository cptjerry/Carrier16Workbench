import json
import os
import subprocess
import tempfile
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtWidgets
from carrier16_job import new_job, preview
from carrier16_paths import choose_path
from carrier16_worker import ConverterWorker
from backend.publish import check_new_program

ROOT = Path(__file__).resolve().parent
CONVERTER = ROOT / "backend/carrier.py"
PYTHON = ("py", "-3") if os.name == "nt" else ("python3",)
worker = ConverterWorker([*PYTHON, "-u", str(CONVERTER), "--worker"])


def preload_converter():
    worker.start()


def current():
    doc = App.ActiveDocument
    jobs = [o for o in doc.Objects if 'ReferenceC1M' in o.PropertiesList and 'PreviewObjects' in o.PropertiesList] if doc else []
    if len(jobs) != 1:
        raise ValueError("Choose Carrier 16 → New punch job first. For an imported drawing select the individual punch features, then choose Selected FreeCAD punch geometry.")
    return doc, jobs[0]


def setup():
    source,ok = QtWidgets.QInputDialog.getItem(Gui.getMainWindow(),"New punch job","Drawing source",
        ["DXF file","Selected FreeCAD punch geometry"],1 if Gui.Selection.getSelection() else 0,False)
    if ok:
        configure(source=="Selected FreeCAD punch geometry")


def configure(native):
    from carrier16_setup import install_setup, setup_dialog
    from carrier16_native import records
    objects = Gui.Selection.getSelection() if native else []
    if native:
        if not objects or any(not hasattr(o,"Shape") or hasattr(o,"Group") for o in objects):
            raise ValueError("Select individual punch circles, closed punch contours, or operation points in the Model tree. Clear sheet outlines, layer folders, dimensions and notes from the selection.")
        records(objects)
        if any("PreviewObjects" in o.PropertiesList for o in App.ActiveDocument.Objects):
            raise ValueError("Use Job setup → Replace punch features in selection order to update this job.")

    drawing = "" if native else choose_path(Gui.getMainWindow(), "OpenDXF", "Select source DXF", "DXF (*.dxf *.DXF)")
    if not native and not drawing:
        return
    imported = App.ActiveDocument.getObject("AutoCAMLayout") if native else None
    result = setup_dialog(Gui.getMainWindow(), imported=imported)
    if not result:
        return
    dims, spec = result
    doc = App.ActiveDocument if native else App.newDocument("Carrier16")
    obj = new_job(doc, drawing, "", *dims)
    install_setup(obj, dims, spec)
    obj.UseNativeFeatures=native
    if native:
        set_features(obj,objects)
    doc.recompute()
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(obj)


def edit_setup():
    from carrier16_setup import install_setup, setup_dialog
    doc, job = current()
    if getattr(job,"RecordedLayout","") or getattr(job,"EmbeddedLYT","") and not getattr(job,"ProfileSetup",""):
        raise ValueError("Reopen the source layout to build a new punch job for this archived document.")
    result = setup_dialog(Gui.getMainWindow(), job)
    if result:
        doc.openTransaction("Set independent Carrier 16 setup")
        try:
            install_setup(job, *result)
            doc.recompute()
        except Exception:
            doc.abortTransaction()
            raise
        doc.commitTransaction()


def complete_stock():
    from backend.layout import Layout
    from backend.stock import Stock
    from carrier16_job import show_stock
    doc, job = current()
    if getattr(job,"ProfileSetup","") or getattr(job,"RecordedLayout",""):
        return edit_setup()
    stock = Stock()
    from carrier16_layout import layout_settings
    layout = layout_settings(job)
    if layout:
        stock = layout.stock
    prior = json.loads(getattr(job,"ArchiveStockSupplement","") or "{}")
    values = {}
    for key, label in (("material","Stock material"), ("thickness","Sheet thickness (mm)"),
                       ("clearance","Die-clearance filter (mm; 0 disables matching)")):
        if getattr(stock,key) not in (None, ""):
            continue
        entry, ok = QtWidgets.QInputDialog.getText(Gui.getMainWindow(),"Complete archived stock", label,
                                                   text=str(prior.get(key,"")))
        if not ok:
            return
        values[key] = entry.strip() if key=="material" else float(entry)
    result = stock.supplement(values)
    result.require_complete()
    doc.openTransaction("Complete archived stock")
    try:
        if "ArchiveStockSupplement" not in job.PropertiesList:
            job.addProperty("App::PropertyString","ArchiveStockSupplement","Stock")
            job.setEditorMode("ArchiveStockSupplement",1)
        job.ArchiveStockSupplement = json.dumps(values)
        show_stock(job,result)
        doc.recompute()
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()


def set_features(job,objects):
    from carrier16_native import records
    if any(obj in job.PreviewObjects or obj==job for obj in objects):
        raise ValueError("Select source geometry, excluding job and preview objects.")
    records(objects)
    for obj in objects:
        if "CarrierLayer" not in obj.PropertiesList:
            obj.addProperty("App::PropertyString","CarrierLayer","Carrier 16",
                            "Operation designation; empty for automatic tool matching.")
    job.NativeFeatures = objects
    job.UseNativeFeatures = True


def update_features():
    _,job=current()
    if "NativeFeatures" not in job.PropertiesList:
        raise ValueError("Create a new native job for this older document.")
    set_features(job,Gui.Selection.getSelection())


def preview_text(job):
    return _post(job, Path("PREVIEW.C1M"), review_only=True)


def generate(job, dest):
    dest = Path(dest)
    check_new_program(dest)
    _post(job, dest, review_only=False)


def _post(job, dest, review_only):
    if getattr(job, "RecordedLayout", "") or getattr(job, "EmbeddedLYT", "") and not getattr(job, "ProfileSetup", ""):
        raise ValueError("This document uses an archive-specific job. Reopen the source layout and create a new punch job.")
    from carrier16_native import records
    def location(value):
        path=Path(value)
        if not value:
            return value
        if not path.is_absolute() and job.Document.FileName:
            path = Path(job.Document.FileName).parent / path
        return str(path.absolute())
    with tempfile.TemporaryDirectory() as tmp:
        drawing = location(job.DrawingDXF)
        native = getattr(job, "UseNativeFeatures", False)
        if native:
            source = Path(tmp) / "features.json"
            source.write_text(json.dumps(records(job.NativeFeatures)), encoding="utf-8")
            drawing = str(source)
        cmd = ["convert", drawing, str(dest.absolute()),
                        "--sheet", str(job.SheetWidth.Value), str(job.SheetHeight.Value)]
        if native:
            cmd.append("--native-features")
        if getattr(job, "ProfileSetup", ""):
            config = Path(tmp) / "setup.json"
            config.write_text(job.ProfileSetup, encoding="utf-8")
            cmd.extend(["--profile-job", str(config)])
        else:
            cmd.extend(["--setup", location(job.ReferenceC1M)])
            if getattr(job, "ArchiveStockSupplement", ""):
                patch = Path(tmp)/"stock.json"
                patch.write_text(job.ArchiveStockSupplement, encoding="utf-8")
                cmd.extend(["--stock-supplement",str(patch)])
            if getattr(job, "LayoutFile", ""):
                cmd.extend(["--layout", location(job.LayoutFile)])
        if job.UnitlessDXFisMM:
            cmd.append("--unitless-mm")
        if review_only:
            cmd.append("--review-only")
        if worker.ready():
            return worker.convert(cmd)
        return execute([*PYTHON, str(CONVERTER), *cmd])


def execute(cmd):
    result = subprocess.run(cmd,capture_output=True,text=True,errors="replace",timeout=120)
    if result.returncode:
        raise ValueError(result.stderr.strip() or result.stdout.strip() or "Conversion failed.")
    return result.stdout


def review():
    doc, job = current()
    text = preview_text(job)
    doc.openTransaction("Update punch preview")
    try:
        count = preview(doc,job,text)
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
    Gui.activeDocument().activeView().viewTop()
    Gui.activeDocument().activeView().fitAll()
    App.Console.PrintMessage(f"Carrier 16 preview: {count} planned hit centres.\n")


def export():
    _,job = current()
    out = choose_path(Gui.getMainWindow(), "ExportC1M", "Write new program (1–8 letters or digits)",
                      "Carrier programs (*.C1M *.c1m)", mode="save", new_file=True)
    if out:
        path=Path(out)
        if not path.suffix:
            path=path.with_suffix(".C1M")
        generate(job,path)
        QtWidgets.QMessageBox.information(Gui.getMainWindow(),"Carrier 16",f"Generated {path}")


class Command:
    def __init__(self,label,action,needs_job=False):
        self.label,self.action=label,action
        self.needs_job=needs_job

    def IsActive(self):
        if not self.needs_job:
            return True
        doc=App.ActiveDocument
        return bool(doc and any("PreviewObjects" in o.PropertiesList and "ReferenceC1M" in o.PropertiesList for o in doc.Objects))


    def GetResources(self):
        return {"MenuText":self.label,"ToolTip":self.label}

    def Activated(self):
        try:
            self.action()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(Gui.getMainWindow(),"Carrier 16",str(exc))


def assign_operation():
    objs=Gui.Selection.getSelection()
    _,job=current()
    if not objs or any(o not in getattr(job,"NativeFeatures",[]) or "CarrierLayer" not in o.PropertiesList for o in objs):
        raise ValueError("Select individual punch features already linked to this job. To link a new selection, choose Job setup → Replace punch features in selection order.")
    choices=["Automatic fitted tool","Edge notch","Round enlargement","Sheet reposition",
             "Top stamp T14 (20 x 20 mm)","Stamp T15 (20 x 20 mm)"]
    values=["0","EDGE_NOTCH","ROUND_ENLARGE","REPOSITION","T14_STAMP_20X20","T15_STAMP_20X20"]
    choice,ok=QtWidgets.QInputDialog.getItem(Gui.getMainWindow(),"Punch operation","Apply to selected features",choices,0,False)
    if ok:
        for obj in objs:
            obj.CarrierLayer=values[choices.index(choice)]


def import_layout():
    from carrier16_layout import open_layout
    path = choose_path(Gui.getMainWindow(), "OpenLYT", "Open AutoCAM layout", "AutoCAM layouts (*.LYT *.lyt)")
    if path:
        doc,obj=open_layout(path)
        Gui.activeDocument().activeView().viewTop()
        Gui.activeDocument().activeView().fitAll()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(obj)
        group=doc.getObject("AutoCAMLayout")
        Gui.getMainWindow().statusBar().showMessage(group.ImportStatus,15000)


def job_setup():
    _,job=current()
    actions={"Stock, clamps, fitted tools and repositions":edit_setup}
    if getattr(job,"UseNativeFeatures",False):
        actions["Replace punch features in selection order"]=update_features
        actions["Assign operation to selected punch features"]=assign_operation
    if not getattr(job,"ProfileSetup",""):
        actions["Complete missing archived stock fields"]=complete_stock
    choice,ok=QtWidgets.QInputDialog.getItem(Gui.getMainWindow(),"Job setup","Job setting",list(actions),0,False)
    if ok:
        actions[choice]()


def transfer():
    from carrier16_transfer import open_dialog
    open_dialog(Gui.getMainWindow(),ROOT)


def register():
    items=[
        ("Carrier16_Setup","New punch job…",setup),
        ("Carrier16_OpenLYT","Open LYT…",import_layout),
        ("Carrier16_EditSetup","Job setup…",job_setup),
        ("Carrier16_Review","Preview punches",review),
        ("Carrier16_Export","Export C1M…",export),
        ("Carrier16_RS232","RS-232 transfer…",transfer),
    ]
    for name,label,action in items:
        Gui.addCommand(name,Command(label,action,action in (job_setup,review,export)))
    return [name for name,_,_ in items]
