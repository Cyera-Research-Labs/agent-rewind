# Data model

How Agent Rewind works out which systems your agents reached and which logins
they used, and what the exported HTML contains. Everything here is derived from
tool names and shell program names. Agent Rewind never sees tokens or keys, and
never exports commands, paths or arguments.

## Access labels

Each tool call gets an access label.

- **Built-in tools** give Shell, Files, Web or Agents from the tool name. Agents
  covers Agent, Task, SendMessage, Workflow, ListAgents, TaskStop and
  TaskOutput. An agent that has sub-agents always shows Agents.
- **Shell commands.** Only program names are read, never arguments. Quoted text
  and heredoc bodies are ignored; `sudo`, `env`, `timeout` and `nohup` are
  skipped; `bash -c` and `-lc` scripts are read.
- **Programs that may stay local** count as reaching a system only when they
  do: `git` for push only, `terraform` for init, plan, apply and import, `helm`
  for install, upgrade, pull and push, and `rsync` only when it names a remote
  host. The subcommand or host is read in memory to decide and is never stored.
  Every other git command is Local Git, since a pull, fetch or clone may be of
  a public repository.
- **MCP tools** match a system by whole words only. A named server matches by
  its server name (so `mcp__search__google_search` is a local search tool, not
  Google). A connector whose server name is a UUID matches by its tool names.
- **Web** includes `curl` and `wget` run from a shell.

Labels fall in two groups.

**Systems outside this computer** are the only ones counted as systems: GitHub,
GitLab, Slack, Notion, Jira, Confluence, Atlassian, Linear, Figma, Salesforce,
HubSpot, HiBob, Zoom, Asana, Gmail, Google Drive, Google Calendar, Google
Sheets, Google Docs, Google Slides, Google Workspace (a Google server that is
not one specific product), Snowflake, AWS, Google Cloud, Azure, Kubernetes,
Terraform, Remote hosts, Git remotes, Browser control and Other connectors.
Other connectors is every connector that cannot be named, counted as one and
shown on the page as "Other Claude connectors". Remote hosts likewise counts
every other computer as one.

**Places on this computer** are never counted: Shell, Files, Docker, Local Git,
Agents, Web, Databases and Other tools (a local MCP tool).

The systems number is defined once, as `data.identities.systemCount`. The
command line, the personality rules and the access list all use it.

## Channels

Each event with access also has `via`, a map of access label to the channel it
was reached through.

| Channel | Meaning | Comes from |
| --- | --- | --- |
| `connector` | A connector login, or a named MCP server that points at a system | MCP tool calls (`mcp__...`) |
| `cli` | A command-line tool using credentials on this computer | Program names in a shell command, such as gh, git, aws, gcloud, kubectl, snowsql, ssh |
| `local` | The local shell, files, local MCP tools or delegation, under your own user account | Shell and Files tools, Other tools, Agents |
| `web` | A web fetch or web search | WebFetch, WebSearch, curl, wget |

When one event reaches the same label through several channels, the most
specific one is kept in this order: connector, cli, web, local. A shell call
always gives Shell as `local`, plus one `cli` label per recognized program. The
summary counts each channel once per agent.

## Identities

An identity is a credential an agent authenticates with: your user account, a
command-line login or a connector login. Agents and sub-agents are the actors;
identities are what they use. A sub-agent acts through the identities of the
agent that started it and has none of its own. Public web pages and the tools
built into a coding app are never identities.

The screens present this as access: each system with how agents got in. The
word "identity" appears on the About page only.

Rules, per tool call, in this order. Servers are matched on the whole name,
lower case with "-" read as "_", never on part of it.

