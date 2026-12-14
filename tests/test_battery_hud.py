"""Phase 3 data validation and sparse HUD encoding."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from autocut_lib import grafis, media, motion

LOG = [
    {"activity": "Mulai", "elapsed_sec": 0, "percent": 100},
    {"activity": "Gaming", "elapsed_sec": 3600, "at_sec": 0.4, "percent": 42},
    {"activity": "Video", "elapsed_sec": 5400, "at_sec": 0.8, "percent": 15},
]


class BatteryHudTest(unittest.TestCase):
    def test_log_reference_and_validation(self):
        for tp in ("battery_hud", "line_chart"):
            data = grafis.ref_to_data(tp, LOG, {})
            self.assertEqual(grafis.validate("S1", {"type": tp, "data": data})[1], [])
        bad = [LOG[0], {**LOG[1], "percent": 101}]
        self.assertTrue(grafis.validate("S1", {"type": "battery_hud", "data": {"log": bad}})[1])

    def test_encode_keeps_timing_of_sparse_updates(self):
        exe = motion.find_browser()
        if not exe:
            self.skipTest("Chrome/Edge tidak ditemukan")
        br = motion.Browser(exe)
        self.addCleanup(br.close)
        item = {"type": "battery_hud", "data": {"log": LOG}, "dur": 1.2,
                "start_frame": 0, "end_frame": 36}
        with tempfile.TemporaryDirectory() as tmp:
            mov, png = str(Path(tmp) / "hud.mov"), str(Path(tmp) / "hud.png")
            ffmpeg = media.ffmpeg()
            shots = motion.render_one(br, item, 320, 180, 30, mov, png, {}, ffmpeg)
            raw = subprocess.check_output([ffmpeg, "-v", "error", "-i", mov, "-f", "rawvideo",
                                           "-pix_fmt", "rgba", "-"])
            framebytes = 320 * 180 * 4
            frames = [raw[i:i + framebytes] for i in range(0, len(raw), framebytes)]
            self.assertEqual(shots, 8)
            self.assertEqual(len(frames), 36)
            for start, end in ((5, 12), (12, 24), (24, 36)):
                self.assertTrue(all(f == frames[start] for f in frames[start:end]))
            self.assertEqual(len({frames[11], frames[12], frames[24]}), 3)
            self.assertTrue(Path(png).exists())


if __name__ == "__main__":
    unittest.main()
