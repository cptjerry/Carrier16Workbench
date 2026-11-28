"""Controller-side transcript fixtures exercising the RS232 worker offline."""
from contextlib import redirect_stdout
import io
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.dnc import exchange, main


def fixed_record(body):
    # Controller checksum represented as a seven-bit printable byte.
    n = (128 - sum(body) % 128) % 128
    return body + bytes([n + 63 if n <= 32 else n - 1, 13])


class Port:
    def __init__(self, inbound):
        self.input = io.BytesIO(b"".join(inbound))
        self.output = []

    def read(self, size):
        return self.input.read(size)

    def write(self, data):
        self.output.append(bytes(data))
        return len(data)

    def flush(self):
        pass


class SerialTranscript(unittest.TestCase):
    def test_serve_with_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "DEMO.C1M"
            lines = [b"(DEMO)", b"G90", b"M2"]
            path.write_bytes(b"\r\n".join(lines))
            def ab(cmd):
                return fixed_record(b"AB" + cmd)
            port = Port([ab(b"TS"), ab(b"SEDEMO"), ab(b"AK"), ab(b"NK"), *([ab(b"AK")] * len(lines))])
            count = exchange(port, path, "send", timeout=0.3)
            expected = [b"TS", b"AK", b"DA", b"DA"+lines[0], b"DA"+lines[0]]
            expected.extend(b"DA"+line for line in lines[1:])
            expected.append(b"EF")
            self.assertEqual(count, len(lines))
            self.assertEqual(port.output, [fixed_record(b"AA"+line) for line in expected])

    def test_serve_one_requested_program_from_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "JOB1.C1M").write_bytes(b"(JOB1)\r\nM2\r\n")
            (folder / "JOB2.c1m").write_bytes(b"(JOB2)\r\nM2\r\n")
            (folder / "INNER").mkdir()
            (folder / "INNER/JOB3.C1M").write_bytes(b"M2\r\n")
            def ab(cmd):
                return fixed_record(b"AB" + cmd)
            port = Port([ab(b"STJOB2"), ab(b"SEJOB3"), ab(b"SEINNER/JOB3.C1M"),
                         ab(b"SEjob2.C1m"), ab(b"AK"), ab(b"AK"), ab(b"AK")])
            with redirect_stdout(io.StringIO()) as log:
                self.assertEqual(exchange(port, folder, "serve-folder", timeout=0.3), 2)
            self.assertIn("JOB2.c1m", log.getvalue())
            expected = [b"AK03", b"AK01", b"AK01", b"AK", b"DA", b"DA(JOB2)", b"DAM2", b"EF"]
            self.assertEqual(port.output, [fixed_record(b"AA" + line) for line in expected])

    def test_cli_passes_custom_data_and_stop_bits(self):
        path = Path("DEMO.C1M")
        argv = ["dnc", "send", str(path), "--port", "COM3", "--data-bits", "7", "--stop-bits", "2"]
        with patch.dict(sys.modules, {"serial": unittest.mock.MagicMock()}):
            with patch.object(sys, "argv", argv), patch("backend.dnc.exchange", return_value=1):
                with redirect_stdout(io.StringIO()):
                    main()
            sys.modules["serial"].Serial.assert_called_once_with(
                "COM3", 4800, bytesize=7, parity="N", stopbits=2, timeout=.1, write_timeout=5
            )

    def test_receive_reject_bad_checksum_and_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "TEST.C1M"
            port = Port([fixed_record(b"ABSTTEST.C1M"), b"ABDA(TEST)\x00\r",
                         fixed_record(b"ABDA(TEST)"), fixed_record(b"ABDAM2"), fixed_record(b"ABEF")])
            self.assertEqual(exchange(port,dest,"receive",timeout=0.3),2)
            self.assertEqual(port.output,[fixed_record(b"AA"+r) for r in [b"AK",b"NK",b"AK",b"AK",b"AK"]])
            self.assertEqual(dest.read_bytes(),b"(TEST)\r\nM2\r\n")
            with self.assertRaises(FileExistsError):
                exchange(port,dest,"receive",timeout=0.01)

    def test_interrupted_receive_leaves_no_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "TEST.C1M"
            port = Port([fixed_record(b"ABSTTEST"),fixed_record(b"ABDAM2")])
            with self.assertRaises(TimeoutError):
                exchange(port,dest,"receive",timeout=0.01)
            self.assertFalse(list(dest.parent.iterdir()))


if __name__ == "__main__":
    unittest.main()
