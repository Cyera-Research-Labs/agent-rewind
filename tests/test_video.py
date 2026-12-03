"""Synthetic export checks. No local history, browser profile or model calls."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from export_video import find_launch_frames


@unittest.skipUnless(shutil.which("ffmpeg"), "optional ffmpeg export tool is not installed")
class VideoOpeningTests(unittest.TestCase):
    def test_loading_and_partial_frames_are_removed(self):
        ffmpeg = shutil.which("ffmpeg")
        width, height = 320, 180
        blank = bytes([255, 255, 255]) * width * height
        partial = bytearray(bytes([22, 9, 35]) * width * height)

        def rectangle(image, left, top, right, bottom, color):
            for y in range(top, bottom):
                for x in range(left, right):
                    offset = (y * width + x) * 3
                    image[offset:offset + 3] = bytes(color)

        rectangle(partial, 60, 65, 260, 95, (246, 245, 241))
        ready = partial.copy()
        rectangle(ready, 135, 115, 185, 135, (211, 144, 255))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            poster = root / "poster.ppm"
            poster.write_bytes(f"P6\n{width} {height}\n255\n".encode() + ready)
            captured = root / "capture.mp4"
            encode = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo", "-pixel_format", "rgb24",
                "-video_size", f"{width}x{height}", "-framerate", "25",
                "-i", "pipe:0", "-c:v", "libx264", "-crf", "10",
                "-pix_fmt", "yuv420p", str(captured),
            ]
            subprocess.run(encode, input=blank + partial + ready + ready + partial, check=True)
            self.assertEqual(find_launch_frames(ffmpeg, captured, poster), (2, 4))

            # If rendering never completes, do not silently ship a blank cover.
            subprocess.run(encode, input=blank + partial + partial, check=True)
            with self.assertRaisesRegex(RuntimeError, "No fully rendered launch frame"):
                find_launch_frames(ffmpeg, captured, poster)


class RefreshTests(unittest.TestCase):
    """A refreshed companion replay shows the same numbers as the replay it came from."""

    @staticmethod
    def records(path):
        import json
        import re
        return json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                    path.read_text(encoding="utf-8"), re.S)[1])

    def test_refresh_keeps_identities_and_every_count(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import rewind
        from export_video import refresh_replay
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for dense in (False, True):
                with self.subTest(dense=dense):
                    source, once, twice = root / "source.html", root / "once.html", root / "twice.html"
                    rewind.write_html(rewind.demo_data(dense=dense), source, fonts=False)
                    refresh_replay(source, once)
                    refresh_replay(once, twice)
                    original = self.records(source)
                    for copy in (once, twice):
                        self.assertEqual(self.records(copy), original)

    def test_refresh_embeds_fonts_only_when_the_source_had_them(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import rewind
        from export_video import refresh_replay
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, copy = root / "source.html", root / "copy.html"
            rewind.write_html(rewind.demo_data(), source, fonts=False)
            with patch.object(rewind, "brand_fonts", return_value="@font-face{font-family:x}"):
                refresh_replay(source, copy)
            self.assertNotIn("@font-face", copy.read_text(encoding="utf-8"))
