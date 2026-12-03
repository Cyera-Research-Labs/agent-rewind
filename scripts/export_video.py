#!/usr/bin/env python3
"""Record the real browser replay, then encode an MP4. Development-only tooling.

Needs Playwright with Chromium, plus ffmpeg 5.1 or later and ffprobe on PATH.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from browser_tools import launch_options, open_preview


def find_launch_frames(ffmpeg, captured, poster):
    """Find the complete launch screen's frame interval, excluding loading paints.

    Compare decoded pixels with the actual launch screenshot. A small tolerance
    allows the recorder's lossy compression, but rejects blank or partial titles.
    Frame indices let the encoder replace the recorder's compressed launch screen
    with the original screenshot, without guessing load time or clipping playback.
    """
    size = 320 * 180
    decode = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    pixels = ["-vf", "scale=320:180", "-pix_fmt", "gray", "-f", "rawvideo"]
    reference = subprocess.check_output(
        decode + ["-i", str(poster)] + pixels + ["-frames:v", "1", "pipe:1"])
    with subprocess.Popen(
        decode + ["-i", str(captured)] + pixels + ["-fps_mode", "passthrough", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        try:
            index = 0
            start = None
            while frame := process.stdout.read(size):
                if len(frame) != size:
                    raise RuntimeError("Incomplete frame while checking the video opening")
                differences = [abs(a - b) for a, b in zip(frame, reference)]
                if (sum(differences) / size <= 1
                        and sum(d > 12 for d in differences) / size <= .001):
                    if start is None:
                        start = index
                elif start is not None:
                    return start, index
                index += 1
            if start is not None:
                return start, index
        finally:
            process.terminate()
    raise RuntimeError("No fully rendered launch frame found; refusing to export a blank opening")


def refresh_replay(source, output, time_zone=None):
    """Reuse the exported records with today's local presentation assets."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from rewind import write_html

    text = source.read_text(encoding="utf-8")
    match = re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>', text, re.S)
    if not match:
        raise ValueError("No embedded replay records found")
    data = json.loads(match.group(1))
    if time_zone:
        data["timeZone"] = time_zone
    # Embed the licensed fonts only when the source replay already had them.
    write_html(data, output, fonts="@font-face" in text)


def high_quality_capture(tmp):
    """Point Playwright at a copy of its browser registry with a louder recorder.

    Playwright records pages as VP8 at a fixed 1 Mbps, which is the real source
    of grain: the final encode then spends its whole budget on capture noise.
    The registry is mirrored with symlinks and only the recorder's ffmpeg is
    replaced by a wrapper that raises that bitrate, so nothing installed on the
    machine is modified. Returns False when the layout is unfamiliar, on Windows (the
    wrapper is a shell script) or when links cannot be made; the export then uses the
    default recorder.
    """
    if os.name == "nt":
        return False
    default = (Path.home() / "Library/Caches/ms-playwright" if sys.platform == "darwin"
               else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ms-playwright")
    real = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or default)
    sources = [path for path in real.glob("ffmpeg-*") if path.is_dir()]
    if len(sources) != 1:
        return False
    shadow = Path(tmp) / "browsers"
    wrapped = False
    try:
        shadow.mkdir()
        for path in real.iterdir():
            if path != sources[0]:
                (shadow / path.name).symlink_to(path)
        mirror = shadow / sources[0].name
        mirror.mkdir()
        for path in sources[0].iterdir():
            if path.name.startswith("ffmpeg-") and os.access(path, os.X_OK):
                script = mirror / path.name
                script.write_text(
                    "#!/bin/sh\nfor a in \"$@\"; do\n"
                    "  [ \"$a\" = 1M ] && a=60M\n"
                    "  set -- \"$@\" \"$a\"; shift\n"
                    "done\n"
                    f'exec "{path}" "$@"\n')
                script.chmod(0o755)
                wrapped = True
            else:
                (mirror / path.name).symlink_to(path)
    except OSError:
        return False
    if not wrapped:
        return False
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(shadow)
    return True


