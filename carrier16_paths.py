"""Remember folders selected in Carrier 16 dialogs across FreeCAD sessions."""
from pathlib import Path

import FreeCAD as App
from PySide import QtWidgets


def choose_path(parent, purpose, title, pattern="", *, mode="open", new_file=False):
    prefs = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Carrier16/FileDialogs")
    start = ""
    for key in (purpose, "LastFolder"):
        previous = prefs.GetString(key, "")
        if previous and Path(previous).is_dir():
            start = previous
            break
    dialogs = QtWidgets.QFileDialog
    if mode == "folder":
        selected = dialogs.getExistingDirectory(parent, title, start)
    elif mode == "save" and new_file:
        selected, _ = dialogs.getSaveFileName(
            parent, title, start, pattern, options=dialogs.DontConfirmOverwrite
        )
    else:
        picker = dialogs.getSaveFileName if mode == "save" else dialogs.getOpenFileName
        selected, _ = picker(parent, title, start, pattern)
    if selected:
        path = Path(selected)
        folder = str(path if mode == "folder" else path.parent)
        prefs.SetString(purpose, folder)
        prefs.SetString("LastFolder", folder)
        App.saveParameter()
    return selected
