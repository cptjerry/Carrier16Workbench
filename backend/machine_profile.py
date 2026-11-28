"""Carrier 16 fitted tools, explicit job setup and stock settings."""
import json
import math
from pathlib import Path

if __package__:
    from .stock import Stock, check_clearance
    from .layout import Move
    from .setup_data import PREAMBLE, CLAMP_LOAD, validate_clamps
else:
    from stock import Stock, check_clearance
    from layout import Move
    from setup_data import PREAMBLE, CLAMP_LOAD, validate_clamps

PROFILE = json.loads((Path(__file__).resolve().parents[1] / "profiles" / "carrier16.json").read_text())


def fitted_slot_axis(layout, station, width, length, header_angle):
    if not layout or not layout.slot or station != "04":
        return None
    code, raw = layout.slot
    if header_angle is not None and float(header_angle) != raw:
        return None
    for tool in PROFILE["tools"].values():
        if (tool["shape"] == "SLOT" and station in tool["stations"]
                and (width, length) == (tool["short"], tool["long"])
                and tool["description"] == code + " SLOT" and raw in tool["axes"]):
            return raw
    return None


def grid_number(value, label):
    if type(value) not in (float, int) or not math.isfinite(value) or abs(round(value, 2)-value) > 1e-8:
        raise ValueError(f"{label} must be a finite number to 0.01 mm.")
    return round(float(value), 2)


class JobSetup:
    """Independent job setup. Tool and move choices are embedded in the FCStd."""
    def __init__(self, spec, sheet):
        required = {"clamps", "fittings", "moves"}
        optional = {"stock", "tool_clearances", "grip_phases", "load_order", "edge_stamp_top_mm", "review_reason", "shop_record"}
        if not isinstance(spec, dict) or not required <= set(spec) <= required | optional:
            raise ValueError("Job setup requires clamps, fittings and moves.")
        self.stock = Stock(**spec.get("stock", {}))
        ratings = spec.get("tool_clearances", {})
        if not isinstance(ratings, dict) or not isinstance(spec["fittings"], dict) or set(ratings) - set(spec["fittings"]):
            raise ValueError("Register die clearance values only for fitted tools.")
        for station, values in ratings.items():
            if not isinstance(values, list) or len(values)>5 or any(type(v) not in (int,float) or not math.isfinite(v) or v<0 for v in values):
                raise ValueError(f"Enter up to five nonnegative die clearances for T{station}.")
            check_clearance(self.stock.clearance, values, station)
        if "stock" not in spec and spec["fittings"].get("04") == ["slot-7x15", 0]:
            raise ValueError("Re-select the fitted T04 axis and stock in Edit setup; the former horizontal assumption was withdrawn.")
        self.sheet = tuple(grid_number(v, "Sheet dimension") for v in sheet)
        width, height = self.sheet
        if not 0 < height <= 1285 or width <= 0:
            raise ValueError("Enter measured positive stock dimensions within Y travel.")
        if not isinstance(spec["clamps"], list) or len(spec["clamps"]) != 2:
            raise ValueError("Enter two clamp settings.")
        self.clamps = tuple(grid_number(v, "Clamp setting") for v in spec["clamps"])
        validate_clamps(self.clamps)
        c1, c2 = self.clamps
        self.header = [*PREAMBLE, f"(SET CLAMPS AT {c1}, {c2})", *CLAMP_LOAD]
        self.rounds, self.stamps, self.shapes = {}, {}, []
        fittings = spec["fittings"]
        if not isinstance(fittings, dict) or not fittings:
            raise ValueError("Select the tools fitted for this job.")
        order = spec.get("load_order", sorted(fittings))
        if not isinstance(order,list) or len(order) != len(fittings) or set(order) != set(fittings):
            raise ValueError("Tool load order must list each fitted station once.")
        self.review_reason = spec.get("review_reason", "")
        self.shop_record = spec.get("shop_record", "")
        if not isinstance(self.review_reason,str) or not isinstance(self.shop_record,str):
            raise ValueError("Setup evidence must be text.")
        if spec.get("edge_stamp_top_mm", 0) != 0:
            raise ValueError("Stamp footprints must fit within the stock in this version.")
        for station in order:
            fitting = fittings[station]
            if not isinstance(fitting, list) or len(fitting) != 2 or not isinstance(fitting[0], str):
                raise ValueError(f"Invalid fitting for T{station}.")
            code, axis = fitting
            tool = PROFILE["tools"].get(code)
            if not tool or station not in tool["stations"] or type(axis) not in (int,float) or axis not in tool["axes"]:
                raise ValueError(f"Unsupported tool or fitted axis at T{station}.")
            kind, w, h = tool["shape"], tool["short"], tool["long"]
            if kind == "ROUND":
                if w in self.rounds:
                    raise ValueError(f"Select a single station for the {w:g} mm round punch.")
                self.rounds[w] = station
            elif kind == "STAMP":
                self.stamps[station] = (w, h)
            else:
                self.shapes.append((kind, w, h, axis, station))
            # The 16-station load position is four stations ahead.
            load = (int(station) - 1 + 4) % 16 + 1
            key_angle = axis - tool.get("base_axis", 0)
            angle = f" AT ANGLE {key_angle:.2f}" if key_angle else ""
            self.header.extend([f"/T{load:02d}{load:02d}M06", "/M0",
                                f"(FIT {tool['description']} IN STN T{station}{angle})"])
        if not isinstance(spec["moves"], list) or len(spec["moves"]) > 10:
            raise ValueError("Enter up to ten reposition rows in punch order.")
        self.moves = []
        ox = oy = 0.0
        grips = spec.get("grip_phases")
        if grips is not None and (not isinstance(grips,list) or len(grips) != 1 + len(spec["moves"])):
            raise ValueError("List gripping clamp indices once per phase, including the initial phase.")
        self.grip_phases = grips
        self.check_grip(ox, 0, bool(spec["moves"]))
        for row in spec["moves"]:
            if not isinstance(row, list) or len(row) != 4:
                raise ValueError("A move needs sheet X, sheet Y, sheet shift and lift (0 or 1).")
            move = Move(*(grid_number(v, "Reposition value") for v in row))
            if move.shift == 0 or move.lift not in (0, 1):
                raise ValueError("Reposition requires a nonzero shift and a lift of 0 or 1.")
            for x, y in [(move.x+ox, move.y+oy), (move.x+ox-move.shift, move.y+oy+move.lift)]:
                if not (-15 <= x <= 1285 and -15 <= y <= 1285):
                    raise ValueError("Reposition endpoint outside machine travel.")
            ox -= move.shift
            oy += move.lift
            self.check_grip(ox, len(self.moves)+1, True)
            self.moves.append(move)
        if width > 1285 and not self.moves:
            raise ValueError("Wide stock requires a reposition plan.")

    def check_grip(self, offset, phase, moving):
        # Every rail setting remains a collision obstacle, including parked clamps.
        full = {i for i,c in enumerate(self.clamps,1) if 40 <= c-offset <= self.sheet[0]-40}
        if self.grip_phases is None:
            if (moving and full != {1,2}) or not full:
                raise ValueError("Check workholding: a required clamp outline is outside the sheet.")
            return
        active = self.grip_phases[phase]
        if (not isinstance(active,list) or not active or any(type(i) is not int or i not in (1,2) for i in active)
                or len(set(active)) != len(active) or not set(active) <= full):
            raise ValueError("A designated gripping clamp lacks full sheet overlap in this phase.")
