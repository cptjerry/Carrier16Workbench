"""Generate Carrier 16 ANCA1 punch programs from planar DXF features."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import math
from pathlib import Path
import re
import sys
from features import catalog, contour, overlaps_stock, slot_overlaps_stock
from stock import Stock, tool_catalogue, check_clearance
from legacy_install import installation
from layout import Layout
from machine_profile import JobSetup
from workholding import pad_candidates
from native_input import document_from_records
from publish import check_new_program, program_name, publish

import ezdxf


from setup_data import require, load_setup


def convert(args):
    job = program_name(args.output)
    if not getattr(args, "review_only", False):
        check_new_program(args.output)
    width, height = args.sheet
    layout = None
    setup = None
    if getattr(args, "profile_job", None):
        require(not getattr(args, "layout", None), "Independent setup and archive layout cannot be combined.")
        setup = JobSetup(json.loads(args.profile_job.read_text(encoding="utf-8")), args.sheet)
        if setup.review_reason and not setup.shop_record.strip() and not getattr(args, "review_only", False):
            raise ValueError("Setup evidence pending: " + setup.review_reason)
        stock = setup.stock
        if getattr(args,"stock_supplement",None):
            raise ValueError("Edit independent stock in the job setup.")
        header, clamps, tools, shapes = setup.header, setup.clamps, setup.rounds, setup.shapes
    else:
        header, clamps, tools = load_setup(args.setup)
        layout = Layout(args.layout) if getattr(args, "layout", None) else None
        if layout:
            layout.check(args.setup, clamps)
            require((width,height)==layout.sheet, "Job dimensions differ from selected layout.")
            if layout.slot:
                name, angle = layout.slot
                for i, line in enumerate(header):
                    if line.startswith("(FIT  IN STN T04 "):
                        require(line == f"(FIT  IN STN T04 AT ANGLE {angle:.2f})", "T04 setup mismatch.")
                        header[i] = line.replace("FIT  IN", f"FIT {name} SLOT IN")
        shapes = catalog(header, layout)
        stock = layout.stock if layout else Stock()
        if getattr(args, "stock_supplement", None):
            stock = stock.supplement(json.loads(args.stock_supplement.read_text(encoding="utf-8")))
        if stock.clearance and stock.clearance > 0:
            _, data = installation(Path(args.setup))
            catalogue = tool_catalogue(data)
            if layout:
                for station,(code,_) in layout.stations.items():
                    if layout.station_hits[station]:
                        if code not in catalogue:
                            raise ValueError(f"Missing T{station} catalogue code {code}.")
                        check_clearance(stock.clearance, catalogue[code][2], station)
            else:
                for line in header:
                    fit = re.fullmatch(r"\(FIT (.*) IN STN T(\d\d)(?: AT ANGLE [\d.]+)?\)", line)
                    if fit:
                        matches = [row for row in catalogue.values() if row[0].replace(chr(92),"/")==fit[1]]
                        if not matches:
                            raise ValueError(f"Cannot identify registered clearance for T{fit[2]}.")
                        for _,_,slots in matches:
                            check_clearance(stock.clearance,slots,fit[2])
        require(math.isfinite(width) and 0 < width and 0 < height <= 1285 and (layout or width <= 1285),
                "Check stock dimensions.")
        if not (layout and layout.moves):
            require(any(40 <= c <= width-40 for c in clamps),
                    "No clamp outline has full overlap with the fixed sheet.")
    plan = setup or layout
    if not getattr(args,"review_only",False):
        stock.require_complete()
    if getattr(args, "native_features", False):
        features = json.loads(args.dxf.read_text(encoding="utf-8"))
        doc = document_from_records(features)
    else:
        doc = ezdxf.readfile(args.dxf)
    require(doc.header.get("$INSUNITS", 0) == 4 or
            (doc.header.get("$INSUNITS", 0) == 0 and args.unitless_mm),
            "DXF must be millimetres. For verified unitless mm use --unitless-mm.")
    body = []
    previous = {}
    footprints = []
    hit_count = 0
    station = None
    ox = oy = 0.
    phase = 0
    for entity in doc.modelspace():
        if entity.dxf.layer.upper() == "REPOSITION":
            require(plan and phase < len(plan.moves) and entity.dxftype()=="POINT",
                    "REPOSITION requires the next point in the job plan.")
            move = plan.moves[phase]
            x,y,z = entity.dxf.location
            require(z==0 and abs(x-move.x)<1e-7 and abs(y-move.y)<1e-7, "Incorrect reposition anchor or order.")
            require(-15<=x+ox<=1285 and -15<=y+oy<=1285, "Reposition anchor outside machine travel.")
            if setup:
                require(pad_candidates((x,y), (width,height), footprints),
                        "No full hold-down footprint on unpunched sheet at this reposition.")
                for ax,ay in [(x+ox,y+oy), (x+ox-move.shift,y+oy+move.lift)]:
                    require(all(abs(ax-c)>115 or ay>100 for c in clamps),
                            "Reposition anchor within clamp exclusion.")
            body.extend(move.lines(ox,oy))
            ox -= move.shift
            oy += move.lift
            station = None
            phase += 1
            continue
        layer_name = entity.dxf.layer.upper()
        if entity.dxftype() == "CIRCLE":
            d = entity.dxf
            x, y, z = d.center
            require(tuple(d.extrusion) == (0,0,1) and z == 0 and d.thickness == 0, "Expected flat XY circle.")
            rx = ry = d.radius
            matches = [s for size,s in tools.items() if abs(size-2*rx)<1e-6]
            require(len(matches)==1, f"No unique round tool for diameter {2*rx:g}.")
            selected = matches[0]
        elif entity.dxftype() == "POINT":
            marker = re.fullmatch(r"T(\d\d)_STAMP_(\d+(?:\.\d+)?)X(\d+(?:\.\d+)?)",entity.dxf.layer.upper())
            require(marker, "Stamp points need Tnn_STAMP_widthXheight with measured XY footprint in mm.")
            selected = marker[1]
            require(any(re.fullmatch(r"\(FIT X (?:TOP )?STAMP IN STN T"+selected+r"\)",line) for line in header),
                    "Selected station is not a named stamp in this setup.")
            x,y,z = entity.dxf.location
            rx,ry = float(marker[2])/2,float(marker[3])/2
            if selected == "14":
                require((rx, ry) == (10,10), "T14 needs its full 20 x 20 mm catalogue envelope.")
            if setup:
                require(setup.stamps.get(selected) == (2*rx, 2*ry), "Stamp footprint differs from fitted profile.")
            require(z == 0 and min(rx,ry)>0, "Expected flat stamp point and positive footprint.")
        else:
            x,y,rx,ry,selected = contour(entity, shapes)
        require(all(math.isfinite(v) and abs(v-round(v, 2)) < 1e-8 for v in (x, y)),
                "Coordinates must be representable to 0.01 mm.")
        x, y = round(x, 2), round(y, 2)
        inside = rx <= x <= width-rx and ry <= y <= height-ry
        layer_name=entity.dxf.layer.upper()
        edge_notch = layer_name=="EDGE_NOTCH" or re.fullmatch(r"EDGE_NOTCH_T\d\d_AXIS_-?\d+(?:\.\d+)?",layer_name)
        if edge_notch:
            shape = next((kind for kind,_,_,_,tool in shapes if tool==selected), None)
            require(entity.dxftype()=="LWPOLYLINE" and shape in ("SQUARE","SLOT","RECTANGLE"),
                    "Edge notching requires a matched punch contour.")
            overlap = slot_overlaps_stock if shape=="SLOT" else overlaps_stock
            require(overlap(entity,width,height), "Edge punch has no positive overlap with stock.")
        else:
            require(inside, f"T{selected} footprint ({rx:g}, {ry:g} mm half-size) crosses stock at ({x:g}, {y:g}).")
        mx,my = round(x+ox,2),round(y+oy,2)
        require(-15<=mx<=1285 and -15<=my<=1285, "Hit outside machine travel.")
        # The archived rule tests the strict interior in X and Y.
        # Use that boundary rule only with a matching Carrier layout.
        if layout:
            clear = all(abs(mx-c) >= 115 or my >= 100 for c in clamps)
        else:
            clear = all(abs(mx-c) > 115 or my > 100 for c in clamps)
        require(clear, f"Clamp exclusion at machine {mx}, {my}.")
        prior = previous.get((x,y))
        enlarge = entity.dxf.layer.upper() == "ROUND_ENLARGE"
        if enlarge:
            require(entity.dxftype() == "CIRCLE" and prior is not None and
                    prior[0] == "CIRCLE" and prior[1] < rx and prior[2] != selected,
                    "Enlargement requires an earlier smaller round punch at this centre.")
        else:
            require(prior is None, "Repeated centre without an explicit round enlargement.")
        previous[x,y] = entity.dxftype(), rx, selected
        if setup and setup.moves:
            footprints.append((x,y,rx,ry))
        hit_count += 1
        if selected != station:
            station = selected
            body.append(f"T{station}{station}M06")
        body.extend([f"X{coord(mx)}Y{coord(my)}", "M12"])
    require(not plan or phase == len(plan.moves), "Missing reposition markers from the job plan.")
    require(hit_count, "Empty drawing.")
    lines = ["", f"({job})", *header, *body, "G0X1275.Y1270.", "M2"]
    if getattr(args, "review_only", False):
        print("\n".join(lines))
        return
    publish(args.output, ("\r\n".join(lines)+"\r\n").encode("ascii"))
    print(f"Created {args.output} with {hit_count} hits. Verify the setup and toolpath before transfer.")


def coord(value):
    return f"{value:.2f}".rstrip("0")


def argument_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("convert")
    p.set_defaults(action=convert)
    for name in ("dxf", "output"):
        p.add_argument(name, type=Path)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--profile-job", type=Path, help="Independent Carrier 16 job settings JSON")
    source.add_argument("--setup", type=Path, help="Archived C1M with matching physical setup")
    p.add_argument("--sheet", required=True, nargs=2, type=float, metavar=("WIDTH", "HEIGHT"))
    p.add_argument("--layout",type=Path)
    p.add_argument("--stock-supplement",type=Path,help="Known values for missing archived stock fields (JSON)")
    p.add_argument("--review-only", action="store_true", help="Print the simulated program without creating a C1M file")
    p.add_argument("--unitless-mm", action="store_true")
    p.add_argument("--native-features", action="store_true",
                   help="Read serialized FreeCAD features instead of a DXF file")
    return parser


def main():
    parser = argument_parser()
    args = parser.parse_args()
    try:
        args.action(args)
    except (ValueError, OSError, ezdxf.DXFError) as exc:
        parser.exit(1, f"Error: {exc}\n")


def serve():
    parser = argument_parser()
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        output = io.StringIO()
        diagnostics = io.StringIO()
        try:
            argv = json.loads(line)
            with redirect_stdout(output), redirect_stderr(diagnostics):
                args = parser.parse_args(argv)
                args.action(args)
            reply = {"output": output.getvalue()}
        except SystemExit:
            reply = {"error": diagnostics.getvalue().strip() or "Invalid converter request."}
        except (ValueError, OSError, ezdxf.DXFError) as exc:
            reply = {"error": f"Error: {exc}"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        serve()
    else:
        main()