def save_pacing_audit(page, source):
    audit = page.evaluate("window.rewindPacing ? window.rewindPacing() : null")
    if audit is None:
        raise RuntimeError("Replay pacing did not initialize; check page errors or refresh an older export")
    output = source.with_suffix(".pacing.json")
    output.write_text(json.dumps(audit, indent=2) + "\n")
    print(f"Playback: {audit['estimatedPlaybackSeconds']:.2f}s "
          f"including {audit['holdSeconds']:g}s of reading pauses. Audit: {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("--output", type=Path, help="new MP4 path; defaults to a timestamped revision")
    parser.add_argument("--chrome", type=Path, help="browser executable; capture defaults to Playwright Chromium")
    parser.add_argument("--profile", help="Chrome profile directory for visible previews; requires --chrome")
    parser.add_argument("--refresh", action="store_true",
                        help="rebuild HTML using its existing records and current web assets")
    parser.add_argument("--preview-only", action="store_true",
                        help="refresh and open the interactive replay without recording")
    parser.add_argument("--time-zone", help="IANA time zone for profile dates and Night Watch when refreshing")
    parser.add_argument("--no-open", action="store_true", help="skip opening previews")
    parser.add_argument("--no-open-video", action="store_true",
                        help="open the HTML replay but leave the MP4 closed")
    parser.add_argument("--preset", choices=["veryfast", "fast", "medium"], default="medium",
                        help="H.264 encoding speed (default: medium)")
    quality = parser.add_mutually_exclusive_group()
    quality.add_argument("--target-size-mb", type=float, default=10,
                         help="target video size in decimal MB using two-pass encoding (default: 10)")
    quality.add_argument("--crf", type=int,
                         help="use constant quality from 0 to 51 instead of a file-size target")
    args = parser.parse_args()
    if args.time_zone:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        if not (args.refresh or args.preview_only):
            parser.error("--time-zone requires --refresh or --preview-only")
        try:
            ZoneInfo(args.time_zone)
        except (ValueError, ZoneInfoNotFoundError):
            parser.error("time zone not found in the local time-zone database")
    if args.crf is not None and not 0 <= args.crf <= 51:
        parser.error("--crf must be between 0 and 51")
    if args.target_size_mb <= 0:
        parser.error("--target-size-mb must be positive")
    source = args.html.resolve()
    output = (args.output or source.with_name(
        f"{source.stem}-{datetime.now():%Y%m%d-%H%M%S-%f}.mp4")).resolve()
    if not source.is_file():
        parser.error("HTML replay not found")
    if output.suffix.lower() != ".mp4":
        parser.error("--output must end in .mp4")
    poster = output.with_name(output.stem + "-poster.png")
    if any(path.exists() for path in (output, output.with_suffix(".html"),
                                      output.with_suffix(".png"), poster)):
        parser.error("Revision already exists; choose a new output filename")
    if args.profile and not args.chrome:
        parser.error("--profile requires --chrome")
    try:
        browser_options = launch_options(args.chrome)
    except ValueError as error:
        parser.error(str(error))
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        parser.error("Install development dependencies: python -m pip install -r requirements-dev.txt")
    companion = output.with_suffix(".html")
    if args.refresh or args.preview_only:
        refresh_replay(source, companion, args.time_zone)
    else:
        companion.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, companion)
    source = companion
    print(f"Interactive replay: {source}", flush=True)
    if not args.no_open:
        open_preview(source, args.chrome, args.profile)
    if args.preview_only:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, **browser_options)
            page = browser.new_page()
            page.goto(source.as_uri(), timeout=60000)
            save_pacing_audit(page, source)
            browser.close()
        return
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.error("ffmpeg is required for video export")
    ffprobe = shutil.which("ffprobe")
    if args.crf is None and not ffprobe:
        parser.error("ffprobe is required for file-size targeting")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="agent-rewind-video-") as tmp:
        if not high_quality_capture(tmp):
            print("Recording at Playwright's default capture quality.", flush=True)
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True, **browser_options,
                args=["--disable-background-timer-throttling"],
            )
            context = browser.new_context(
                viewport={"width": 1920, "height": 1080},
                record_video_dir=tmp, record_video_size={"width": 1920, "height": 1080},
                device_scale_factor=1,
            )
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(source.as_uri(), timeout=60000)
            assert page.locator("#start").is_enabled(), "Cannot record an empty replay"
            save_pacing_audit(page, source)
            # Capture the same launch screen the interactive replay presents.
            # Wait for fonts and a painted frame, not a fixed page-load delay.
            page.evaluate("""async () => {
                await document.fonts.ready;
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            }""")
            page.screenshot(path=str(poster))
            page.wait_for_timeout(2000)
            page.add_style_tag(content="""
                body:not(.not-started) :is(footer,.footnote,.primary,.intro-note,
                    .scene-hint,.session-list,#about-button){visibility:hidden!important}
                aside{scrollbar-width:none}
                *{cursor:none!important}
            """)
            page.evaluate("document.getElementById('start').click()")
            print("Recording the full replay at 1920×1080...", flush=True)
            playback = page.evaluate("window.rewindPlayback()")
            if "duration" not in playback:
                raise RuntimeError("This replay predates adaptive pacing; rerun with --refresh")
            deadline = time.monotonic() + playback["estimatedPlaybackSeconds"] + 45
            previous = 0
            noted_pause = False
            while not page.evaluate("window.rewindPlayback().finished"):
                if not noted_pause and page.evaluate("window.rewindPlayback().milestoneActive"):
                    print("Recording milestone reading pauses...", flush=True)
                    noted_pause = True
                if time.monotonic() > deadline:
                    state = page.evaluate("window.rewindPlayback()")
                    raise RuntimeError(f"Replay did not finish within the capture deadline: {state}")
                elapsed = int(page.evaluate("window.rewindPlayback().position"))
                if elapsed // 20 > previous // 20:
                    print(f"Recorded {elapsed}/{playback['duration']:.2f} moving seconds", flush=True)
                previous = elapsed
                time.sleep(.5)
            # The replay already holds its ending for reading.
            # Capture the finished state without adding another static pause.
            page.screenshot(path=str(output.with_suffix(".png")))
            video = page.video
            context.close()
            captured = Path(video.path())
            browser.close()
            if errors:
                raise RuntimeError("Replay errors: " + "; ".join(errors))
        opening_frame, playback_frame = find_launch_frames(ffmpeg, captured, poster)
        print(f"Removed {opening_frame} loading frames. Preview: {poster}", flush=True)
        print("Encoding MP4...", flush=True)
        encoding = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(captured),
            "-loop", "1", "-framerate", "30", "-t", "2", "-i", str(poster),
            "-an", "-c:v", "libx264", "-preset", args.preset, "-pix_fmt", "yuv420p",
            # Flat pixel art and gradients band badly at low bitrate without this.
            "-tune", "animation", "-x264-params", "aq-mode=3:deblock=-1,-1",
            "-filter_complex",
            f"[0:v]trim=start_frame={playback_frame},setpts=PTS-STARTPTS,fps=30,"
            # The capture is VP8 at 1 Mbps, so clean its noise and banding out of
            # the dark background before x264 spends the size budget encoding it.
            "hqdn3d=1.5:1.5:6:6,gradfun=1.2:8,setsar=1[replay];"
            "[1:v]format=yuv420p,setsar=1[cover];[cover][replay]concat=n=2:v=1:a=0[video]",
            "-map", "[video]", "-r", "30",
        ]
        if args.crf is not None:
            subprocess.run(encoding + ["-crf", str(args.crf), "-movflags", "+faststart", str(output)], check=True)
        else:
            probe = json.loads(subprocess.check_output([
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "format=duration:stream=r_frame_rate",
                "-of", "json", str(captured),
            ], text=True))
            numerator, denominator = map(float, probe["streams"][0]["r_frame_rate"].split("/"))
            seconds = float(probe["format"]["duration"]) - playback_frame * denominator / numerator + 2
            # Leave room for the container; two passes put more bits into bursts.
            bitrate = max(64000, int(args.target_size_mb * 1_000_000 * 8 * .95 / seconds))
            rate = ["-b:v", str(bitrate), "-passlogfile", str(Path(tmp) / "x264-pass")]
            subprocess.run(encoding + rate + ["-pass", "1", "-f", "null", os.devnull], check=True)
            subprocess.run(encoding + rate + ["-pass", "2", "-movflags", "+faststart", str(output)], check=True)
    # Point the companion replay at the MP4 that was just encoded beside it.
    source.write_text(source.read_text(encoding="utf-8").replace(
        "window.REWIND_VIDEO=null", f"window.REWIND_VIDEO={json.dumps(output.name)}", 1),
        encoding="utf-8")
    print(f"{output} ({output.stat().st_size / 1_000_000:.1f} MB)", flush=True)
    if not args.no_open and not args.no_open_video:
        open_preview(output, args.chrome, args.profile)


if __name__ == "__main__":
    main()
