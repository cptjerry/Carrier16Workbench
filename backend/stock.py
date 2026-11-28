"""Stock and die selection in the supported Carrier 16 AutoCAM formats."""
from dataclasses import asdict, dataclass
from functools import lru_cache
import math
from pathlib import Path
import struct

UNSET = -1e30
UNSET_TOOL_BITS = 0xF149F2CA


@dataclass(frozen=True)
class Stock:
    material: str = ""
    thickness: float | None = None
    clearance: float | None = None

    def __post_init__(self):
        if not isinstance(self.material, str):
            raise ValueError("Stock material must be text.")
        for value in (self.thickness, self.clearance):
            if value is not None and (type(value) not in (float, int) or not math.isfinite(value) or value < 0):
                raise ValueError("Invalid stock thickness or die clearance.")

    @classmethod
    def from_layout(cls, data):
        material = data[240:261].split(b"\0")[0].decode("cp1252").strip()
        thickness, = struct.unpack_from("<d", data, 277)
        clearance, = struct.unpack_from("<d", data, 665)
        if not math.isfinite(thickness) or not math.isfinite(clearance):
            raise ValueError("Invalid numeric stock field in layout.")
        return cls(material, thickness if thickness > 0 else None,
                   None if clearance == UNSET else max(0.0, clearance))

    def supplement(self, values):
        if not isinstance(values, dict) or set(values) - set(self.fields()):
            raise ValueError("Unknown archive stock field.")
        result = self.fields()
        for field, value in values.items():
            if result[field] not in (None, "") and result[field] != value:
                raise ValueError(f"The matched layout already specifies {field}.")
            result[field] = value
        return Stock(**result)

    def require_complete(self):
        missing = [label for label, present in (("material", self.material.strip()),
                   ("positive thickness", self.thickness), ("die-clearance setting", self.clearance is not None)) if not present]
        if missing:
            raise ValueError("Stock setup incomplete: enter " + ", ".join(missing) + ".")

    def fields(self):
        return asdict(self)


@lru_cache(maxsize=2)
def tool_catalogue(data):
    if len(data) < 10 or struct.unpack_from("<d", data)[0] != 3.0:
        raise ValueError("Unsupported ARTOOLS catalogue.")
    total, = struct.unpack_from("<H", data, 8)
    pos = 10
    tools = {}
    for _ in range(total):
        if pos + 210 > len(data):
            raise ValueError("Truncated tool record.")
        code = data[pos+2:pos+13].split(b"\0")[0].decode("ascii").strip()
        desc = data[pos+13:pos+54].split(b"\0")[0].decode("cp1252").strip().upper()
        count, = struct.unpack_from("<H", data, pos+78)
        end = pos+210+42*count
        if end > len(data) or not code or code in tools:
            raise ValueError("Invalid tool catalogue geometry or duplicate code.")
        slots = []
        for idx in range(5):
            offset = pos+124+4*idx
            bits, = struct.unpack_from("<I", data, offset)
            if bits != UNSET_TOOL_BITS:
                value, = struct.unpack_from("<f", data, offset)
                if not math.isfinite(value):
                    raise ValueError("Invalid catalogue die clearance.")
                slots.append(value)
        primitives = [struct.unpack_from("<H5d", data, pos+210+42*i) for i in range(count)]
        tools[code] = (desc, primitives, slots)
        pos = end
    if pos != len(data):
        raise ValueError("Unexpected trailing tool catalogue bytes.")
    return tools


def catalogue_near_layout(source):
    """Read a locally supplied legacy catalogue when one accompanies the layout."""
    for folder in Path(source).absolute().parents:
        candidate = folder / "ARTOOLS.TOL"
        if candidate.is_file():
            return tool_catalogue(candidate.read_bytes())
    return {}


def check_clearance(requested, options, station):
    if requested is None or requested <= 0 or not options:
        return
    if not any(abs(requested-math.floor(v/0.0001 + 0.5)*0.0001) <= 0.001 + 1e-12 for v in options):
        raise ValueError(f"T{station}: no registered die clearance matches {requested:g} mm.")