| Tool call | Identity | Kind |
| --- | --- | --- |
| MCP server named as a UUID | One connector login, named after its product when its tool names point at exactly one (see below), else an unnamed connector | `connector` |
| App-internal MCP server: any `ccd_*`, `terminal`, `visualize`, `scheduled-tasks`, `Claude_Browser` | None, and no access label | none |
| Browser-control server: `claude-in-chrome`, `Claude_in_Chrome`, `Control_Chrome` | None. Shown only as the system "Browser control" | none |
| Any other named MCP server | None, a local tool ("Other tools"), unless its server name is a known system by whole word, which makes a connector named after it | none or `connector` |
| `gh` | GitHub CLI token | `cli` |
| `git push` | Git credentials | `cli` |
| `ssh`, `scp`, `rsync` to a remote host | SSH keys | `cli` |
| `aws`, `gcloud` or `gsutil`, `az`, `kubectl`, `snowsql`; `helm` install, upgrade, pull, push; `terraform` init, plan, apply, import | AWS, Google Cloud, Azure, Kubernetes, Snowflake, Terraform credentials | `cli` |
| Shell, files, Docker, agent tools (including local `git`, local `rsync`, `psql`, `mysql`) | Your user account | `account` |
| `curl`, `wget`, WebFetch, WebSearch | Not an identity. Still shown under what agents accessed | none |

Browser control is a system, never an identity. `psql` and `mysql` are tools,
not identities.

Connectors are counted per MCP server, not per system. The server part of
`mcp__<server>__<tool>` is hashed in memory and the raw name is never exported
or printed. Two servers for the same product become "Slack connector" and
"Slack connector 2", most used first.

### Naming connectors

Connectors added in Claude sync into coding apps under a UUID server name, so
the product cannot be read from the server. Each one is still a separate login.
Agent Rewind names it from the tool names it was used with. Tool names are the
product's own schema, never what you wrote. `SIGNATURES` in `rewind.py` is a
fixed table of distinctive tool names per product, and the rules are
conservative:

- One **strong** tool name of a product names the connector. A **moderate**
  name needs a second, different one from the same product. Products whose
  moderate names are generic verbs need more: Google Drive, Asana and Figma
  need three, and Google Calendar is never named on moderate names alone.
  Generic issue names (`get_issue`, `list_issues`) are not in the table, so a
  GitHub connector is never read as Linear.
- Any sign of a second product, even one moderate tool, or a tool word that
  names another system, leaves the connector unnamed. Gmail and Google Drive
  are two logins, so a server that shows both stays unnamed.
- Jira and Confluence tools together name it "Atlassian".
- The whole connector is judged by all its tool names, then its calls are
  relabelled, so the access list shows it by name too.

The table is a best effort from published tool names, not a guarantee. A
connector from another product that uses enough of the same names could be
named wrongly; the thresholds make that unlikely.

A connector that stays unnamed is still counted. The page shows unnamed
connectors as one line, never one by one.

## The export

The HTML carries one JSON object in `<script id="rewind-data">`. It uses an
explicit schema: only listed fields are written.

- **Sessions.** Anonymous ids and labels (`agent-0001`), tool, role (agent or
  sub-agent), parent, start and end, and events. Every session counts in
  `agentsStarted` or `subagentsStarted`.
- **Events.** A timestamp, a model name, token counts, access labels, `via`
  channels and `idn`, a list of integer positions in `identities.list`. No key,
  hash, server name, tool name or connector id is written.
- **Model names** must look like a model id. Anything else is exported as
  "Unknown model".
- **Links.** Which agent sent a message to which, and when. No text.
- **`identities.list`** is `[{id, name, kind, agents, usedBy}]`, most used
  first. `id` is a 1-based position, `kind` is `account`, `cli` or `connector`,
  and `agents` (repeated as `usedBy`) is how many agents and sub-agents used it
  at least once. Connector rows also have `named`.
- **`identities.unnamedConnectors`** is `{count, usedBy}`. `usedBy` is not the
  sum of the rows, since one agent can use several.
- **`identities.systems`** maps each access label to
  `{agents, counted, via: {connector, cli, local, web}}`. `counted` says whether
  it is a system (true) or a place on this computer (false). Channel counts can
  add up to more than `agents`.
- **`storage`** is `[{harness, bytes, label, location, oldest}]`, with labels
  and locations from fixed maps.
- **`invite`** is `{url, prompt, public}`: fixed text from `REPO_URL`,
  `INVITE_PROMPT` and `REPO_PUBLIC` in `rewind.py`, never built from history.

The demo (`--demo`) uses invented sessions and channels, and always leaves
five sessions with no access.
