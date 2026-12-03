# How it works

What Agent Rewind shows, and how each number is counted. For how systems and
logins are worked out, see the [data model](data-model.md).

## The flow

1. **Opening.** Four steps explain what happens. Playback begins only when you
   press Play My Rewind.
2. **The replay.** Agents appear on one map as your history plays. Counters
   float over the scene and a calendar timeline carries a moving cursor.
3. **The access map.** One line from You to each system your agents reached.
4. **Your agent pack.** Three cards: crew, personality, systems.
5. **The card page.** Your personality, with tabs for Access, AI tokens, Level
   and Storage, and the share card.

Controls: drag the timeline to seek, use the corner controls to pause or change
speed, Space toggles playback, and the left and right arrows seek. Hovering an
agent shows its card and never pauses the replay. Reduced-motion preferences
turn off decorative motion. **About this replay** explains coverage and what
the scanner skipped.

## Time

Every agent uses the same elastic clock. Quiet gaps are compressed and busy
moments get a little more room, without reordering anything. Order and overlap
come from recorded timestamps. The schedule aims for roughly 165 seconds for a
detailed year, and sparse histories get a shorter cut. See [pacing](pacing.md)
for the rules.

- The last recorded activity is not proof that an agent shut down.
- Sources without usage appear as brief pulses at their recorded timestamps,
  not as sessions that stay active between sparse records.
- A short fading trail keeps brief sessions visible for 1.1 seconds. Message
  flights last 3 seconds and reveal both agents. These are visual traces, not
  claims that the agents were live at the same moment.

The replay pauses for the first two distinct tools, the first message between
two agents that the history names, the first sub-agents, and the point from
which most sessions have usage records. Later arrivals show a caption while
playback continues. Pauses resume by themselves. Use `--omit-first-message` to
drop the first-message pause.

## Tokens

Tokens are recorded input plus output, including cache reads and writes.
Reasoning already included in output is not added again.

- Claude Code streaming updates count once per response.
- Codex cumulative counters become increments. Increments that span unknown
  requests use **Unknown model**.
- Pi usage counts once per entry.
- OpenCode reads message-level usage.
- Gemini CLI counts cached input once and includes reported thinking tokens in
  output. Repeated message updates are deduplicated.
- GitHub Copilot CLI records model totals at shutdown. They are placed at their
  recorded end time, not spread over invented turns.
- Cursor contributes timestamps and model names only. Its token counters are
  not assumed to be request usage.

Missing usage is unavailable, not zero. Nothing is inferred from message
lengths. Counters ease between recorded updates; pausing or seeking shows the
exact recorded totals. These are usage counts, not prices.

## Messages between agents

A connection is drawn only for an explicit Claude Code `SendMessage` call whose
recipient matches exactly one known agent in the same home. A connection is a
send attempt, not confirmed delivery. Unresolved names and broadcasts are left
out and reported under **About this replay**. Message text is never read into
the export. Team configuration, inbox reconstruction and message extraction for
other tools are not supported.

## Coverage

Coverage describes the records that still exist, not proven completeness.

- Claude Code's `history.jsonl` index can keep timestamps and session ids after
  full transcripts are gone. Sessions found only there appear in muted gray,
  with timing only. Their prompts are not exported.
- A range with no usage at all is marked unavailable. Mixed coverage stays
  partial.
- A week counts toward the coverage transition only when more than 90% of the
  sessions starting that week have usage and model records, and every later
  week does too.
- The scanner tolerates malformed records and reports what it skipped. Copies
  made by forks and branches are deduplicated by response and entry ids where
  the tool provides them.

Symlinked and duplicate homes are deduplicated. Sibling homes such as
`.claude-bedrock` and `.codex-personal` are discovered when their native markers
exist. On Windows the Cursor editor database is read from `%APPDATA%\Cursor\User`.
OpenCode is read only from `~/.local/share/opencode`; pass another location with
`--root opencode=PATH`.

## Personality

Everyone gets exactly one agent personality, chosen by fixed rules in a fixed
order: The Red Giant, The Satellite, The Constellation, The Eclipse, The
Supernova, The Orbiter and The Moon, with The Galaxy when no rule fits. Each is
shown as one photo. The same data always gives the same personality, and the
back of the card shows the numbers its rule checked.

## Levels and badges

Levels look at up to 30 calendar days ending at the latest recorded activity.

| Level | Rule |
| --- | --- |
| Uncharted | Under 14 days of history |
| Stargazer | Under 8 active days |
| Orbiter | 8 or more active days |
| Voyager | 20 active days and 40 active hours |

An active day or hour contains a recorded event. Levels are fixed thresholds on
your own history, not comparisons with other people.

Badges use the whole replay. Every earned badge is shown, in this order.

| Badge | Rule |
| --- | --- |
| Mission Control | 5 resolved messages between agents across 2 days |
| Scout | 6 models with usage on at least 3 days each (regional and dated aliases merge) |
| Night Watch | 60% of active hours between 10 pm and 6 am, with at least 10 active hours and 3 nights |
| Comet | 20 agent sessions started within one hour |

Night Watch and The Eclipse need a time zone. Pass `--time-zone auto` or an
IANA name such as `Europe/London`; the Start files pass `auto`. Without one,
profile days use UTC and Night Watch is unavailable. The calendar timeline
always uses UTC. The time zone name is stored in the HTML file. It hints at
where you are, so check it before you send the file itself to anyone. The card
and the posts never show it.

## Storage and tidy-up

The Storage tab shows the size of each tool's history on this computer and the
oldest record each tool still keeps. Sizes come from file metadata only, each
file once. The number is the size of the files Agent Rewind found, which can be
less than the folder holds. Locations are fixed generic names such as
`~/.claude`; real paths and user names are never exported. Storage is not on
the share card.

**Tidy Up Your Agent History** copies a fixed prompt for your own coding agent:
read-only first, only old unused items, a review list, confirmation per item
and for the whole list, Trash instead of permanent delete, and suggestions only
for access to revoke. Agent Rewind never deletes anything itself.

## Video

**Save My Video** on the card page renders the replay at 1080p and 30 fps in
your browser, frame by frame, so slow encoding never drops frames. It runs
offline. The file is an MP4, or WebM when the browser offers VP9 without H.264.
A browser with WebCodecs video encoding is required; others show a message. The
video runs the replay, the map, the pack and the card. For a command-line
export, see [development](development.md#command-line-video-export).
