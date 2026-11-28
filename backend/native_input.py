"""Build ezdxf modelspace from FreeCAD punch geometry."""
import json
import sys
from pathlib import Path
import ezdxf


def document_from_records(features):
    doc=ezdxf.new()
    doc.units=4
    m=doc.modelspace()
    for kind,layer,data in features:
        attrib={"layer":layer}
        if kind=="CIRCLE":
            m.add_circle(data[:2],data[2],dxfattribs=attrib)
        elif kind=="POINT":
            m.add_point(data,dxfattribs=attrib)
        elif kind=="POLY":
            m.add_lwpolyline(data,format="xyb",close=True,dxfattribs=attrib)
        else:
            raise ValueError("Unsupported native feature.")
    return doc


def main():
    features = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    document_from_records(features).saveas(sys.argv[2])


if __name__=="__main__":
    main()
