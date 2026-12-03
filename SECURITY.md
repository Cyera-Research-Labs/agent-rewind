# Security and privacy

Agent Rewind reads local coding-agent records. It has no model calls, telemetry,
uploads, or network dependencies during scanning, generation or playback.
Installing development tools is a separate operation that requires downloads.

Exports contain timestamps, harness and model names (a model name that does not
look like a model id is replaced with "Unknown model"), recorded usage, anonymous
session labels, resolved send relationships, and the systems and identities agents
reached: fixed system labels (for example GitHub, Slack, Git remotes), how each was
reached (connector, command line, local or web) and identity kinds (your user
account, a command-line login or a connector login, named only by its product).
Raw server names, commands, arguments and keys are never exported. They can reveal work patterns
even though message bodies, raw recipient names and filesystem paths are omitted.
Treat real-history exports as private unless you have reviewed their contents.

The HTML exporter uses an explicit record schema, replaces session identifiers,
escapes embedded JSON, and embeds all page assets. The page blocks network
connections (connect-src 'none'). Share opens LinkedIn or X with a short post of
counts. Nothing is sent until you click. SQLite readers use read-only
connections. Browser checks run in an isolated browser context.

Use the synthetic `--demo` output when reporting an issue. Do not include real
transcripts, credentials, local database files or unreviewed exports.

For a vulnerability that could expose private data, use GitHub's private
vulnerability reporting if the repository offers it. If it is unavailable, open
an issue requesting a private contact channel without exploit details or private
data. Do not assume private reporting is enabled.
