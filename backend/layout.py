"""Read the two Carrier 16 layout revisions used by the importer."""
from collections import Counter
import hashlib
import math
import re
import struct
from dataclasses import dataclass
from pathlib import Path


if __package__:
    from .stock import Stock
else:
    from stock import Stock


@dataclass(frozen=True)
class Move:
    x: float
    y: float
    shift: float
    lift: float

    def lines(self, ox, oy):
        def n(v):
            return f"{v:.2f}".rstrip("0")
        result = [f"X{n(self.x+ox)}Y{n(self.y+oy)}", "G91", "G55V11A"+n(-self.shift)]
        if self.lift:
            result += ["G55V12A"+n(self.lift), "G59P10014"]
        else:
            result.append("G59P10015")
        return result + ["G90"]


class Layout:
    def __init__(self, filename):
        self._read(Path(filename).read_bytes())

    @classmethod
    def from_bytes(cls, data, *, allow_unassigned_sheet=False):
        layout = cls.__new__(cls)
        layout._read(data, allow_unassigned_sheet=allow_unassigned_sheet)
        return layout

    def _read(self, b, *, allow_unassigned_sheet=False):
        if (len(b)<1100 or b[-36:-25] != b"Carrier 16\0" or
                struct.unpack_from("<d",b)[0] not in (3.05,10.05)):
            raise ValueError("Unsupported layout revision or machine.")
        self.layout_digest = hashlib.sha256(b).hexdigest()
        self.program_digest = None
        self.name = b[8:19].split(b"\0")[0].decode("ascii").strip()
        self.sheet = struct.unpack_from("<2d",b,261)
        self.clamps = struct.unpack_from("<2d",b,625)
        has_sheet = all(math.isfinite(v) and v > 0 for v in self.sheet)
        if not (has_sheet or (allow_unassigned_sheet and self.sheet == (0, 0))) or not all(
                math.isfinite(v) and v > 0 for v in self.clamps):
            raise ValueError("Invalid layout dimensions or clamps.")
        self.moves = []
        ended = False
        for i in range(10):
            x,y,shift,lift,reserved = struct.unpack_from("<5d",b,len(b)-438+i*40)
            if (x,y,shift,reserved)==(0,0,0,0) and lift in (0,1):
                ended=True
                continue
            if ended or reserved or lift not in (0,1) or not shift or not all(
                    math.isfinite(v) and abs(round(v,2)-v)<1e-7 for v in (x,y,shift)):
                raise ValueError("Unknown layout reposition record.")
            self.moves.append(Move(x,y,shift,lift))
        records = self.station_table(b)
        self.stations = {station: (code, angle) for station,code,angle,hits in records}
        self.station_hits = {s:n for s,_,_,n in records}
        self.stock = Stock.from_layout(b)
        code, angle = self.stations.get("04", ("", None))
        self.slot = (code.upper(), angle) if code.upper() in ("5 X 25MM","7 X 15MM") else None
        code, angle = self.stations.get("13", ("", None))
        self.rect_angle = angle if code == "523" else None

    @staticmethod
    def station_table(data):
        if len(data) < 1100:
            raise ValueError("Truncated Carrier layout.")
        end = len(data)-438
        records = []
        while len(records) < 16 and end >= 56:
            node = data[end-50:end]
            code = node[:11]
            if not re.fullmatch(rb"[ -~]{1,10}\x00+", code) or not code.rstrip(b"\0 "):
                break
            angle, a, c = struct.unpack_from("<dhh", node, 16)
            hits, nxt, prev = struct.unpack_from("<III", node, 38)
            if a != c or not 0 <= a < 16 or not math.isfinite(angle):
                raise ValueError("Invalid Carrier layout station record.")
            records.append((f"{a+1:02d}",code.rstrip(b"\0 ").decode(),angle,hits,nxt,prev))
            end -= 50
            if not prev:
                break
        if not records and struct.unpack_from("<H", data, end-56)[0] == 1 and struct.unpack_from("<I", data, end-54)[0] and data[end-8:end] == bytes(8):
            raise ValueError("Invalid single station record.")
        records.reverse()
        state, head = struct.unpack_from("<HI", data, end-6)
        addresses = [head] + [r[4] for r in records[:-1]]
        if (state != int(bool(records)) or bool(head) != bool(records)
                or len({r[0] for r in records}) != len(records)
                or (records and (records[-1][4] or 0 in addresses or len(set(addresses)) != len(records)
                    or [r[5] for r in records] != [0]+addresses[:-1]))):
            raise ValueError("Broken Carrier layout station chain.")
        return [r[:4] for r in records]

    def check(self, reference, clamps):
        self.program_digest = None
        data = Path(reference).read_bytes()
        lines = data.decode("ascii").strip().splitlines()
        if lines[0].upper()!=f"({self.name.upper()})" or tuple(clamps)!=self.clamps:
            raise ValueError("Layout job ID or clamp settings disagree with reference.")
        if hasattr(self, "station_hits"):
            counts = Counter()
            station = None
            for line in lines:
                select = re.fullmatch(r"T(\d\d)\1M06", line)
                if select:
                    station = select[1]
                elif line == "M12":
                    counts[station] += 1
            if counts != Counter({s:n for s,n in self.station_hits.items() if n}):
                raise ValueError("Layout station hit counts disagree with reference.")
        stops=[i for i,line in enumerate(lines) if line=="G91"]
        if len(stops)!=len(self.moves):
            raise ValueError("Reference and layout have different reposition counts.")
        ox=oy=0.
        for i,move in zip(stops,self.moves):
            expected=move.lines(ox,oy)
            if lines[i-1:i-1+len(expected)]!=expected:
                raise ValueError("Layout and reference reposition instructions disagree.")
            ox-=move.shift
            oy+=move.lift
        self.program_digest = hashlib.sha256(data).hexdigest()
