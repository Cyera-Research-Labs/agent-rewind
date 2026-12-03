# Agent Rewind

![Agent Rewind: Your year in agents](docs/images/cover.png)

**Your year in agents.** Agent Rewind, by Cyera, turns your coding-agent history
into an animated replay you watch in your browser, then a card you can share.

It shows the agents you started, the sub-agents they started, the AI tokens they
used, and every system they reached, with how they got in. Each login an agent
uses is a non-human identity. This is a first look at yours.

**Your history stays on your computer.** Agent Rewind reads local records without
changing them. It doesn't upload your data or call an AI model, and the replay
works offline. If you ask your coding agent to run it (option 1 below), that
agent sees what the run prints: counts and the output path.

## What you get

<p>
  <img src="docs/images/replay.png" alt="The replay: agents, sub-agents and the systems they reached" width="64%">
  <img src="docs/images/card.png" alt="Your share card" width="34%">
</p>
<p>
  <img src="docs/images/map.png" alt="The access map: one line from You to each system your agents reached" width="49%">
  <img src="docs/images/pack.png" alt="Your agent pack: crew, personality and systems" width="49%">
</p>

Screenshots use invented demo history.

- **The replay.** Every agent and sub-agent on one map, with product logos,
  agent-to-agent messages and a moving calendar. About 1 to 3 minutes.
- **Counters.** Agents started, sub-agents started, AI tokens, and the systems
  your agents reached. See All lists each system with how agents got in (a
  connector or the command line) and how many agents used it.
- **The access map.** After the replay, one line from You to each system your
  agents reached. Click a system to see when it was reached and its busiest
  agents.
- **Your agent pack.** Three cards: your crew, your agent personality and the
  systems your agents reached. Click a card to turn it over and read what it
  counts.
- **Your card.** One agent personality out of eight, with three counts, as a
  4:5 post or a 9:16 story. Save it as an image or save the whole replay as a
  video. Sharing copies the card so you can paste it into a post.
- **Storage and tidy-up.** How much agent history sits on your computer, and a
  prompt your own agent can use to review old items. Agent Rewind never deletes
  anything.
- **About.** How every number is counted, and what the history could not show.

## Quick start

You need Python 3.9 or later and a current browser. No packages or accounts.
Apple's built-in `python3` works.

1. **Ask your coding agent.** Paste this into Claude Code, Codex or Cursor on
   your computer:

   ```text
   Run https://github.com/Cyera-Research-Labs/agent-rewind locally and show me a rewind of my coding-agent history. Read RUN.md before running.
   ```

   Your agent handles setup, opens the replay and offers to save a video. It
   follows the text in [RUN.md](RUN.md), so read that file yourself first, or
   use option 3.
2. **Double-click a Start file.** Download the repository, then double-click
   `Start Agent Rewind.command` (Mac) or `Start Agent Rewind.bat` (Windows). A
   window opens, builds the replay in `out/` and opens it. The Start files are
   not signed, so your computer may block them. Do not change security settings
   or click past the warning. Use option 3 instead.
3. **Run one command** from the repository folder:

   ```sh
   python3 rewind.py --time-zone auto --open
   ```

   On Windows: `py -3 rewind.py --time-zone auto --open`.
   Windows Python has no time-zone database of its own. Run
   `py -m pip install tzdata` once so `--time-zone auto` can find yours.

[START-HERE.html](START-HERE.html) shows the same three ways with copy buttons.
It explains and does not run anything.

To try it with invented history first:

```sh
python3 rewind.py --demo --output out/demo.html --open
```

## Supported coding agents

Agent Rewind scans the past 365 days of the records these tools keep on your
computer, and writes `out/rewind.html`.

| Tool | Where its history is read from |
| --- | --- |
| Claude Code | `~/.claude/projects/**/*.jsonl`, including sub-agents |
| Codex | `~/.codex/sessions/**/*.jsonl` and `archived_sessions` |
| Pi | `~/.pi/agent/sessions/**/*.jsonl` |
| OpenCode | `~/.local/share/opencode/opencode.db` |
| Gemini CLI | `~/.gemini/tmp/*/chats/session-*.json` and `.jsonl` |
| GitHub Copilot CLI | `~/.copilot/session-state/*/events.jsonl` |
| Cursor | `~/.cursor/chats/*/*/store.db` and the editor database `User/globalStorage/state.vscdb` |

Only records a tool still keeps can appear, so your history may be shorter
than a year. Source files are opened read-only and never modified. What each
tool records differs; see [how it works](docs/how-it-works.md).

## Options

```sh
python3 rewind.py --days 30                              # a shorter window
python3 rewind.py --since 2026-09-01 --until 2026-09-08  # exact dates
python3 rewind.py --root claude="$HOME/.claude"          # scan only this home
python3 rewind.py --time-zone Europe/London              # or "auto"
python3 rewind.py --output out/mine.html --open          # where to write it
python3 rewind.py --omit-first-message                   # skip the first-message pause
```

- `--since` is inclusive and `--until` is exclusive. Dates without a time zone
  use UTC.
- `--root HARNESS=PATH` replaces default discovery. It accepts a tool's home
  folder or a single JSONL file, and can be repeated.
- `--time-zone` sets the zone for profile days and the Night Watch badge.
  `auto` uses this computer's setting. Without it, profile days use UTC.
- `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `PI_CODING_AGENT_DIR` and
  `PI_CODING_AGENT_SESSION_DIR` are respected.

## Privacy

- **Read-only and local.** The scanner uses only Python's standard library. It
  makes no network request, no model call and sends no telemetry.
- **The page is sealed.** The replay is one HTML file with everything inside
  it. A Content Security Policy blocks every network connection.
- **What the file holds.** Activity dates, model names, token counts, anonymous
  agent labels, which agents messaged each other, and the fixed names of the
  systems agents reached.
- **What it never holds.** Prompts, message text, commands, arguments, file
  paths, server names, connector ids, keys or tokens.
- **Before you share.** The card and the video show counts only. The HTML file
  itself shows your activity dates and work patterns, so review it before you
  send the file to anyone. Use `--demo` for public examples.

[SECURITY.md](SECURITY.md) has the full boundary and how to report a problem.

## Documentation

- [How it works](docs/how-it-works.md): what the replay shows, how tokens and
  messages are counted, personalities, levels and badges.
- [Data model](docs/data-model.md): how systems and logins are worked out from
  tool names, and what the export contains.
- [Pacing](docs/pacing.md): how a year is fitted into a few minutes.
- [Development](docs/development.md): project layout, checks, demo helpers and
  the command-line video export.
- [RUN.md](RUN.md): instructions for a coding agent that runs Agent Rewind for
  someone.
- [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md): how to work on
  the project.

## License

The code and the original artwork drawn in code use the MIT license. The Cyera
logo, the persona photos in `assets/personas/` and the third-party product
logos in `web/logos.js` are excluded from it. No fonts are bundled. See
[LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
