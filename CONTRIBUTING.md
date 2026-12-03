# Contributing

Keep scanning, generation and playback local and offline. The scanner must use
only Python's standard library. Browser and video dependencies are optional
development tools.

Follow the setup and verification commands in [docs/development.md](docs/development.md),
and the rules in [AGENTS.md](AGENTS.md). Add a synthetic
regression fixture when changing accounting, privacy, native identity handling,
or playback behavior. Never use a contributor's real agent history in tests.

Parser changes should identify the native format and version examined, explain
whether usage is per request or cumulative, and demonstrate deduplication.
Missing usage must remain unavailable. A send record establishes an attempt,
not delivery.

Keep generated HTML, recordings, local databases and transcripts in `out/`.
Before committing, inspect `git diff --cached` and `git status --short`.
Do not force-add ignored history or diagnostics.

Pull requests should explain the observed problem, resulting behavior, and
checks run. Include synthetic screenshots for visible changes. Do not attach
real-history exports to issues or pull requests.

CI runs the Python suite on Linux, macOS and Windows with Python 3.10 and 3.14,
and on Linux with Python 3.9, the oldest supported version (Apple's built-in python3).
Clock tests use Node 22. Browser checks use isolated Chromium on Linux.
The platform matrix checks synthetic readers; it does not certify discovery of
every harness's native storage on every operating system.
