"""Register the layout format for FreeCAD File → Open."""
import FreeCAD

FreeCAD.addImportType("AutoCAM layout (*.lyt *.LYT)", "carrier16_layout")
