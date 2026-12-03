# Run Agent Rewind for someone

The person can skip the agent and run one command themselves from the folder:
`python3 rewind.py --time-zone auto --open` (`py -3 rewind.py --time-zone auto --open`
on Windows). An agent following this guide runs only that command, plus setup and
an optional video export the person asks for.

Use this guide when asked to generate a person's rewind. Run commands on the
computer that holds their coding-agent history. A remote checkout without that
history cannot generate their rewind; do not ask them to upload transcripts.

## Keep the history local

- Use the scanner to read native records locally and read-only. Do not open
  transcripts, databases, generated HTML, screenshots or video in the agent's
  context, attach them to chat, or send them to another model or service.
- Do not upload, publish, commit or push history, exports or diagnostics. Do not
  use hosted previews, tunnels, remote rendering, telemetry or external assets.
- Downloading this repository and missing tools is setup traffic. Scanning,
  replay generation, playback and video encoding must stay local.
- Keep command output in local files when it may contain history-derived
  information. Report completion and local artifact links, without quoting
  history, usage totals, model lists or activity dates in chat.
- Exported files still contain activity dates, model names, usage and send
  relationships. Anonymous labels do not make them public. Sharing is the
  person's separate decision.

These are instructions for the running agent, not a technical guarantee about
its provider. The tool itself requires no model calls. If the person requires
no network traffic at all, use already installed tools and manual local execution.

## Generate and present the replay

1. Download or clone the repository, https://github.com/Cyera-Research-Labs/agent-rewind,
   to a local directory. Read its `AGENTS.md` and this guide. Use Python 3.9 or
   later; scanning needs no Python packages.
2. From the repository directory, generate a new output without overwriting
   an earlier rewind:

   ```sh
   mkdir -p out
   python3 rewind.py --time-zone auto --output out/my-rewind.html --open > out/my-rewind.log 2>&1
   ```

   Choose a fresh filename for each run, including the log. This scans the past
   365 days of available supported history and opens a standalone local HTML
   file in the default browser. `--time-zone auto` reads this computer's time zone
   (The Eclipse and the Night Watch badge need one) and is skipped with a note if
   it cannot tell. Do not start a public web server.
3. Give the person an absolute, clickable local link to the HTML. Let them view
   their history in their browser. Do not send a screenshot back to the agent
   for inspection. The replay's **About this replay** section explains missing
   records and coverage.
4. If no history is found, have the person check that this is the right computer
   and provide a local native-history location if needed. See the README's
   `--root` options. Do not substitute demo data and call it their history.
5. Offer a local video export. If their prompt already requests a video, proceed
   without asking again. Otherwise, finish with the interactive replay and
   explain that **Save My Video** on the card page creates a video locally in their
   browser. They can also request an MP4 from their agent.

## Start without an agent

A person can also double-click `Start Agent Rewind.command` (Mac) or
`Start Agent Rewind.bat` (Windows) in the downloaded folder, or open
`START-HERE.html` for the three ways to start. A web page cannot open Terminal, so
START-HERE explains and does not run anything. The launchers check for Python 3.9 or
later, write a new file in `out/` and open it. The launchers are not signed, so a
Mac or Windows may block them. Never tell the person to change security settings or
click past the warning; point them to the one command above instead. Never run a
launcher on someone's behalf to look at their replay.

For diagnostics, inspect source code and use synthetic `--demo` data. Leave
real-history logs local. Do not run live coding-agent sessions to test the tool.

## Save a video

The card page's **Save My Video** button needs no setup or companion file. It
renders and encodes locally at 1080p/30 fps, using MP4 when supported and WebM
otherwise. The browser must support WebCodecs video encoding. A user can cancel
and retry; the interactive replay remains available throughout.

For a command-line MP4 export, use Playwright, Chromium, `ffmpeg` and `ffprobe`. Reuse installed
tools where possible. If needed, install the Python tools in an isolated
environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
```

On Windows, use `py -m venv .venv`, activate with
`.venv\Scripts\Activate.ps1`, and use `python` in place of `python3`.
Install `ffmpeg` and `ffprobe` through the platform's package manager if missing.
On Linux, Chromium may also need system dependencies; see the README.

Export from the existing replay without rescanning:

```sh
python3 scripts/export_video.py out/my-rewind.html --output out/my-rewind-video.mp4 > out/my-rewind-video.log 2>&1
```

Choose unused output and log names. This records the actual animation locally
at 1080p/30 fps, including reading pauses, and targets roughly 10 MB. It opens
the companion HTML before recording and the MP4 when encoding finishes.

The companion HTML also has the **Save My Video** button and works
independently of the MP4. If opening the MP4 plays it in the browser, use its
save action or the local file directly.

Verify locally that the MP4 exists and use `ffprobe` to check duration,
1920×1080 resolution and 30 fps. Keep diagnostic output local. Hand over absolute
local links to both the companion HTML and MP4. If encoding fails, leave the
interactive replay available and report that the video was not created.
