"""Keep one isolated converter process ready for FreeCAD preview and export."""
import json
from time import monotonic

from PySide import QtCore, QtWidgets


class ConverterWorker:
    def __init__(self, command):
        self.command = command
        self.process = None
        self.loaded = False

    def start(self):
        if self.process is None:
            self.process = QtCore.QProcess()
            QtWidgets.QApplication.instance().aboutToQuit.connect(self.close)
        if self.process.state() == QtCore.QProcess.NotRunning:
            self.loaded = False
            self.process.start(self.command[0], self.command[1:])

    def _reply(self, timeout):
        deadline = monotonic() + timeout
        while not self.process.canReadLine():
            remaining_ms = int((deadline - monotonic()) * 1000)
            if remaining_ms <= 0 or self.process.state() == QtCore.QProcess.NotRunning:
                raise OSError("The converter stopped or timed out.")
            self.process.waitForReadyRead(remaining_ms)
        message = json.loads(bytes(self.process.readLine()))
        self.process.readAllStandardError()
        if not isinstance(message, dict):
            raise ValueError("Invalid response from the converter.")
        return message

    def ready(self):
        self.start()
        if self.loaded:
            return True
        try:
            self.loaded = self._reply(10) == {"ready": True}
        except (OSError, ValueError):
            self.loaded = False
        if not self.loaded:
            self.close()
        return self.loaded

    def convert(self, args):
        if self.process.write((json.dumps(args) + "\n").encode("ascii")) < 0:
            self.close()
            raise ValueError("The converter stopped before accepting the job. Try again.")
        try:
            reply = self._reply(120)
            if not isinstance(reply.get("output", reply.get("error")), str):
                raise ValueError("Incomplete response from the converter.")
        except (OSError, ValueError) as exc:
            self.close()
            raise ValueError(f"{exc} Check the requested destination before retrying.") from exc
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply["output"]

    def close(self):
        self.loaded = False
        process = self.process
        if process is None or process.state() == QtCore.QProcess.NotRunning:
            return
        process.closeWriteChannel()
        if not process.waitForFinished(300):
            process.kill()
            process.waitForFinished(1000)
