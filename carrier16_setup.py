"""FreeCAD stock, clamp, fitted-station and reposition editor."""
import json

import FreeCAD as App
from PySide import QtWidgets as W
from pathlib import Path

from backend.stock import Stock
from backend.setup_template import catalogue_descriptions, layout_stations, read_template
from carrier16_job import show_stock
from carrier16_paths import choose_path
from backend.machine_profile import JobSetup, PROFILE


def install_setup(job, dimensions, spec):
    setup = JobSetup(spec, dimensions)
    show_stock(job, setup.stock)
    if "ProfileSetup" not in job.PropertiesList:
        job.addProperty("App::PropertyString", "ProfileSetup", "Machine", "Embedded fitted tools, clamps and reposition plan")
        job.setEditorMode("ProfileSetup", 1)
    job.ProfileSetup = json.dumps(spec, sort_keys=True)
    job.SheetWidth, job.SheetHeight = dimensions
    job.ReferenceC1M = ""
    job.LayoutFile = ""


def choose_template_fields(parent, template, filename):
    dialog = W.QDialog(parent)
    dialog.setWindowTitle("Import job settings")
    panel = W.QVBoxLayout(dialog)
    panel.addWidget(W.QLabel(f"Choose settings from {filename}."))
    choices = {}

    def choice(key, text, available=True, checked=True):
        box = W.QCheckBox(text)
        box.setObjectName("import_" + key)
        box.setEnabled(available)
        box.setChecked(checked and available)
        panel.addWidget(box)
        choices[key] = box

    stock = template.stock
    values = []
    if template.sheet:
        values.append("%g × %g mm" % template.sheet)
    if stock.material:
        values.append(stock.material)
    if stock.thickness is not None:
        values.append(f"{stock.thickness:g} mm thick")
    if stock.clearance is not None:
        values.append(f"die-clearance filter {stock.clearance:g} mm")
    choice("stock", "Stock: " + (", ".join(values) or "no values recorded"), bool(values))
    choice("clamps", "Clamp positions: %g, %g mm" % template.clamps)
    choice("stations", f"Replace fitted station list ({len(template.stations)} recorded)", bool(template.stations))
    if template.stations:
        details = []
        for station in template.stations:
            suffix = " — select a tool/axis or mark unused" if not station.fitting else ""
            details.append(station.label() + suffix)
        station_list = W.QListWidget()
        station_list.addItems(details)
        panel.addWidget(station_list)
    choice("moves", f"Replace reposition rows ({len(template.moves)} recorded)", not template.move_issue, False)
    message = template.move_issue or "Reposition rows need matching markers in the current drawing."
    note = W.QLabel("Only recorded fields will be copied. " + message)
    note.setWordWrap(True)
    panel.addWidget(note)
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
    panel.addWidget(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    if dialog.exec_():
        return {key for key, box in choices.items() if box.isChecked()}
    return set()


def setup_dialog(parent, job=None, imported=None):
    pref = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Carrier16")
    default = json.dumps(PROFILE["default_fittings"])
    earlier = json.loads(pref.GetString("FittedTools", default))
    if earlier.get("04") == ["slot-7x15",0]:
        earlier.pop("04")
    spec = (json.loads(job.ProfileSetup) if getattr(job, "ProfileSetup", "") else
            {"clamps": [150, 900], "fittings": json.loads(pref.GetString("FittedToolsV3", json.dumps(earlier))), "moves": []})
    if job and getattr(job,"ProfileSetup","") and "stock" not in spec and spec["fittings"].get("04") == ["slot-7x15",0]:
        spec["fittings"].pop("04")
    from carrier16_layout import layout_settings
    layout = layout_settings(job) if job and not getattr(job,"ProfileSetup","") else None
    if imported is not None and getattr(imported,"SourceLayout",""):
        from base64 import b64decode
        from backend.layout import Layout
        raw = b64decode(imported.SourceLayout,validate=True)
        # Unplaced component libraries may have no assigned sheet.
        import struct
        if all(n>0 for n in struct.unpack_from("<2d",raw,261)+struct.unpack_from("<2d",raw,625)):
            layout = Layout.from_bytes(raw)
    recorded_stations = {}
    if layout:
        source = Path(job.Document.FileName).parent / job.LayoutFile if job and job.LayoutFile else None
        descriptions = catalogue_descriptions(source)
        if imported is not None and getattr(imported, "LegacyToolDescriptions", ""):
            descriptions = json.loads(imported.LegacyToolDescriptions)
        recorded_stations = {item.station: item for item in layout_stations(layout, descriptions)}
        spec["fittings"] = {station: list(item.fitting) for station, item in recorded_stations.items()
                            if item.fitting is not None}
        spec["load_order"] = list(recorded_stations)
        spec["stock"] = layout.stock.fields()
        spec["clamps"] = list(layout.clamps)
        spec["moves"] = [[m.x,m.y,m.shift,m.lift] for m in layout.moves]
        if getattr(job,"ArchiveStockSupplement",""):
            spec["stock"] = layout.stock.supplement(json.loads(job.ArchiveStockSupplement)).fields()
    stock_data = Stock(**spec.get("stock", {}))
    dlg = W.QDialog(parent)
    dlg.setWindowTitle("Carrier 16 machine setup")
    panel = W.QVBoxLayout(dlg)
    import_button = W.QPushButton("Import settings from LYT/C1M…")
    panel.addWidget(import_button)
    tabs = W.QTabWidget()
    panel.addWidget(tabs)
    stock, tools, moves = W.QWidget(), W.QWidget(), W.QWidget()
    for name, page in [("Stock and clamps", stock), ("Fitted tools", tools), ("Repositions", moves)]:
        if page is tools:
            scroll = W.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            tabs.addTab(scroll, name)
        else:
            tabs.addTab(page, name)
    form = W.QFormLayout(stock)
    def mm(label, initial, limit):
        spin = W.QDoubleSpinBox()
        spin.setDecimals(2)
        spin.setRange(0, limit)
        spin.setValue(initial)
        spin.setSuffix(" mm")
        form.addRow(label, spin)
        return spin
    width = mm("Sheet width (X)", job.SheetWidth.Value if job else (layout.sheet[0] if layout else 0), 999999)
    height = mm("Sheet height (Y)", job.SheetHeight.Value if job else (layout.sheet[1] if layout else 0), 1285)
    material = W.QLineEdit(stock_data.material)
    form.addRow("Stock material",material)
    thickness = W.QLineEdit("" if not stock_data.thickness else str(stock_data.thickness))
    thickness.setPlaceholderText("Measured or specified, mm")
    form.addRow("Sheet thickness (mm)",thickness)
    clearance = W.QLineEdit("" if stock_data.clearance is None else str(stock_data.clearance))
    clearance.setPlaceholderText("Blank = unknown, 0 = no filter, positive = match (mm)")
    form.addRow("Die-clearance filter (mm)",clearance)
    c1 = mm("Clamp 1 (X)", spec["clamps"][0], 800)
    c2 = mm("Clamp 2 (X)", spec["clamps"][1], 950)
    c1.setToolTip("Machine rail coordinate, independent of programmed sheet width.")
    c2.setToolTip(c1.toolTip())
    grip = W.QLineEdit(" / ".join(",".join(map(str,p)) for p in spec.get("grip_phases", [])))
    grip.setPlaceholderText("Default, or e.g. 1 / 1,2 for two phases")
    form.addRow("Gripping clamps per phase", grip)
    record = W.QLineEdit(spec.get("shop_record",""))
    confirm = W.QCheckBox("Confirm this setup against the shop record")
    if spec.get("review_reason"):
        why = W.QLabel(spec["review_reason"])
        why.setWordWrap(True)
        form.addRow(why)
        form.addRow("Setup sheet or measurement", record)
        form.addRow(confirm)
    tool_form = W.QFormLayout(tools)
    selectors = {}
    die_entries = {}
    load_order = spec.get("load_order")
    unresolved = "unresolved"

    def set_fitting(combo, fitting, label):
        for index in range(1, combo.count()):
            data = combo.itemData(index)
            if data != unresolved and fitting is not None and json.loads(data) == list(fitting):
                combo.setCurrentIndex(index)
                return
        if label:
            combo.addItem("Resolve: " + label, unresolved)
            combo.setCurrentIndex(combo.count() - 1)
        else:
            combo.setCurrentIndex(0)

    for number in range(1, 17):
        station = f"{number:02d}"
        combo = W.QComboBox()
        combo.setObjectName("station_" + station)
        combo.addItem("Unused", "")
        for code, tool in PROFILE["tools"].items():
            if station not in tool["stations"]:
                continue
            for axis in tool["axes"]:
                text = tool["description"]
                if tool["shape"] in ("SLOT", "RECTANGLE", "SQUARE"):
                    text += f"  ·  {axis}°"
                combo.addItem(text, json.dumps([code, axis]))
        saved = spec["fittings"].get(station)
        recorded = recorded_stations.get(station)
        label = recorded.label() if recorded else str(saved) if saved is not None else ""
        set_fitting(combo, saved, label)
        row = W.QHBoxLayout()
        row.addWidget(combo)
        entry = W.QLineEdit(", ".join(str(v) for v in spec.get("tool_clearances",{}).get(station,[])))
        entry.setPlaceholderText("Registered die clearances (mm), if known")
        combo.currentIndexChanged.connect(lambda _, box=entry: box.clear())
        row.addWidget(entry)
        tool_form.addRow("T"+station, row)
        die_entries[station] = entry
        selectors[station] = combo
    remember = W.QCheckBox("Use these fitted tools for future jobs")
    tool_form.addRow(remember)
    move_panel = W.QVBoxLayout(moves)
    help_text = W.QLabel("Add one row for each REPOSITION point, in punch order. Enter the anchor in sheet coordinates. A negative sheet shift increases subsequent machine X. Lift is 0 or 1 mm.")
    help_text.setWordWrap(True)
    move_panel.addWidget(help_text)
    grid = W.QTableWidget(0, 4)
    grid.setHorizontalHeaderLabels(["Sheet X (mm)", "Sheet Y (mm)", "Sheet shift (mm)", "Lift (mm)"])
    move_panel.addWidget(grid)
    def add_row(values=("", "", "", "0")):
        row = grid.rowCount()
        grid.insertRow(row)
        for column, value in enumerate(values):
            grid.setItem(row, column, W.QTableWidgetItem(str(value)))
    def import_settings():
        nonlocal load_order
        filename = choose_path(dlg, "ImportSettings", "Choose a settings source",
                               "Carrier 16 settings (*.lyt *.LYT *.c1m *.C1M)")
        if not filename:
            return
        try:
            template = read_template(filename)
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(dlg, "Cannot read job settings", str(exc))
            return
        fields = choose_template_fields(dlg, template, Path(filename).name)
        if not fields:
            return
        if "stock" in fields:
            if template.sheet:
                width.setValue(template.sheet[0])
                height.setValue(template.sheet[1])
            if template.stock.material:
                material.setText(template.stock.material)
            if template.stock.thickness is not None:
                thickness.setText(str(template.stock.thickness))
            if template.stock.clearance is not None:
                clearance.setText(str(template.stock.clearance))
        if "clamps" in fields:
            c1.setValue(template.clamps[0])
            c2.setValue(template.clamps[1])
        if "stations" in fields:
            recorded = {item.station: item for item in template.stations}
            load_order = list(recorded)
            for station, combo in selectors.items():
                old = combo.findData(unresolved)
                if old >= 0:
                    combo.removeItem(old)
                item = recorded.get(station)
                set_fitting(combo, item.fitting if item else None, item.label() if item else "")
        if "moves" in fields:
            grid.setRowCount(0)
            for move in template.moves:
                add_row((move.x, move.y, move.shift, move.lift))
        if "stations" in fields and any(item.fitting is None for item in template.stations):
            tabs.setCurrentIndex(1)
    import_button.clicked.connect(import_settings)
    for row in spec["moves"]:
        add_row(row)
    add, remove = W.QPushButton("Add move"), W.QPushButton("Remove selected move")
    add.clicked.connect(lambda: add_row())
    remove.clicked.connect(lambda: grid.removeRow(grid.currentRow()) if grid.currentRow() >= 0 else None)
    actions = W.QHBoxLayout()
    actions.addWidget(add)
    actions.addWidget(remove)
    move_panel.addLayout(actions)
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
    panel.addWidget(buttons)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    while dlg.exec_():
        try:
            pending = ["T" + s for s, box in selectors.items() if box.currentData() == unresolved]
            if pending:
                tabs.setCurrentIndex(1)
                raise ValueError("Choose the fitted tool and axis, or select Unused, for " + ", ".join(pending) + ".")
            fitted = {s: json.loads(box.currentData()) for s, box in selectors.items() if box.currentData()}
            entries = [[float(grid.item(r, c).text()) for c in range(4)] for r in range(grid.rowCount())]
            dims = (width.value(), height.value())
            result = {"clamps": [c1.value(), c2.value()], "fittings": fitted, "moves": entries}
            def optional_number(box):
                return float(box.text()) if box.text().strip() else None
            result["stock"] = Stock(material.text().strip(), optional_number(thickness), optional_number(clearance)).fields()
            ratings = {s:[float(v.strip()) for v in box.text().split(",")] for s,box in die_entries.items()
                       if s in fitted and box.text().strip()}
            if ratings:
                result["tool_clearances"] = ratings
            if grip.text().strip():
                result["grip_phases"] = [[int(i.strip()) for i in row.split(",")] for row in grip.text().split("/")]
            if load_order is not None:
                result["load_order"] = [s for s in load_order if s in fitted]
                result["load_order"].extend(sorted(set(fitted)-set(result["load_order"])))
            if spec.get("review_reason"):
                result["review_reason"] = spec["review_reason"]
                original = {k:v for k,v in spec.items() if k != "shop_record"}
                if confirm.isChecked():
                    if not record.text().strip():
                        raise ValueError("Enter the supporting shop record or measurements.")
                    result["shop_record"] = record.text().strip()
                elif result == original and dims == (job.SheetWidth.Value,job.SheetHeight.Value):
                    result["shop_record"] = spec.get("shop_record","")
            unchanged = (job is not None and result == spec
                         and dims == (job.SheetWidth.Value, job.SheetHeight.Value))
            if not unchanged:
                JobSetup(result, dims)
            if remember.isChecked():
                pref.SetString("FittedToolsV3", json.dumps(fitted))
            return None if unchanged else (dims, result)
        except (ValueError, AttributeError) as exc:
            W.QMessageBox.warning(parent, "Check machine setup", str(exc))
    return None
