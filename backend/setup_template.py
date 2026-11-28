"""Read reusable setup values without importing drawing entities or punch hits."""
from dataclasses import dataclass
from pathlib import Path
import re

from .layout import Layout, Move
from .machine_profile import PROFILE, grid_number
from .setup_data import parse_setup, validate_clamps
from .stock import Stock, catalogue_near_layout


_NUMBER = r"-?(?:\d+(?:\.\d*)?|\.\d+)"
_XY = re.compile(fr"X({_NUMBER})Y({_NUMBER})")
_SHIFT = re.compile(fr"G55V11A({_NUMBER})")
_LIFT = re.compile(fr"G55V12A({_NUMBER})")
_FIT = re.compile(r"\(FIT (.*?) IN STN T(\d\d)(?: AT ANGLE (\d+(?:\.\d+)?))?\)")


@dataclass(frozen=True)
class Station:
    station: str
    description: str
    raw_angle: float | None
    fitting: tuple | None

    def label(self):
        name = self.description or "unnamed tool"
        angle = f"angle {self.raw_angle:.2f}" if self.raw_angle is not None else "angle omitted"
        return f"T{self.station}  {name} ({angle})"


@dataclass(frozen=True)
class Template:
    sheet: tuple | None
    stock: Stock
    clamps: tuple
    stations: tuple
    moves: tuple
    move_issue: str = ""


def _tool_key(description):
    # Catalogue and post use e.g. "0305" -> "30.5 MM HOLE", "19.5MM ROUND/".
    normalized = description.upper().strip()
    round_tool = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:MM\s*)?(?:ROUND|HOLE)[/\\]?", normalized)
    if round_tool:
        return ("ROUND", float(round_tool[1]))
    return normalized


def _station(station, description, raw, code=None):
    key = _tool_key(description)
    fitting = None
    for tool_id, tool in PROFILE["tools"].items():
        if station not in tool["stations"] or key != _tool_key(tool["description"]):
            continue
        if tool["shape"] == "ROUND":
            axis = 0        # A circular contour is invariant under rotation.
        elif raw is not None:
            axis = tool.get("base_axis", 0) + raw
        elif len(tool["axes"]) == 1:
            axis = tool["axes"][0]
        else:
            break           # The ANCA1 post can omit the station angle.
        if axis in tool["axes"]:
            fitting = (tool_id, axis)
        break
    source = f"{code} · {description}" if code and description else code or description
    return Station(station, source, raw, fitting)


def layout_stations(layout, descriptions):
    return tuple(_station(station, descriptions.get(code, ""), angle, code)
                 for station, (code, angle) in layout.stations.items())


def catalogue_descriptions(path=None):
    return {code: entry[0] for code, entry in (catalogue_near_layout(path) if path else {}).items()}


def _read_moves(body):
    moves = []
    offset_x = offset_y = 0.0
    i = 0
    while i < len(body):
        line = body[i]
        if line != "G91":
            if not (re.fullmatch(fr"(?:X{_NUMBER}(?:Y{_NUMBER})?|Y{_NUMBER}|T(\d\d)\1M06|M12)", line)):
                raise ValueError("Unrecognised NC motion. Reposition settings are unavailable.")
            i += 1
            continue
        anchor = _XY.fullmatch(body[i-1]) if i else None
        shift = _SHIFT.fullmatch(body[i+1]) if i+1 < len(body) else None
        if not anchor or not shift:
            raise ValueError("Incomplete ANCA1 reposition anchor or shift.")
        i += 2
        lift = _LIFT.fullmatch(body[i]) if i < len(body) else None
        if lift:
            if float(lift[1]) != 1:
                raise ValueError("Unsupported reposition lift.")
            i += 1
        cycle = "G59P10014" if lift else "G59P10015"
        if body[i:i+2] != [cycle, "G90"]:
            raise ValueError("Unrecognised ANCA1 reposition cycle.")
        shift_mm = grid_number(-float(shift[1]), "Sheet shift")
        if not shift_mm or len(moves) >= 10:
            raise ValueError("Unsupported number or size of repositions.")
        moves.append(Move(grid_number(float(anchor[1])-offset_x, "Sheet X"),
                          grid_number(float(anchor[2])-offset_y, "Sheet Y"), shift_mm, int(bool(lift))))
        offset_x -= shift_mm
        offset_y += int(bool(lift))
        i += 2
    return tuple(moves)


def read_template(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".lyt":
        layout = Layout.from_bytes(path.read_bytes(), allow_unassigned_sheet=True)
        stations = layout_stations(layout, catalogue_descriptions(path))
        validate_clamps(layout.clamps)
        sheet = layout.sheet if any(layout.sheet) else None
        if sheet:
            for value in sheet:
                grid_number(value, "Sheet dimension")
            if sheet[0] > 999999 or sheet[1] > 1285:
                raise ValueError("Source sheet exceeds the supported setup dimensions.")
        for clamp in layout.clamps:
            grid_number(clamp, "Clamp position")
        return Template(sheet, layout.stock, layout.clamps, stations, tuple(layout.moves))
    if suffix != ".c1m":
        raise ValueError("Choose a Carrier 16 LYT or ANCA1 C1M.")
    lines = path.read_bytes().decode("ascii").strip().splitlines()
    header, clamps, _ = parse_setup(lines)
    for clamp in clamps:
        grid_number(clamp, "Clamp position")
    stations = []
    for idx, line in enumerate(header):
        if not line.startswith("(FIT "):
            continue
        match = _FIT.fullmatch(line)
        if not match:
            raise ValueError("Unrecognised FIT record.")
        desc, station, angle = match.groups()
        load = (int(station)+3) % 16 + 1
        if header[idx-2] != f"/T{load:02d}{load:02d}M06" or any(s.station == station for s in stations):
            raise ValueError(f"Conflicting station declaration at T{station}.")
        stations.append(_station(station, desc, float(angle) if angle is not None else None))
    try:
        moves = _read_moves(lines[len(header)+1:-2])
        issue = ""
    except ValueError as exc:
        moves, issue = (), str(exc)
    return Template(None, Stock(), clamps, tuple(stations), moves, issue)
