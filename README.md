# Carrier 16 Punch for FreeCAD

A FreeCAD workbench for creating Carrier 16 turret punch jobs, previewing hits,
exporting ANCA1 C1M programs and transferring them over RS-232. Start a job
with a millimetre DXF or selected FreeCAD features and enter your stock,
clamp positions and fitted tooling. The workbench also reads locally supplied
AutoCAM layouts and can reuse setup settings from a local LYT or C1M.

## Install

Use FreeCAD and an external Python 3.10 or later. From this directory on Windows,
install the dependencies in the Python selected by the `py` launcher.

```powershell
py -3 -m pip install -r requirements.txt
```

On Linux, use the same `python3` that FreeCAD can find on its PATH.

```sh
python3 -m pip install -r requirements.txt
```

In FreeCAD, open **View → Panels → Python console** and print your user module folder.

```python
from pathlib import Path
print(Path(App.getUserAppDataDir()) / "Mod")
```

Place the directory containing `InitGui.py` at `Mod/Carrier16Workbench`, restart
FreeCAD, and select **Carrier 16 Punch**. Activation preloads the external
converter in the background.

## Create and export a punch job

1. In **New punch job…**, select a millimetre DXF or choose native FreeCAD
   geometry selected in punch order. Use one circle per round hole or a closed
   rectangle, square or obround matching a fitted tool. Select only the punch
   features. Model the blank with the setup dimensions.
2. Set the sheet width, height, material, thickness, both rail clamp positions
   and fitted tools in the setup dialog. Optional **Import settings from
   LYT/C1M…** fills available fields for review.
3. Choose **Preview punches** and review the stations, hit centres, stock and
   clamp-exclusion regions. **Export C1M…** writes to a new filename with one
   to eight letters or digits before the extension.

The machine profile defines compatible tool families and limits. Confirm the
actual workholding, tooling and setup on the machine before use. Preview
displays the modelled hit positions and exclusion regions.

## Open a legacy layout

**Open LYT…** or **File → Open** reads supported Carrier 16 layout revisions
3.05 and 10.05. Expand the imported drawing in the Model tree and select
the features to build a new punch job. Supply a local `ARTOOLS.TOL` beside the
layout or in an ancestor folder to resolve legacy tool codes and draw the
associated outlines. Unknown tools appear as centre points and require
identification before they can be used in a punch job.

Use **Import settings from LYT/C1M…** when you only want to copy setup.
Review any unresolved fitted tools and all dimensions for the new job.
The public package contains generic import code and the machine profile.
For every imported LYT, create a new punch job and review its setup and order.
Stamps in this build must fit within the sheet.

## Transfer C1M over RS-232

Open **RS-232 transfer…** and set both ends to matching serial parameters.
The initial PC defaults are COM1, 4800 baud, 8 data bits, no parity and 1 stop
bit. Enter the actual port assigned to the machine connection.

- **Serve reviewed C1M…** waits for the controller to request the selected file.
- **Serve C1M folder…** waits for a request for one named C1M in the selected folder.
- **Receive new C1M…** waits for a program sent by the controller and saves it
  to a new local filename.

The workbench remembers its file-selection folders and serial configuration.
Confirm completed transfers in the destination program directory.

## Run the offline tests

```sh
python -m unittest discover -s tests
```

The tests generate their own fixtures and simulate the serial controller.
