from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

from backend.setup_template import read_template
from tests.acceptance import operations


ROOT = Path(__file__).resolve().parents[1]


class ConversionTest(unittest.TestCase):
    def test_native_geometry_exports_and_reads_setup(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / "features.json"
            source.write_text(json.dumps([
                ["CIRCLE", "0", [73, 173, 3]],
                ["CIRCLE", "0", [116, 208, 3]],
            ]), encoding="utf-8")
            setup = folder / "setup.json"
            setup.write_text(json.dumps({
                "stock": {"material": "Synthetic", "thickness": 1.6, "clearance": 0},
                "clamps": [130, 780],
                "fittings": {"08": ["round-6", 0]},
                "moves": [],
            }), encoding="utf-8")
            dest = folder / "DEMOPART.C1M"
            subprocess.run(
                [sys.executable, str(ROOT / "backend" / "carrier.py"), "convert",
                 str(source), str(dest), "--native-features", "--sheet", "960", "270",
                 "--profile-job", str(setup)],
                check=True, capture_output=True, text=True,
            )
            self.assertEqual(operations(dest.read_text()), [
                ("hit", "08", 73, 173),
                ("hit", "08", 116, 208),
            ])
            template = read_template(dest)
            self.assertEqual(template.clamps, (130, 780))
            self.assertEqual(template.stations[0].fitting, ("round-6", 0))
