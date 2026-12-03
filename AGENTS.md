# Agent Rewind: guide for coding agents

Agent Rewind is a standalone, deterministic replay of a person's local
coding-agent history. This file holds the rules for agents working in this
repository. The user's current instructions take precedence.

## Running a rewind for someone

- If you were asked to generate a person's rewind, follow [RUN.md](RUN.md).
- Keep native history and generated files out of your context and out of any
  external service. Do not paste their contents into chat, upload them or use
  remote previews. Hand over local file links.
- A request for a video already authorizes the export. Otherwise generate the
  interactive replay first and offer the video.

## Privacy rules

- Scanner reads are local and read-only, including SQLite connections.
- No model calls, telemetry, uploads or external page assets in scanning,
  generation or playback. The page keeps `connect-src 'none'`.
- The export uses anonymous agent labels. Never export file paths, prompts,
  message text, commands, arguments, server names, connector ids, credentials
  or whole transcripts.
- Never put real connector ids, paths, prompts or message text in code, tests
  or fixtures. Tests use invented data and never read the machine's own
  history.
- Never put credentials in source, fixtures, shell commands or diagnostics.
- Keep real-history output, videos and screenshots in `out/`, which is
  git-ignored. Never commit or force-add it.
- No fonts are committed. Licensed brand fonts may exist only in the
  git-ignored `assets/brand-fonts/`.

## Truth rules

- Everything on screen must be true, traceable to the user's own data and a
  stated rule, short and plain. No filler and no overclaims.
- Count recorded usage only. Missing usage is unavailable, not zero. Do not
  infer tokens from message lengths.
- Distinguish per-request usage, cumulative counters, cache reads and writes,
  and session totals. Do not count streaming updates or copied responses twice.
- Timestamps describe observed activity, not process uptime. Records without
  usage are brief pulses, not continuous activity.
- Draw a message between agents only when an explicit send record resolves its
  recipient unambiguously. A send is an attempt, not delivery.
- Levels, badges and personalities are fixed rules on the person's own history.
  Never show percentiles or comparisons with other people.
- Coverage describes the records that exist. It never proves a history is
  complete or why older records are gone.

## Terms

- **Agents started** and **sub-agents started**. Never "helpers".
- **AI tokens**: usage, not access tokens.
- **Systems**: places outside this computer that agents reached, with how they
  got in (a connector or the command line). Places on this computer and the
  public web are not systems.
- **Identity**: a login an agent uses. The word appears on the About page only.
  See [the data model](docs/data-model.md).
- Use everyday language on screen. Put detailed qualifications in About, not in
  the story captions.

## Design rules

- Cyera palette only. The official logo is never recolored, redrawn or
  stretched.
- Product logos identify the tools and systems. Do not invent logos.
- Agents keep fixed positions once they appear. Hovering never pauses the
  replay. Pauses resume by themselves.
- Every animation has a reduced-motion fallback and every control has a
  visible focus state.
- Text stays large and legible. Scroll or remove clutter instead of shrinking
  text. Check desktop, phone and phone-landscape sizes.
- Personalities are archetypes shown as photos. Never use an actor, film or
  character name or likeness.

## Working style

- Write directly and concisely. No marketing copy, and no em dashes or en
  dashes in authored prose.
- Publishing and pushing need the maintainer's instruction.
- The scanner uses only Python's standard library. Playwright, Chromium and
  ffmpeg are development and export tools, not runtime requirements.

## Verification

For code changes, run the checks in [docs/development.md](docs/development.md):

```sh
python3 -m unittest discover -s tests
for f in web/*.js; do node --check "$f"; done
node --test tests/*.cjs
```

For visible behavior, also run `tests/browser_check.py`, and for video changes
`tests/browser_video_check.py`. Verify real behavior: smooth counters, exact
paused and final totals, seeking, restart, the reading pauses, readable text
and no clipped content. Add a synthetic regression fixture when changing
accounting, privacy or playback.

The implementation map is in [docs/development.md](docs/development.md).
