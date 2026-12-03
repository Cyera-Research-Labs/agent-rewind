# Development

## Layout

| Path | What it holds |
| --- | --- |
| `rewind.py` | Discovery, core readers, accounting and the HTML export |
| `sources.py` | Readers for the other native formats and read-only databases |
| `web/index.html`, `web/style.css`, `web/replay.js` | The page: scene, map, pack, card page and controls |
| `web/clock.js` | The pacing calculation and its audit |
| `web/profile.js` | Personality, level and badge rules, and model aliases |
| `web/assets.js`, `web/logos.js` | The Assets explainer and the product logos |
| `web/video.js` | Video rendering, encoding and download in the browser |
| `assets/` | The Cyera logo and the persona photos |
| `scripts/` | Command-line video export and preview helpers |
| `tests/` | Synthetic fixtures, unit tests and browser checks |
| `out/` | Git-ignored local output. Real history never leaves it |

The export inlines every web asset into one HTML file. The scanner uses only
Python's standard library.

## Setup

Core checks need Python 3.9 or later and Node.js 22 or later. Browser checks
need the optional development dependencies and Playwright's Chromium:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
```

On Windows, use `py -m venv .venv`, then `.venv\Scripts\Activate.ps1` in
PowerShell. On Linux, install browser system dependencies with
`python -m playwright install --with-deps chromium`. These steps download
tools; scanning and replay stay offline.

## Checks

```sh
python3 -m unittest discover -s tests
for f in web/*.js; do node --check "$f"; done
node --test tests/*.cjs
python3 tests/browser_check.py
python3 tests/browser_video_check.py
python3 rewind.py --demo --output out/demo.html
```

`tests/browser_check.py` finds elements by id and does not pin the opening or
milestone wording. Use `--skip-profiles` to skip the level and badge gallery.
Browser checks use invented data by default; pass `--replay out/example.html`
to check a chosen file, and `--chrome /path/to/chrome` to pick a browser.

Tests never read the machine's own agent history and make no model calls.

## Demo helpers

These flags work only with `--demo`. They use invented history, so screenshots
and reviews never touch a real one.

```sh
# Force one personality: conductor, switchboard, prism, night-owl, supernova,
# pulsar, loyalist or original.
python3 rewind.py --demo --demo-persona night-owl --output out/persona.html

# Add parents with many sub-agents, to check a crowded scene.
python3 rewind.py --demo --demo-dense --output out/dense.html
```

The default demo is identical on every run. A forced personality shows example
numbers, so its facts can differ from the demo's counters.

To preview every level, badge and personality with invented activity:

```sh
python3 scripts/preview_profiles.py --output out/profile-preview
```

## Command-line video export

The page's own **Save My Video** needs no setup. The command-line export
records the same replay with Playwright's Chromium and needs `ffmpeg` and
`ffprobe` (5.1 or later) on your PATH:

```sh
python3 scripts/export_video.py out/rewind.html --output out/agent-rewind.mp4
```

- Output is 1080p at 30 fps, two-pass H.264, aiming for about 10 MB. Use
  `--target-size-mb 8` for another size or `--crf 20` for constant quality.
- `--preview-only` opens a refreshed interactive preview without recording.
  `--refresh` also records a new MP4. Each run writes a new timestamped file
  unless `--output` is given.
- `--no-open` suits unattended runs. `--no-open-video` opens only the HTML.
- A `-poster.png` beside the MP4 saves the opening screen as a cover image, and
  each preview writes a `.pacing.json` audit of its schedule.

## Brand fonts

The page is designed for Cyera's brand typeface, which is licensed and not part
of this repository. Without it, every build uses system sans-serif fonts, and
that is what the checks cover.

If you hold a licence, place the font files in `assets/brand-fonts/`
(git-ignored) and a local build embeds them. Such a file contains licensed font
data, so do not share it. Build with `--no-fonts` for anything you share.

## Platform notes

Default discovery was developed against macOS layouts. Explicit `--root` paths
work elsewhere. CI checks the readers against synthetic fixtures on Linux,
macOS and Windows; it does not certify every tool's default path on every
platform.
