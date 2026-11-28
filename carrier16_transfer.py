"""RS232 transfer panel. The worker runs separately from FreeCAD's GUI."""
import os

import FreeCAD as App
from PySide import QtCore, QtWidgets

from carrier16_paths import choose_path


def open_dialog(parent, root):
    prefs = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Carrier16/Serial")
    dlg = QtWidgets.QDialog(parent)
    dlg.setWindowTitle("Carrier 16 RS232")
    form = QtWidgets.QFormLayout(dlg)
    port = QtWidgets.QLineEdit(prefs.GetString("Port", "COM1"))
    baud = QtWidgets.QSpinBox()
    baud.setRange(50, 115200)
    baud.setValue(prefs.GetInt("Baud", 4800))

    def combo(key, options, default):
        field = QtWidgets.QComboBox()
        field.addItems(options)
        saved = prefs.GetString(key, default)
        field.setCurrentText(saved if saved in options else default)
        return field

    data_bits = combo("DataBits", ["7", "8"], "8")
    parity = combo("Parity", ["N", "E", "O"], "N")
    stop_bits = combo("StopBits", ["1", "2"], "1")
    for label, widget in (("Port", port), ("Baud rate", baud), ("Data bits", data_bits),
                          ("Parity", parity), ("Stop bits", stop_bits)):
        form.addRow(label, widget)
    log = QtWidgets.QPlainTextEdit()
    log.setReadOnly(True)
    form.addRow(log)
    send = QtWidgets.QPushButton("Serve reviewed C1M…")
    folder = QtWidgets.QPushButton("Serve C1M folder…")
    folder.setToolTip("Serve one program requested by name from this folder.")
    receive = QtWidgets.QPushButton("Receive new C1M…")
    actions = QtWidgets.QHBoxLayout()
    for button in (send, folder, receive):
        actions.addWidget(button)
    form.addRow(actions)

    worker = QtCore.QProcess(dlg)
    worker.setProcessChannelMode(QtCore.QProcess.MergedChannels)
    worker.readyReadStandardOutput.connect(
        lambda: log.appendPlainText(bytes(worker.readAllStandardOutput()).decode(errors="replace").rstrip())
    )

    def enabled(ready):
        for widget in (send, folder, receive, port, baud, parity, data_bits, stop_bits):
            widget.setEnabled(ready)

    def failed(*_):
        log.appendPlainText(worker.errorString())
        enabled(worker.state() == QtCore.QProcess.NotRunning)

    worker.errorOccurred.connect(failed)
    worker.finished.connect(lambda *_: enabled(True))

    def start(mode, purpose, title, picker):
        path = choose_path(dlg, purpose, title, "Carrier programs (*.C1M *.c1m)", mode=picker)
        if not path:
            return
        prefs.SetInt("Baud", baud.value())
        serial_options = [
            ("Port", "--port", port.text().strip()),
            ("Parity", "--parity", parity.currentText()),
            ("DataBits", "--data-bits", data_bits.currentText()),
            ("StopBits", "--stop-bits", stop_bits.currentText()),
        ]
        for key, _, value in serial_options:
            prefs.SetString(key, value)
        App.saveParameter()
        enabled(False)
        args = ["-3"] if os.name == "nt" else []
        args.extend(["-u", str(root / "backend/dnc.py"), mode, path, "--baud", str(baud.value())])
        for _, flag, value in serial_options:
            args.extend([flag, value])
        worker.start("py" if os.name == "nt" else "python3", args)

    send.clicked.connect(lambda: start("send", "ServeFile", "Choose reviewed C1M", "open"))
    folder.clicked.connect(lambda: start("serve-folder", "ServeFolder", "Choose folder of reviewed C1M files", "folder"))
    receive.clicked.connect(lambda: start("receive", "ReceiveC1M", "Save incoming C1M", "save"))

    def close_event(event):
        if worker.state() != QtCore.QProcess.NotRunning:
            log.appendPlainText("Wait for the transfer to finish or time out.")
            event.ignore()
        else:
            event.accept()

    dlg.closeEvent = close_event
    old_reject = dlg.reject
    dlg.reject = lambda: old_reject() if worker.state() == QtCore.QProcess.NotRunning else None
    dlg.exec_()
