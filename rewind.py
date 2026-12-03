#!/usr/bin/env python3
"""Build a private, self-contained replay. Python standard library only."""
from __future__ import annotations

import sys

# Checked before any newer module is imported, so an old Python gets a clear
# message instead of an import error.
if sys.version_info < (3, 9):
    sys.exit("Agent Rewind needs Python 3.9 or newer; this is Python "
             f"{sys.version_info.major}.{sys.version_info.minor}. Install a newer one "
             "(for example: brew install python, or download it from python.org) and run again.")

import argparse
import base64
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import webbrowser
import sources
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BASE = Path(__file__).resolve().parent
# The one address used by the invite, the README, RUN.md and START-HERE.html. A test
# checks they all match. REPO_PUBLIC says the address opens for anyone, so the share
# post, the video end card and the invite may carry it.
REPO_URL = "https://github.com/Cyera-Research-Labs/agent-rewind"
REPO_PUBLIC = True
INVITE_PROMPT = (f"Run {REPO_URL} locally and show me a rewind of my coding-agent history. "
                 "Read RUN.md before running.")
HARNESSES = ("claude", "codex", "pi", "opencode", "gemini", "copilot", "cursor")
# Persona ids the page can show. Only demo builds may force one, for design QA.
# Eight personas; "original" (The Galaxy) is the fallback when no rule fits.
PERSONAS = ("conductor", "switchboard", "prism", "night-owl", "supernova", "pulsar",
            "loyalist", "original")


def timestamp(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value):
            return None
        return value / 1000 if value > 100_000_000_000 else float(value)
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.replace(tzinfo=dt.tzinfo or timezone.utc).timestamp()
    except (ValueError, OverflowError):
        return None


def number(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def obj(value):
    return value if isinstance(value, dict) else {}


def short_id(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


# Access is classified from tool names, and from a shell command's program
# names, against fixed lists. Arguments, paths and command text are never kept.
SHELL_TOOLS = {"Bash", "BashOutput", "KillShell", "bash", "shell", "shell_command", "exec",
               "exec_command", "container.exec", "local_shell", "run_terminal_cmd", "write_stdin"}
FILE_TOOLS = {"Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Glob", "Grep", "LS",
              "read", "write", "edit", "grep", "find", "ls", "apply_patch", "view_image"}
WEB_TOOLS = {"WebFetch", "WebSearch", "web_search", "web_fetch"}
# Agent orchestration: spawning, messaging, waiting on and stopping other agents.
AGENT_TOOLS = {"Agent", "Task", "SendMessage", "Workflow", "ListAgents", "TaskStop", "TaskOutput",
               "TeamCreate", "TeamDelete", "spawn_agent", "send_input", "wait_agent",
               "close_agent", "resume_agent"}
# Whole-token names of external systems an MCP tool can point at. Browser and
# playwright are not here: a browser is never a system name (see BROWSER_CONTROL).
SYSTEMS = (("github", "GitHub"), ("gitlab", "GitLab"), ("slack", "Slack"),
           ("snowflake", "Snowflake"), ("notion", "Notion"), ("atlassian", "Jira"),
           ("jira", "Jira"), ("confluence", "Confluence"), ("linear", "Linear"),
           ("gmail", "Gmail"), ("gdrive", "Google Drive"),
           ("google", "Google Workspace"), ("figma", "Figma"), ("salesforce", "Salesforce"),
           ("zoom", "Zoom"), ("asana", "Asana"), ("aws", "AWS"), ("hibob", "HiBob"),
           ("hubspot", "HubSpot"))
SYSTEM_KEYS = dict(SYSTEMS)
# A server named after Google in general ("google") is one specific Google product
# when the same server name also holds exactly one of these whole words.
GOOGLE_PRODUCT_WORDS = {"gmail": "Gmail", "calendar": "Google Calendar", "drive": "Google Drive",
                        "docs": "Google Docs", "sheets": "Google Sheets", "slides": "Google Slides"}
# Programs that always reach a named system. Their identity is the credential
# the program uses (LABEL_CLI_KEYS). Shell, Files and the rest are local.
COMMANDS = {"gh": "GitHub", "aws": "AWS", "gcloud": "Google Cloud",
            "gsutil": "Google Cloud", "az": "Azure", "kubectl": "Kubernetes",
            "docker": "Docker", "snowsql": "Snowflake",
            "psql": "Databases", "mysql": "Databases", "sqlite3": "Databases",
            "curl": "Web", "wget": "Web", "ssh": "Remote hosts", "scp": "Remote hosts"}
# Programs that reach a system only for some subcommands (see cli_access).
# Only git push makes Git remotes a counted system. Clone, fetch, pull, ls-remote and
# remote update are shown as Local Git (they often read a public repo).
GIT_REMOTE = {"push"}
TERRAFORM_REMOTE = {"init", "plan", "apply", "import"}
HELM_REMOTE = {"install", "upgrade", "pull", "push"}
# Named external systems. Only these are counted as "systems"; everything else a
# tool call can reach is a place on this computer, a public web page or a local tool.
SYSTEM_LABELS = ({label for _, label in SYSTEMS} | set(GOOGLE_PRODUCT_WORDS.values())
                 | {"Atlassian"}
                 | {"GitHub", "Google Cloud", "Azure", "Kubernetes", "Terraform", "Snowflake",
                    "Remote hosts", "Git remotes", "Browser control", "Other connectors"})
# Shown as "On this computer" and never counted: shell, files, Docker, git without
# a remote, other agents, public web pages, databases and local MCP tools.
LOCAL_ACCESS_LABELS = {"Shell", "Files", "Docker", "Local Git", "Agents", "Web", "Databases",
                       "Other tools"}
ACCESS_LABELS = SYSTEM_LABELS | LOCAL_ACCESS_LABELS

SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "fish"}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
DASH_C = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")
# Words that start a segment without being the program: the next word is.
PASS_WORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}",
              "esac", "function", "coproc"}
# Words that start a segment whose remaining words are not a command.
DROP_WORDS = {"for", "case", "select"}
# Wrapper programs: (flags that take a value, long flags that take a value,
# positional words before the wrapped command). The wrapped command is classified.
WRAPPERS = {
    "sudo": ({"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t"},
             {"--user", "--group", "--host", "--prompt", "--chdir", "--role", "--type",
              "--other-user", "--close-from", "--chroot"}, 0),
    "doas": ({"-u", "-C"}, set(), 0),
    "env": ({"-u", "-C", "-S"}, {"--unset", "--chdir", "--split-string"}, 0),
    "timeout": ({"-k", "-s"}, {"--kill-after", "--signal"}, 1),
    "nohup": (set(), set(), 0),
    "time": ({"-f", "-o"}, {"--format", "--output"}, 0),
    "nice": ({"-n"}, {"--adjustment"}, 0),
    "ionice": ({"-c", "-n", "-p", "-P", "-u"}, set(), 0),
    "stdbuf": ({"-i", "-o", "-e"}, set(), 0),
    "setsid": (set(), set(), 0),
    "command": (set(), set(), 0),
    "builtin": (set(), set(), 0),
    "exec": ({"-a"}, set(), 0),
    "xargs": ({"-I", "-n", "-P", "-L", "-s", "-d", "-E", "-a", "-J"},
              {"--max-args", "--max-procs", "--delimiter", "--arg-file", "--max-lines"}, 0),
}


def shell_segments(text, start=0, nested=False):
    """Split shell text into commands, each a list of words.

    Quotes, comments and heredoc bodies are consumed, never split, so text inside
    them cannot look like a program. Command substitutions are parsed as commands.
    Returns (segments, index after the text or after the closing parenthesis).
    """
    segments, words, word = [], [], []
    has_word = False
    heredocs = []
    depth = 0
    i = start
    n = len(text)

    def finish_word():
        nonlocal word, has_word
        if has_word:
            words.append("".join(word))
        word, has_word = [], False

    def finish_segment():
        nonlocal words
        finish_word()
        if words:
            segments.append(words)
        words = []

    def read_plain_word(j):
        """A heredoc delimiter: quotes removed, ends at whitespace or an operator."""
        out = []
        while j < n and text[j] not in " \t\n;&|()<>":
            c = text[j]
            if c in "'\"":
                close = text.find(c, j + 1)
                close = n if close < 0 else close
                out.append(text[j + 1:close])
                j = close + 1
            elif c == "\\" and j + 1 < n:
                out.append(text[j + 1])
                j += 2
            else:
                out.append(c)
                j += 1
        return "".join(out), j

    while i < n:
        c = text[i]
        if c == "\n":
            finish_segment()
            i += 1
            for delimiter, strip in heredocs:
                while i < n:
                    end = text.find("\n", i)
                    end = n if end < 0 else end
                    line = text[i:end].rstrip("\r")
                    i = min(n, end + 1)
                    if (line.lstrip("\t") if strip else line) == delimiter:
                        break
            heredocs = []
        elif c in " \t":
            finish_word()
            i += 1
        elif c == "\\":
            if text.startswith("\n", i + 1):
                i += 2
            elif i + 1 < n:
                word.append(text[i + 1])
                has_word = True
                i += 2
            else:
                i += 1
        elif c == "'":
            close = text.find("'", i + 1)
            close = n if close < 0 else close
            word.append(text[i + 1:close])
            has_word = True
            i = close + 1
        elif c == '"':
            i += 1
            has_word = True
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    word.append(text[i + 1])
                    i += 2
                elif text.startswith("$(", i):
                    inner, i = shell_segments(text, i + 2, True)
                    segments.extend(inner)
                    word.append("$()")
                else:
                    word.append(text[i])
                    i += 1
            i += 1
        elif c == "#" and not has_word:
            end = text.find("\n", i)
            i = n if end < 0 else end
        elif c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i):
            i += 2
            strip = text.startswith("-", i)
            i += strip
            while i < n and text[i] in " \t":
                i += 1
            delimiter, i = read_plain_word(i)
            if delimiter:
                heredocs.append((delimiter, strip))
        elif c == "&" and word and word[-1].endswith((">", "<")):
            word.append(c)  # a redirection such as 2>&1, not a separator
            i += 1
        elif c in ";&|`":
            finish_segment()
            i += 1
        elif c == "(":
            finish_segment()
            depth += 1
            i += 1
        elif c == ")":
            finish_segment()
            if nested and depth == 0:
                return segments, i + 1
            depth = max(0, depth - 1)
            i += 1
        else:
            word.append(c)
            has_word = True
            i += 1
    finish_segment()
    return segments, n


def skip_wrapper(words, i, spec):
    """Index of the wrapped command after a wrapper's own flags, or None."""
    short, long, positional = spec
    while i < len(words):
        word = words[i]
        if word == "--":
            i += 1
            break
        if ASSIGNMENT.match(word):
            i += 1
        elif word.startswith("--"):
            i += 2 if word in long else 1
        elif word.startswith("-") and len(word) > 1:
            i += 2 if word in short else 1
        elif positional:
            positional -= 1
            i += 1
        else:
            break
    return i


def segment_programs(words, calls, depth):
    """Append (program name, the words after it) for the command in one segment.

    The words after the program are only read in memory to tell subcommands
    apart (git push from git status). They are never stored or exported.
    """
    i = 0
    while i < len(words):
        word = words[i]
        if ASSIGNMENT.match(word) or word in PASS_WORDS:
            i += 1
            continue
        if word in DROP_WORDS:
            return
        name = os.path.basename(word)
        if name in WRAPPERS:
            if name == "command" and words[i + 1:i + 2] in (["-v"], ["-V"]):
                return  # a lookup, not a run
            i = skip_wrapper(words, i + 1, WRAPPERS[name])
            continue
        if name in SHELLS:
            j = i + 1
            while j < len(words) and words[j].startswith("-") and words[j] != "--":
                if DASH_C.match(words[j]):
                    if j + 1 < len(words) and depth < 3:
                        calls.extend(program_calls(words[j + 1], depth + 1))
                        return
                    break
                j += 2 if words[j] in ("-o", "+o") else 1
        calls.append((name, words[i + 1:]))
        return


def program_calls(command, depth=0):
    """(program name, following words) for each command of a shell command line."""
    calls = []
    if isinstance(command, list):
        argv = [str(part) for part in command]
        if len(argv) > 2 and os.path.basename(argv[0]) in SHELLS and DASH_C.match(argv[1]):
            return program_calls(argv[2], depth)
        segment_programs(argv, calls, depth)
        return calls
    if not isinstance(command, str):
        return calls
    for words in shell_segments(command)[0]:
        segment_programs(words, calls, depth)
    return calls


def programs(command, depth=0):
    """Program names of a shell command line, without arguments."""
    return {name for name, _ in program_calls(command, depth)}


GIT_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                   "--config-env", "--exec-path"}
HELM_VALUE_FLAGS = {"-n", "--namespace", "--kube-context", "--kubeconfig", "--kube-token",
                    "--kube-as-user", "--kube-as-group", "--kube-apiserver", "--kube-ca-file",
                    "--registry-config", "--repository-cache", "--repository-config", "--burst-limit"}
# A rsync remote: host:path or user@host:path. A drive letter or a path with a
# slash before its colon is local, and rsync:// is a daemon, not an SSH login.
RSYNC_REMOTE = re.compile(r"^[^/\\:\s-][^/\\:\s]*:(?!//)")


def subcommands(rest, value_flags, count=1):
    """The first `count` non-flag words after a program, skipping its global flags."""
    found, i = [], 0
    while i < len(rest) and len(found) < count:
        word = rest[i]
        if word in value_flags:
            i += 2
        elif word.startswith("-") and len(word) > 1:
            i += 1
        else:
            found.append(word)
            i += 1
    return found


def rsync_is_remote(rest):
    """True when rsync names a remote host (host:path) or runs over ssh (-e ssh)."""
    for i, word in enumerate(rest):
        following = rest[i + 1] if i + 1 < len(rest) else ""
        if word.startswith("--rsh="):
            if "ssh" in word:
                return True
        elif word == "--rsh" or re.match(r"^-[A-Za-z]*e$", word):
            if "ssh" in following:
                return True
        elif word.startswith("-e") and "ssh" in word:
            return True
        elif (not word.startswith("-") and RSYNC_REMOTE.match(word)
              and not re.match(r"^[A-Za-z]:[\\/]", word)):  # a Windows drive path is local
            return True
    return False


def cli_access(calls):
    """Labels reached by command-line programs. Names only; arguments are dropped.

    Each label is a named system reached with a credential on this machine, or
    "Local Git" and the other local labels. Programs that can run without any
    credential count only for the subcommands or arguments that do reach out:
    git for push only (anything else is Local Git); terraform for
    init, plan, apply and import; helm for install, upgrade, pull and push; and
    rsync only when it names a remote host.
    """
    labels = set()
    for name, rest in calls:
        if name in COMMANDS:
            labels.add(COMMANDS[name])
        elif name == "git":
            sub = subcommands(rest, GIT_VALUE_FLAGS, 1)
            labels.add("Git remotes" if sub and sub[0] in GIT_REMOTE else "Local Git")
        elif name == "terraform":
            sub = subcommands(rest, set())
            if sub and sub[0] in TERRAFORM_REMOTE:
                labels.add("Terraform")
        elif name == "helm":
            sub = subcommands(rest, HELM_VALUE_FLAGS)
            if sub and sub[0] in HELM_REMOTE:
                labels.add("Kubernetes")
        elif name == "rsync" and rsync_is_remote(rest):
            labels.add("Remote hosts")
    return labels


UUID_SERVER = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Servers that ship inside a coding app (its task list, sessions, terminal, preview
# browser and so on). They need no login, so they give no identity and no access
# label. Matched on the whole normalised server name (lower case, "-" equals "_"),
# never on part of it. Every ccd_* server is one of these.
APP_INTERNAL = {"terminal", "visualize", "scheduled_tasks", "claude_browser"}
APP_INTERNAL_PREFIX = "ccd_"
# Tools that drive the person's real browser. They are a system ("Browser control"),
# not an identity: a browser session is not counted as a login.
# The app's own preview browser (Claude_Browser) and playwright are not either.
BROWSER_CONTROL = {"claude_in_chrome", "control_chrome"}


def mcp_parts(name):
    """(server, tool) of an MCP tool name, lower case, from the "__" segments."""
    lowered = name.lower()
    parts = lowered.split("__")
    if len(parts) >= 3:
        return parts[1], "__".join(parts[2:])
    rest = lowered.removeprefix("mcp_")
    tokens = re.split(r"[^a-z0-9]+", rest, maxsplit=1)
    return tokens[0], tokens[1] if len(tokens) > 1 else ""


def mcp_class(name):
    """What kind of MCP server a tool belongs to, and its normalised server name.

    "connector": a server named as a UUID, a claude.ai connector with its own login.
    "app": built into the coding app, no login. "browser": drives your real browser.
    "named": any other server, a local tool unless its tool names point at a system.
    """
    server, _ = mcp_parts(name)
    if UUID_SERVER.match(server):
        return "connector", server
    flat = server.replace("-", "_")
    if flat in APP_INTERNAL or flat.startswith(APP_INTERNAL_PREFIX):
        return "app", flat
    if flat in BROWSER_CONTROL:
        return "browser", flat
    return "named", flat


def mcp_named_system(name):
    """The one system a tool points at by whole tokens of its server, then tool, name.

    A "named" server (a local or self-installed MCP server) is matched on its server
    name only. Its tool names are free text, so
    mcp__search__google_search is a search tool, not a Google login. A connector named
    as a UUID has no readable server name, so its tool names are matched instead.
    """
    server, tool = mcp_parts(name)
    segments = (server,) if mcp_class(name)[0] == "named" else (server, tool)
    for segment in segments:
        tokens = re.split(r"[^a-z0-9]+", segment)
        for token in tokens:
            if token in SYSTEM_KEYS:
                label = SYSTEM_KEYS[token]
                if label == "Google Workspace" and segment == server:
                    products = {GOOGLE_PRODUCT_WORDS[t] for t in tokens if t in GOOGLE_PRODUCT_WORDS}
                    if len(products) == 1:
                        return products.pop()
                return label
    return None


def mcp_system(name):
    """Access label of an MCP tool, or None when it is built into the coding app.

    A named system when the tool names point at one. Otherwise "Browser control"
    for browser servers, "Other connectors" for a UUID connector Rewind cannot name,
    and "Other tools" for any other named server (a local tool).
    """
    kind, _ = mcp_class(name)
    if kind == "app":
        return None
    if kind == "browser":
        return "Browser control"
    return mcp_named_system(name) or ("Other connectors" if kind == "connector" else "Other tools")


# Tool-name signatures for connectors named as a UUID. claude.ai connectors sync into
# coding apps under a UUID server name, so the product cannot be read from the server.
# Its tool names are the product's own schema (never anything the person wrote), so a
# fixed table of distinctive tool names can name it. Rules, all of them conservative:
#   strong    one such tool name is enough
#   moderate  two different tool names of the same product are needed, or more where
#             the product's moderate names are shared by other products (see "need")
#   prefix    a strong tool-name prefix (HiBob groups its tools by module)
# A connector is named only when exactly one product is pointed at. A hit for any
# other product, even a single moderate one, or a token that names another system,
# leaves it unnamed. Gmail and Google Drive are different logins, so a server that
# shows both stays unnamed. Names are lower case with "-" read as "_".
SIGNATURES = {
    "Gmail": {
        "strong": ("search_threads", "label_thread", "unlabel_thread", "trash_thread",
                   "untrash_thread", "mark_thread_spam", "unmark_thread_spam",
                   "apply_sensitive_thread_label", "apply_sensitive_message_label"),
        "moderate": ("get_thread", "create_draft", "list_drafts", "get_draft", "update_draft", "delete_draft",
                     "label_message", "unlabel_message", "create_label", "list_labels",
                     "update_label", "delete_label", "mark_message_spam")},
    "Google Calendar": {
        "strong": ("suggest_time",),
        "moderate": ("list_calendars", "respond_to_event", "list_events", "create_event",
                     "get_event", "update_event", "delete_event", "search_events")},
    "Google Drive": {
        "moderate": ("list_recent_files", "read_file_content", "download_file_content",
                     "get_file_permissions", "get_file_metadata", "search_files", "create_file",
                     "copy_file", "update_file", "share_file", "trash_file")},
    "Google Sheets": {
        "strong": ("get_spreadsheet", "update_spreadsheet", "batch_clear_values",
                   "copy_sheet_to_another_spreadsheet", "update_formulas"),
        "moderate": ("get_values", "append_values", "update_values", "insert_dimension")},
    "Google Docs": {"moderate": ("read_doc", "update_doc")},
    "Google Slides": {
        "strong": ("read_slide_page", "read_slide_page_thumbnail"),
        "moderate": ("read_presentation", "update_presentation")},
    "Zoom": {
        "strong": ("recordings_list", "get_meeting_assets", "get_recording_resource",
                   "in_meeting_control", "my_notes_get_note_content",
                   "hub_get_file_content", "hub_create_file_from_content",
                   "canvas_add_file_collaborators", "canvas_list_file_collaborators"),
        "moderate": ("search_meetings", "meeting_create", "meeting_update", "meeting_delete",
                     "create_new_file_with_markdown")},
    "Asana": {
        "strong": ("get_my_tasks", "get_portfolio", "get_portfolios", "get_items_for_portfolio",
                   "create_project_status_update", "get_status_overview", "get_task_stories",
                   "get_workspace_agents", "create_project_from_template",
                   "create_task_from_template"),
        "moderate": ("create_tasks", "update_tasks", "search_tasks", "delete_task",
                     "search_objects", "get_attachments")},
    "Figma": {
        "strong": ("use_figma", "get_design_context", "get_figjam", "get_variable_defs",
                   "get_code_connect_map", "add_code_connect_map", "send_code_connect_mappings",
                   "get_code_connect_suggestions", "get_context_for_code_connect",
                   "search_design_system", "get_figma_skill"),
        "moderate": ("get_metadata", "get_screenshot", "generate_diagram", "get_libraries")},
    "HiBob": {
        "prefix": ("commons_", "time_off_", "performancereviews_", "compensation_",
                   "compensationcoplanner_", "continuousfeedback_", "cycleadmin_",
                   "developmentplans_", "employeeprofile_", "growthmetrics_", "job_assignments_",
                   "job_catalog_", "managercoaching_", "peopleapprovals_", "time_attendance_",
                   "docstoolkit_", "reports_management_", "reports_core_",
                   "dashboardnavigation_")},
    "Jira": {
        "strong": ("searchjiraissuesusingjql", "getjiraissue", "createjiraissue", "editjiraissue",
                   "transitionjiraissue", "getvisiblejiraprojects", "addcommenttojiraissue",
                   "getjiraissuetransitions", "lookupjiraaccountid")},
    "Confluence": {
        "strong": ("getconfluencepage", "searchconfluenceusingcql", "getconfluencespaces",
                   "createconfluencepage", "updateconfluencepage", "getpagesinconfluencespace")},
    "Atlassian": {"strong": ("getaccessibleatlassianresources", "atlassianuserinfo")},
    "Linear": {
        "strong": ("save_issue", "list_issue_statuses", "get_issue_status", "list_issue_labels",
                   "create_issue_label", "save_project", "list_project_labels"),
        "moderate": ("list_cycles", "list_teams")},
    "Salesforce": {
        "strong": ("soql_query", "soqlquery", "run_soql_query", "sosl_search", "describe_sobject",
                   "list_sobjects", "sobject_describe", "sobject_query")},
    "HubSpot": {
        "strong": ("search_crm_objects", "get_crm_objects", "manage_crm_objects",
                   "search_properties", "search_owners"),
        "moderate": ("get_properties", "get_user_details")},
}
# Moderate hits needed to name a product when it has no strong hit. Default 2. These
# products' moderate names are generic file, calendar, task or design verbs that other
# products share (OneDrive, Box, Outlook, Todoist and so on), so they need more. None:
# moderate names alone never name it (any calendar product lists and creates events),
# though they still count as a sign of that product.
NEED = {"Google Drive": 3, "Asana": 3, "Figma": 3, "Google Calendar": None}
# The Jira and Confluence tools come from one Atlassian login, so a server that shows
# only these is one connector: "Jira", "Confluence" or, with both, "Atlassian".
ATLASSIAN = {"Jira", "Confluence", "Atlassian"}
GOOGLE_PRODUCTS = set(GOOGLE_PRODUCT_WORDS.values())
# Every table entry has a fixed position. A call's identity key carries only that
# position, never the tool name (see signature_key).
SIGNATURE_ENTRIES = [(product, tier, text)
                     for product, tiers in SIGNATURES.items()
                     for tier in ("strong", "moderate", "prefix")
                     for text in tiers.get(tier, ())]
SIGNATURE_TOOLS = {text: i for i, (_, tier, text) in enumerate(SIGNATURE_ENTRIES) if tier != "prefix"}
SIGNATURE_PREFIXES = [(text, i) for i, (_, tier, text) in enumerate(SIGNATURE_ENTRIES) if tier == "prefix"]
SIGNATURE_PRODUCTS = frozenset(product for product, _, _ in SIGNATURE_ENTRIES)
SIGNATURE_STRONG = frozenset(i for i, (_, tier, _) in enumerate(SIGNATURE_ENTRIES) if tier != "moderate")
UNNAMED_CONNECTOR = "Other Claude connector"


def signature_index(tool):
    """Position in SIGNATURE_ENTRIES of a tool name, or None. Names only."""
    tool = tool.lower().replace("-", "_")
    if tool in SIGNATURE_TOOLS:
        return SIGNATURE_TOOLS[tool]
    for prefix, index in SIGNATURE_PREFIXES:
        if tool.startswith(prefix):
            return index
    return None


def connector_product(systems, signatures):
    """The one product a connector's tool names point at, or None.

    systems holds the systems named by whole tokens of its tool names, signatures the
    SIGNATURE_ENTRIES positions of the distinctive tools it was used with. At least
    one strong entry, or enough different moderate entries of one product (two, or
    NEED), and no sign of any other product, names it. Anything else leaves it unnamed.
    """
    qualified, touched, moderate = set(systems), set(systems), {}
    for index in signatures:
        product, tier, _ = SIGNATURE_ENTRIES[index]
        touched.add(product)
        if index in SIGNATURE_STRONG:
            qualified.add(product)
        else:
            moderate.setdefault(product, set()).add(index)
    qualified |= {product for product, tools in moderate.items()
                  if NEED.get(product, 2) is not None and len(tools) >= NEED.get(product, 2)}
    if touched & GOOGLE_PRODUCTS:
        # "Google Workspace" only means a Google server in general, so a specific product wins.
        touched.discard("Google Workspace")
        qualified.discard("Google Workspace")
    if not qualified:
        return None
    if touched <= ATLASSIAN:
        return next(iter(touched)) if len(touched) == 1 else "Atlassian"
    return next(iter(touched)) if len(touched) == 1 else None


# How an access label was reached. Most specific first: when one event reaches a
# label through several channels, the earliest in this tuple is kept.
#   connector  an MCP tool call to a connector or named server
#   cli        a command-line tool run from a shell, using credentials on this machine
#   web        a web fetch or web search tool
#   local      the local shell, files, local MCP tools or delegation, under your own user account
CHANNELS = ("connector", "cli", "web", "local")

# An IDENTITY is a credential an agent authenticates with: your user account, a
# command-line login or a connector you signed in to. Agents and
# sub-agents are the actors; identities are what they use. Sub-agents act through the
# same identities as their parent. Identities are inferred from tool names only;
# the credentials themselves are never seen. Rules, per tool call, in this order:
#   1  an MCP server named as a UUID is one connector login, named after its system
#      when its tool names point at exactly one (else it stays unnamed, "Other Claude connector")
#   2  app-internal servers (APP_INTERNAL, ccd_*) are no identity and have no access label
#   3  browser-control servers (BROWSER_CONTROL) are no identity, only the system "Browser control"
#   4  any other named server is a local tool, no identity, unless its tool names
#      point at a system in SYSTEMS by whole token
#   5  command-line programs: see cli_access (git, terraform, helm and rsync only
#      when they reach out; ssh, scp, gh and the cloud tools always)
#   6  shell, file, Docker and agent tools use "Your user account"
# Public web access (curl, wget, WebFetch, WebSearch) and psql or mysql are not
# identities. Internal identity keys, kept on events as "idn" while scanning:
#   account                 shell, files, agents and Docker: your user account
#   cli:<tool>              a credential used by a command-line tool (see CLI_NAMES)
#   mcp:<hash>:<System>     one connector or named server; <hash> is a local hash of
#                           the server name and <System> is "" when unnamed
# On export the keys become integers: each event's "idn" lists positions in
# data.identities.list, and the keys themselves are dropped.
ACCOUNT_NAME = "Your user account"
CLI_NAMES = {"git": "Git credentials", "gh": "GitHub CLI token", "ssh": "SSH keys",
             "aws": "AWS credentials", "gcloud": "Google Cloud credentials",
             "az": "Azure credentials", "kubectl": "Kubernetes credentials",
             "terraform": "Terraform credentials", "snowsql": "Snowflake credentials"}
# Command-line access labels mapped to a credential. Also used for exports without "idn".
LABEL_CLI_KEYS = {"Git remotes": "git", "GitHub": "gh", "Remote hosts": "ssh", "AWS": "aws",
                  "Google Cloud": "gcloud", "Azure": "az", "Kubernetes": "kubectl",
                  "Terraform": "terraform", "Snowflake": "snowsql"}
# Labels that mean the agent acted as you, on this computer.
ACCOUNT_LABELS = {"Shell", "Files", "Agents", "Docker", "Local Git", "Databases"}
IDENTITY_KINDS = ("account", "cli", "connector")
CONNECTOR_SYSTEMS = {label for _, label in SYSTEMS} | set(GOOGLE_PRODUCT_WORDS.values()) | SIGNATURE_PRODUCTS
# "sig:<hash>:<n>" is not an identity. It records that a connector was used with the
# distinctive tool at position n of SIGNATURE_ENTRIES (a number, never the tool name),
# so the connector can be named once all its tools are known. It is dropped on export.
IDENTITY_KEY = re.compile(r"^(?:account|cli:(?:%s)|mcp:[0-9a-f]{12}:(?:%s)?|sig:[0-9a-f]{12}:[0-9]{1,3})$" % (
    "|".join(sorted(CLI_NAMES)), "|".join(re.escape(x) for x in sorted(CONNECTOR_SYSTEMS))))


def server_digest(server):
    return hashlib.sha256(("mcp-server:" + server).encode()).hexdigest()[:12]


def connector_key(server, system):
    """Identity key for one MCP server. The raw server name is hashed and never kept."""
    return f"mcp:{server_digest(server)}:{system if system in CONNECTOR_SYSTEMS else ''}"


def signature_key(server, index):
    """Key that notes a connector was used with one distinctive tool (by table position)."""
    return f"sig:{server_digest(server)}:{index}"


def shell_calls(args):
    """(program, following words) of a shell tool call's command. Never stored."""
    args = obj(args)
    return program_calls(args.get("command") or args.get("cmd") or obj(args.get("action")).get("command"))


def identity_keys(name, args):
    """Identity keys one tool call authenticates with, from names only."""
    if not isinstance(name, str):
        return set()
    if name.startswith("mcp__") or name.startswith("mcp_"):
        kind, server = mcp_class(name)
        if kind == "browser":
            return set()
        system = mcp_named_system(name)
        if kind == "connector" or (kind == "named" and system):
            keys = {connector_key(server, system)}
            index = signature_index(mcp_parts(name)[1]) if kind == "connector" else None
            if index is not None:
                keys.add(signature_key(server, index))
            return keys
        return set()
    if name in SHELL_TOOLS:
        calls = shell_calls(args)
        labels = cli_access(calls)
        # Git remotes is only ever git push, the one git command that
        # always needs a login, so it always means Git credentials.
        return {"account"} | {"cli:" + LABEL_CLI_KEYS[label] for label in labels if label in LABEL_CLI_KEYS}
    if name in FILE_TOOLS or name in AGENT_TOOLS:
        return {"account"}
    return set()


def valid_identity_key(key):
    if not isinstance(key, str) or IDENTITY_KEY.match(key) is None:
        return False
    return not key.startswith("sig:") or int(key.rsplit(":", 1)[1]) < len(SIGNATURE_ENTRIES)


def derive_identity_keys(event):
    """Identity keys from access labels and channels, for events recorded without "idn".

    A connector is named by its system and cannot be told apart from another one
    with the same name, so each system counts as one connector here.
    """
    keys = set()
    via = event.get("via") if isinstance(event.get("via"), dict) else {}
    for label in event.get("access", []) if isinstance(event.get("access"), list) else []:
        channel = via.get(label)
        if label in ACCOUNT_LABELS:
            keys.add("account")
        elif channel == "cli" and label in LABEL_CLI_KEYS:
            keys.add("cli:" + LABEL_CLI_KEYS[label])
        elif channel == "connector" and (label in CONNECTOR_SYSTEMS or label == "Other connectors"):
            keys.add(connector_key("name:" + label, label))
    return {key for key in keys if valid_identity_key(key)}


def event_identity_keys(event):
    raw = event.get("idn")
    if isinstance(raw, list):
        return {key for key in raw if valid_identity_key(key)}
    return derive_identity_keys(event)


def add_identities(event, keys):
    """Add identity keys to an event's internal "idn" list."""
    event["idn"] = sorted(set(event.get("idn", [])) | set(keys))


def merge_via(into, extra):
    """Merge {label: channel} into another, keeping the most specific channel."""
    for label, channel in extra.items():
        old = into.get(label)
        if old is None or CHANNELS.index(channel) < CHANNELS.index(old):
            into[label] = channel
    return into


def add_access(event, via):
    """Add {label: channel} to an event's access, via and sorted label list."""
    merged = merge_via(dict(event.get("via", {})), via)
    event["access"] = sorted(set(event.get("access", [])) | set(via))
    event["via"] = dict(sorted(merged.items()))


def access_channels(name, args):
    """Access for one tool call as {label: channel}. Names only, never arguments."""
    if not isinstance(name, str):
        return {}
    if name.startswith("mcp__") or name.startswith("mcp_"):
        label = mcp_system(name)
        if label is None:
            return {}
        return {label: "local" if label == "Other tools" else "connector"}
    if name in SHELL_TOOLS:
        found = {"Shell": "local"}
        for label in cli_access(shell_calls(args)):
            found[label] = "cli"
        return found
    if name in FILE_TOOLS:
        return {"Files": "local"}
    if name in WEB_TOOLS:
        return {"Web": "web"}
    if name in AGENT_TOOLS:
        return {"Agents": "local"}
    return {}


def access(name, args):
    """Access categories for one tool call."""
    return set(access_channels(name, args))


def records(path, issues):
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    value = json.loads(line)
                except ValueError:
                    issues["Malformed records skipped"] += 1
                    continue
                if isinstance(value, dict):
                    yield value
    except OSError:
        issues["Unreadable files skipped"] += 1


def defaults():
    home = Path.home()
    roots = [
        ("claude", Path(os.environ.get("CLAUDE_CONFIG_DIR", home / ".claude"))),
        ("codex", Path(os.environ.get("CODEX_HOME", home / ".codex"))),
        ("pi", Path(os.environ.get("PI_CODING_AGENT_DIR", home / ".pi/agent"))),
        ("opencode", Path(os.environ.get("OPENCODE_DB",
                         str(Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / "opencode")))),
        ("gemini", home / ".gemini"),
        ("copilot", home / ".copilot"),
        ("cursor", home / ".cursor"),
        ("cursor", home / "Library/Application Support/Cursor/User"),
        ("cursor", home / ".config/Cursor/User"),
    ]
    # Windows keeps Cursor's editor database under %APPDATA%. OpenCode is read from
    # ~/.local/share/opencode on every system; a copy kept elsewhere needs --root.
    if os.environ.get("APPDATA"):
        roots.append(("cursor", Path(os.environ["APPDATA"]) / "Cursor/User"))
    for kind, prefix, marker in [("claude", ".claude-", "projects"),
                                ("codex", ".codex-", "config.toml")]:
        for path in sorted(home.glob(prefix + "*")):
            if (path / marker).exists():
                roots.append((kind, path))
    return roots


# Windows time-zone names to IANA names, for the common zones. Python on Windows
# has no way to ask for the IANA name, so a zone missing here is left unset.
WINDOWS_ZONES = {
    "UTC": "UTC", "GMT Standard Time": "Europe/London", "Greenwich Standard Time": "Atlantic/Reykjavik",
    "W. Europe Standard Time": "Europe/Berlin", "Central Europe Standard Time": "Europe/Budapest",
    "Romance Standard Time": "Europe/Paris", "Central European Standard Time": "Europe/Warsaw",
    "E. Europe Standard Time": "Europe/Chisinau", "FLE Standard Time": "Europe/Kiev",
    "GTB Standard Time": "Europe/Bucharest", "Israel Standard Time": "Asia/Jerusalem",
    "Jerusalem Standard Time": "Asia/Jerusalem", "Russian Standard Time": "Europe/Moscow",
    "Turkey Standard Time": "Europe/Istanbul", "Arab Standard Time": "Asia/Riyadh",
    "Arabian Standard Time": "Asia/Dubai", "India Standard Time": "Asia/Kolkata",
    "Pakistan Standard Time": "Asia/Karachi", "Bangladesh Standard Time": "Asia/Dhaka",
    "Iran Standard Time": "Asia/Tehran", "China Standard Time": "Asia/Shanghai",
    "Tokyo Standard Time": "Asia/Tokyo", "Korea Standard Time": "Asia/Seoul",
    "Singapore Standard Time": "Asia/Singapore", "Taipei Standard Time": "Asia/Taipei",
    "SE Asia Standard Time": "Asia/Bangkok", "AUS Eastern Standard Time": "Australia/Sydney",
    "E. Australia Standard Time": "Australia/Brisbane", "Cen. Australia Standard Time": "Australia/Adelaide",
    "W. Australia Standard Time": "Australia/Perth", "Tasmania Standard Time": "Australia/Hobart",
    "New Zealand Standard Time": "Pacific/Auckland", "Pacific Standard Time": "America/Los_Angeles",
    "Mountain Standard Time": "America/Denver", "US Mountain Standard Time": "America/Phoenix",
    "Central Standard Time": "America/Chicago", "Eastern Standard Time": "America/New_York",
    "Atlantic Standard Time": "America/Halifax", "Newfoundland Standard Time": "America/St_Johns",
    "Canada Central Standard Time": "America/Regina", "Alaskan Standard Time": "America/Anchorage",
    "Hawaiian Standard Time": "Pacific/Honolulu", "Central Standard Time (Mexico)": "America/Mexico_City",
    "SA Pacific Standard Time": "America/Bogota", "E. South America Standard Time": "America/Sao_Paulo",
    "Argentina Standard Time": "America/Argentina/Buenos_Aires", "South Africa Standard Time": "Africa/Johannesburg",
    "Egypt Standard Time": "Africa/Cairo", "W. Central Africa Standard Time": "Africa/Lagos",
    "E. Africa Standard Time": "Africa/Nairobi",
}


def valid_zone(name):
    """The IANA name when this computer's time-zone database knows it, else None."""
    if not isinstance(name, str) or not name or name.startswith("/") or ".." in name:
        return None
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError, OSError):
        return None
    return name


def detect_time_zone():
    """This computer's IANA time zone, or None. Reads the system setting only.

    Looks at TZ, then the /etc/localtime link (macOS and Linux), /etc/timezone,
    and on Windows the zone name from tzutil mapped through WINDOWS_ZONES.
    """
    candidates = [(os.environ.get("TZ") or "").lstrip(":")]
    try:
        link = os.readlink("/etc/localtime")
        if "zoneinfo/" in link:
            candidates.append(link.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    try:
        candidates.append(Path("/etc/timezone").read_text(encoding="utf-8").strip())
    except OSError:
        pass
    if os.name == "nt":
        try:
            name = subprocess.run(["tzutil", "/g"], capture_output=True, text=True, timeout=10).stdout.strip()
            candidates.append(WINDOWS_ZONES.get(name, ""))
        except (OSError, subprocess.SubprocessError):
            pass
    for candidate in candidates:
        found = valid_zone(candidate)
        if found:
            return found
    return None


def files_for(kind, root):
    if root.is_file():
        return [root]
    subdirs = {"claude": ["projects"], "codex": ["sessions", "archived_sessions"],
               "pi": ["sessions"]}[kind]
    directories = [root / name for name in subdirs]
    if kind == "pi" and os.environ.get("PI_CODING_AGENT_SESSION_DIR"):
        directories.append(Path(os.environ["PI_CODING_AGENT_SESSION_DIR"]))
    return sorted({p for d in directories if d.exists() for p in d.rglob("*.jsonl")})


def parse_file(kind, root, path, issues):
    """Produce events with native identities; do not guess historical live states."""
    native = path.stem.removeprefix("agent-")
    session = {"native": native, "harness": kind, "home": str(root.resolve()),
               "aliases": set(), "events": [], "pending": []}
    seen = set()
    cumulative = {}
    model = "Unknown model"
    usage_slots = {}
    # Look only below the scanned root, so a root whose own path contains a
    # folder called "subagents" cannot turn every session into a subagent.
    try:
        parts = path.relative_to(root).parts if root.is_dir() else path.parts
    except ValueError:
        parts = path.parts
    is_subagent = "subagents" in parts[:-1]
    if is_subagent:
        # Claude stores subagents under <parent session>/subagents/, possibly in
        # deeper folders. The parent is the folder just above "subagents".
        marker = len(parts) - 2 - parts[-2::-1].index("subagents")
        session.update(role="subagent")
        if marker > 0:
            session["parentNative"] = parts[marker - 1]
    for row in records(path, issues):
        t = timestamp(row.get("timestamp"))
        if kind == "codex" and row.get("type") == "session_meta":
            native = str(obj(row.get("payload")).get("id") or native)
        elif kind == "pi" and row.get("type") == "session":
            native = str(row.get("id") or native)
        elif kind == "claude":
            if is_subagent:
                native = str(row.get("agentId") or native)
                if isinstance(row.get("sessionId"), str) and row["sessionId"]:
                    session["parentNative"] = row["sessionId"]
            else:
                # Copied parent records in a fork retain the parent's sessionId.
                row_session = row.get("sessionId")
                if row_session and row_session != native:
                    continue
            for field in ("agentName", "agentId"):
                if isinstance(row.get(field), str):
                    session["aliases"].add(row[field])
        if t is None:
            continue
        event = {"at": t, "kind": "activity", "model": model}
        usage = None
        dedup = None
        used = {}
        identities = set()
        msg = obj(row.get("message"))
        if kind == "claude":
            if row.get("type") not in ("assistant", "user", "system"):
                continue
            if row.get("isMeta") or msg.get("model") == "<synthetic>":
                continue
            model = msg.get("model") or row.get("model") or model
            if row.get("type") == "assistant":
                blocks = msg.get("content", [])
                if isinstance(blocks, list):
                    for block in blocks:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            merge_via(used, access_channels(block.get("name"), block.get("input")))
                            identities |= identity_keys(block.get("name"), block.get("input"))
                        if not isinstance(block, dict) or block.get("name") != "SendMessage":
                            continue
                        args = obj(block.get("input"))
                        recipient = args.get("to") or args.get("recipient")
                        if isinstance(recipient, str) and recipient:
                            session["pending"].append({
                                "at": t, "recipient": recipient,
                                "call": block.get("id") or short_id(json.dumps(block, sort_keys=True)),
                            })
                if isinstance(msg.get("usage"), dict):
                    u = msg["usage"]
                    usage = [number(u.get(k)) for k in
                             ("input_tokens", "output_tokens", "cache_read_input_tokens",
                              "cache_creation_input_tokens")]
                    dedup = msg.get("id") or row.get("uuid")
                else:
                    issues["Assistant records without usage"] += 1
                    session["_usageIncomplete"] = True
            record_id = row.get("uuid")
        elif kind == "codex":
            payload = obj(row.get("payload"))
            if row.get("type") == "turn_context":
                model = payload.get("model") or model
                continue
            if payload.get("type") == "model_rerouted":
                model = payload.get("to_model") or model
                continue
            if row.get("type") not in ("event_msg", "response_item"):
                continue
            if payload.get("type") in ("function_call", "custom_tool_call", "local_shell_call"):
                args = payload.get("arguments")
                try:
                    args = json.loads(args) if isinstance(args, str) else args
                except ValueError:
                    args = None
                name = "local_shell" if payload.get("type") == "local_shell_call" else payload.get("name")
                merge_via(used, access_channels(name, args if args is not None else payload))
                identities |= identity_keys(name, args if args is not None else payload)
            if payload.get("type") == "token_count":
                info = obj(payload.get("info"))
                total = obj(info.get("total_token_usage"))
                if not total:
                    continue
                keys = ("input_tokens", "output_tokens", "cached_input_tokens",
                        "cache_write_input_tokens")
                now = {k: number(total.get(k)) for k in keys}
                if cumulative and any(now[k] < cumulative.get(k, 0) for k in keys):
                    issues["Counter resets: baseline restarted"] += 1
                    cumulative = now
                    continue
                delta = {k: now[k] - cumulative.get(k, 0) for k in keys}
                cumulative = now
                if not any(delta.values()):
                    continue
                last = obj(info.get("last_token_usage"))
                event["model"] = model if last and all(
                    delta[k] == number(last.get(k)) for k in keys
                ) else "Unknown model"
                cache = delta["cached_input_tokens"]
                write = delta["cache_write_input_tokens"]
                usage = [max(0, delta["input_tokens"] - cache - write),
                         delta["output_tokens"], cache, write]
                dedup = "counter:" + json.dumps(now, sort_keys=True)
            record_id = payload.get("id")
        else:
            if row.get("type") == "model_change":
                model = row.get("modelId") or model
                continue
            if row.get("type") != "message":
                continue
            model = msg.get("model") or model
            if msg.get("role") == "assistant":
                for block in msg.get("content") if isinstance(msg.get("content"), list) else []:
                    if isinstance(block, dict) and block.get("type") == "toolCall":
                        merge_via(used, access_channels(block.get("name"), block.get("arguments")))
                        identities |= identity_keys(block.get("name"), block.get("arguments"))
                if isinstance(msg.get("usage"), dict):
                    u = msg["usage"]
                    usage = [number(u.get(k)) for k in ("input", "output", "cacheRead", "cacheWrite")]
                    dedup = row.get("id")
                else:
                    issues["Assistant records without usage"] += 1
                    session["_usageIncomplete"] = True
            record_id = row.get("id")
        if kind != "codex" or usage is None:
            event["model"] = model
        if used:
            add_access(event, used)
        if identities:
            add_identities(event, identities)
        if usage is not None:
            event.update(zip(("input", "output", "cacheRead", "cacheWrite"), usage))
            event["kind"] = "usage"
            # Streaming records may repeat or finish a message's usage. Keep its
            # largest counters once, at the original event position.
            usage_key = str(dedup) if dedup else None
            if usage_key and usage_key in usage_slots:
                previous = usage_slots[usage_key]
                for key in ("input", "output", "cacheRead", "cacheWrite"):
                    previous[key] = max(previous[key], event[key])
                # Each streamed record can carry a different tool call.
                if used:
                    add_access(previous, used)
                if identities:
                    add_identities(previous, identities)
                continue
            if usage_key:
                event["_usageKey"] = usage_key
                usage_slots[usage_key] = event
        if record_id:
            if record_id in seen:
                continue
            seen.add(record_id)
        session["events"].append(event)
    session["native"] = native
    session["aliases"].add(native)
    session["id"] = short_id(f"{kind}:{session['home']}:{native}")
    return session


# The storage view names a fixed, generic home-relative place for each tool.
# The real folder (which can hold the user name) is never exported.
STORAGE_LOCATIONS = {"claude": "~/.claude", "codex": "~/.codex", "pi": "~/.pi/agent",
                     "opencode": "~/.local/share/opencode", "gemini": "~/.gemini",
                     "copilot": "~/.copilot",
                     "cursor": "~/.cursor and the Cursor app's globalStorage/state.vscdb"}


# What each storage row counts, in plain words. Never a folder path on its own.
STORAGE_LABELS = {"claude": "Claude Code history", "codex": "Codex sessions", "pi": "Pi sessions",
                  "opencode": "OpenCode app database", "gemini": "Gemini chats",
                  "copilot": "Copilot sessions",
                  "cursor": "Cursor app database, includes non-agent data"}


def storage_summary(sizes, oldest):
    """Per tool: bytes of history read, its fixed location label and oldest record time.

    sizes maps harness -> bytes; oldest maps harness -> earliest event time. Only
    known harnesses with a positive size and a whole number of bytes are kept.
    """
    rows = []
    for harness in HARNESSES:
        size = sizes.get(harness)
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            continue
        first = oldest.get(harness)
        first = float(first) if isinstance(first, (int, float)) and not isinstance(
            first, bool) and math.isfinite(first) and first > 0 else None
        rows.append({"harness": harness, "bytes": size, "label": STORAGE_LABELS[harness],
                     "location": STORAGE_LOCATIONS[harness], "oldest": first})
    rows.sort(key=lambda row: (-row["bytes"], row["harness"]))
    return rows


def clean_storage(value):
    """Rebuild the storage list from its numbers only; labels come from the fixed map."""
    if not isinstance(value, list):
        return []
    sizes, oldest = Counter(), {}
    for row in value:
        if not isinstance(row, dict) or row.get("harness") not in HARNESSES:
            continue
        size = row.get("bytes")
        if isinstance(size, int) and not isinstance(size, bool) and size > 0:
            sizes[row["harness"]] += size
        first = row.get("oldest")
        if isinstance(first, (int, float)) and not isinstance(first, bool) and math.isfinite(first):
            oldest[row["harness"]] = min(first, oldest.get(row["harness"], first))
    return storage_summary(dict(sizes), oldest)


HARNESS_NAMES = {"claude": "Claude Code", "codex": "Codex", "pi": "Pi", "opencode": "OpenCode",
                 "gemini": "Gemini", "copilot": "Copilot", "cursor": "Cursor"}


class Spinner:
    """Terminal progress line, so a long scan never looks frozen. Silent when not a TTY."""
    FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self, stream=sys.stderr):
        self.stream, self.text, self.started = stream, "", None
        self.active = hasattr(stream, "isatty") and stream.isatty()
        self._stop, self._thread = None, None

    def start(self, text):
        import threading
        import time
        self.text, self.started = text, time.monotonic()
        if not self.active:
            return self
        self._stop = threading.Event()

        def spin():
            frame = 0
            while not self._stop.wait(0.1):
                elapsed = int(time.monotonic() - self.started)
                line = f"\r{self.FRAMES[frame % len(self.FRAMES)]} {self.text}  {elapsed // 60}:{elapsed % 60:02d}"
                self.stream.write(line + "\033[K")
                self.stream.flush()
                frame += 1
        self._thread = threading.Thread(target=spin, daemon=True)
        self._thread.start()
        return self

    def update(self, text):
        self.text = text

    def stop(self):
        if self._thread:
            self._stop.set()
            self._thread.join()
            self.stream.write("\r\033[K")
            self.stream.flush()
            self._thread = None


def scan(roots, since=None, until=None, first_message=False, progress=None):
    issues = Counter()
    sessions = {}
    seen_files = set()
    index_roots = []
    seen_roots = set()
    # Storage view: sizes from stat only, each file counted once even if two
    # roots or a hard link reach it. Nothing here opens a file.
    sizes = Counter()
    sized = set()

    def add_size(kind, stat):
        identity = (stat.st_dev, stat.st_ino)
        if identity not in sized:
            sized.add(identity)
            sizes[kind] += stat.st_size

    for kind, root in roots:
        root = root.expanduser().resolve()
        if (kind, root) in seen_roots:
            continue
        seen_roots.add((kind, root))
        if progress and root.exists():
            progress(f"Reading {HARNESS_NAMES.get(kind, kind)} history"
                     + (". Big histories can take a few minutes" if kind == "cursor" else ""))
        if kind in ("opencode", "gemini", "copilot", "cursor"):
            for path in sources.history_files(kind, root):
                try:
                    add_size(kind, path.stat())
                except OSError:
                    pass
            for parsed in sources.read(kind, root, issues, timestamp):
                if parsed["events"]:
                    sessions[parsed["id"]] = parsed
            continue
        if kind == "claude" and root.is_dir():
            index_roots.append(root)
        for path in files_for(kind, root):
            try:
                stat = path.stat()
                identity = (stat.st_dev, stat.st_ino)
            except OSError:
                issues["Unreadable files skipped"] += 1
                continue
            if identity in seen_files:
                continue
            seen_files.add(identity)
            add_size(kind, stat)
            parsed = parse_file(kind, root, path, issues)
            if not parsed["events"]:
                continue
            if parsed["id"] in sessions:
                previous = sessions[parsed["id"]]
                previous["events"].extend(parsed["events"])
                previous["pending"].extend(parsed["pending"])
                previous["aliases"].update(parsed["aliases"])
                previous["_usageIncomplete"] = previous.get("_usageIncomplete") or parsed.get("_usageIncomplete")
            else:
                sessions[parsed["id"]] = parsed

    # The prompt index can outlive full transcripts. Read only identity and time;
    # it has no reliable model, token, tool or completion information.
    seen_indexes = set()
    for root in index_roots:
        index = root / "history.jsonl"
        if not index.exists():
            continue
        try:
            stat = index.stat()
        except OSError:
            issues["Unreadable history indexes"] += 1
            continue
        inode = (stat.st_dev, stat.st_ino)
        if inode in seen_indexes:
            continue
        seen_indexes.add(inode)
        add_size("claude", stat)
        bounds = {sid: (min(e["at"] for e in s["events"]), max(e["at"] for e in s["events"]))
                  for sid, s in sessions.items() if s["events"]}
        for row in records(index, issues):
            native = row.get("sessionId")
            at = timestamp(row.get("timestamp"))
            if not isinstance(native, str) or not native or at is None:
                continue
            if (since is not None and at < since) or (until is not None and at >= until):
                continue
            sid = short_id(f"claude:{root}:{native}")
            if sid in bounds and bounds[sid][0] - 1 <= at <= bounds[sid][1] + 1:
                continue
            if sid not in sessions:
                sessions[sid] = {"id": sid, "native": native, "harness": "claude",
                                 "home": str(root), "aliases": {native}, "events": [],
                                 "pending": []}
            sessions[sid]["events"].append({"at": at, "kind": "activity",
                                            "model": "Unknown model", "source": "history-index"})

    # The oldest record each tool still keeps, before the date window is applied.
    oldest = {}
    for session in sessions.values():
        for event in session["events"]:
            if session["harness"] not in oldest or event["at"] < oldest[session["harness"]]:
                oldest[session["harness"]] = event["at"]

    # Resolve exact identities first, then only unique native prefixes/aliases.
    aliases = defaultdict(set)
    natives = defaultdict(set)
    for sid, session in sessions.items():
        for alias in session["aliases"]:
            aliases[(session["harness"], session["home"], alias)].add(sid)
        natives[(session["harness"], session["home"], session["native"])].add(sid)
    links = []
    first_candidates = []
    seen_calls = set()
    for sid, session in sessions.items():
        for message in session["pending"]:
            if (since is not None and message["at"] < since) or (
                until is not None and message["at"] >= until
            ):
                continue
            key = (session["home"], message["call"])
            if key in seen_calls:
                continue
            seen_calls.add(key)
            recipient = message["recipient"]
            scope = (session["harness"], session["home"])
            candidates = natives.get((*scope, recipient), set())
            if not candidates:
                candidates = aliases.get((*scope, recipient), set())
            if not candidates and len(recipient) >= 8:
                candidates = set().union(*(ids for (h, home, native), ids in natives.items()
                                           if (h, home) == scope and native.startswith(recipient)))
            if len(candidates) != 1 or sid in candidates:
                issues["Messages with unresolved recipients"] += 1
                continue
            link = {"at": message["at"], "from": sid, "to": next(iter(candidates))}
            links.append(link)
            if first_message:
                first_candidates.append(link)

    output = []
    seen_usage = {}
    for sid, session in sorted(sessions.items()):
        events = []
        fingerprints = set()
        for event in sorted(session["events"], key=lambda e: e["at"]):
            usage_key = event.pop("_usageKey", None)
            if usage_key:
                # Native response IDs are shared by copied Claude histories.
                scope = session["home"] if session["harness"] == "claude" else sid
                key = (session["harness"], scope, usage_key)
                if key in seen_usage:
                    # The same response is copied into another session. Keep one
                    # event, but do not lose the tools its other copy called.
                    survivor = seen_usage[key]
                    if event.get("access"):
                        add_access(survivor, event.get("via", {}))
                    continue
                seen_usage[key] = event
            if (since is not None and event["at"] < since) or (
                until is not None and event["at"] >= until
            ):
                continue
            fingerprint = json.dumps(event, sort_keys=True)
            if fingerprint in fingerprints:
                continue
            fingerprints.add(fingerprint)
            events.append(event)
        if events:
            parent = short_id(f"claude:{session['home']}:{session['parentNative']}") if session.get(
                "parentNative") else None
            output.append({"id": sid, "harness": session["harness"], "events": events,
                           "role": session.get("role", "agent"),
                           **({"parent": parent} if parent in sessions else {}),
                           "start": events[0]["at"], "end": events[-1]["at"],
                           "coverage": "timing-only" if all(
                               e.get("source") == "history-index" for e in events) else
                               ("partial" if session.get("_usageIncomplete") else session.get("_coverage")) or ("transcript" if any(
                                   e["kind"] == "usage" for e in events) else "activity-only")})
    timing_only = sum(s["coverage"] == "timing-only" for s in output)
    if timing_only:
        issues["Sessions found only in the history index: timing only"] = timing_only
    ids = {s["id"] for s in output}
    for session in output:
        if session.get("parent") not in ids:
            session.pop("parent", None)
    derive_agent_access(output)
    kept = [link for link in links if link["from"] in ids and link["to"] in ids]
    if len(kept) < len(links):
        issues["Messages outside retained sessions"] += len(links) - len(kept)
    data = finish(output, kept, issues, False)
    data["storage"] = storage_summary(dict(sizes), oldest)
    candidates = [m for m in first_candidates if m["from"] in ids and m["to"] in ids]
    if candidates:
        data["firstMessage"] = min(candidates, key=lambda m: (m["at"], m["from"], m["to"]))
    return data


def derive_agent_access(sessions):
    """Give Agents access to every identity that has subagent children.

    Tool names undercount delegation: orchestration can run through tools that
    are not listed, so a parent's own children are the better evidence. The label
    goes on the parent's latest event at or before its first child appears.
    """
    first_child = {}
    for session in sessions:
        parent = session.get("parent")
        if session.get("role") == "subagent" and parent:
            first_child[parent] = min(first_child.get(parent, session["start"]), session["start"])
    for session in sessions:
        if session["id"] not in first_child or not session["events"]:
            continue
        before = [e for e in session["events"] if e["at"] <= first_child[session["id"]]]
        event = before[-1] if before else session["events"][0]
        add_access(event, {"Agents": "local"})
        add_identities(event, {"account"})


WEEK = 7 * 86400


def has_usage_records(session):
    """Describe retained evidence, without claiming every historical turn survives."""
    usage = [e for e in session.get("events", []) if e["kind"] == "usage"]
    return (session.get("coverage") not in ("timing-only", "activity-only", "partial")
            and bool(usage)
            and all(e.get("model") not in (None, "", "Unknown model") for e in usage))


def full_usage_from(sessions):
    """Start of the latest run of weeks with usage and models in >90% of sessions.

    The legacy function/export name does not imply complete historical records.
    """
    weeks = defaultdict(lambda: [0, 0])
    for session in sessions:
        bucket = weeks[int(session["start"] // WEEK)]
        bucket[0] += 1
        bucket[1] += has_usage_records(session)
    floor = None
    for week in sorted(weeks, reverse=True):
        seen, recorded = weeks[week]
        if recorded * 10 <= seen * 9:
            break
        floor = week * WEEK
    return floor


def usage_coverage(sessions):
    with_usage = sum(any(e["kind"] == "usage" for e in s.get("events", [])) for s in sessions)
    with_records = sum(has_usage_records(s) for s in sessions)
    status = ("empty" if not sessions else "unavailable" if not with_usage else
              "recorded" if with_records == len(sessions) else "partial")
    return {"status": status, "sessionsWithUsage": with_usage,
            "sessionsWithUsageAndModel": with_records, "sessions": len(sessions)}


def natural(name):
    """Sort key that puts "Slack connector 2" before "Slack connector 10"."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def connector_products(sessions):
    """{server hash: product} for each connector whose tool names point at exactly one product.

    Reads the "mcp:" and "sig:" identity keys of every event (see connector_product).
    Nothing but the local hash is used, and the hash never leaves this function's callers.
    """
    seen = {}
    for session in sessions:
        for event in session.get("events", []):
            for key in event_identity_keys(event):
                if key.startswith("mcp:"):
                    _, digest, system = key.split(":", 2)
                    systems = seen.setdefault(digest, (set(), set()))[0]
                    if system:
                        systems.add(system)
                elif key.startswith("sig:"):
                    _, digest, index = key.split(":")
                    seen.setdefault(digest, (set(), set()))[1].add(int(index))
    products = {digest: connector_product(*found) for digest, found in seen.items()}
    return {digest: product for digest, product in products.items() if product}


def apply_connector_names(sessions):
    """Give each UUID connector's own calls the product name it was named with.

    While scanning, a call to a UUID connector whose tool name says nothing on its own
    is recorded as "Other connectors". Once the connector is named from all its tool
    names, those events are relabelled with the product (channel: connector) so the
    list of what agents accessed shows it by name. "Other connectors" stays on an
    event only while one of its connectors is still unnamed. Safe to run twice.
    """
    products = connector_products(sessions)
    if not products:
        return
    for session in sessions:
        for event in session.get("events", []):
            if not isinstance(event.get("idn"), list):
                continue
            named, unnamed = set(), False
            for key in event_identity_keys(event):
                if key.startswith("mcp:") and key.endswith(":"):
                    product = products.get(key.split(":")[1])
                    if product:
                        named.add(product)
                    else:
                        unnamed = True
            if named:
                add_access(event, {product: "connector" for product in named})
            if named and not unnamed and "Other connectors" in event.get("access", []):
                event["access"] = [label for label in event["access"] if label != "Other connectors"]
                event["via"] = {label: channel for label, channel in event.get("via", {}).items()
                                if label != "Other connectors"}


def identity_rows(sessions):
    """The distinct identities agents used, in display order, and each key's position.

    Returns (rows, index). A row is {"name", "kind", "agents"} (connectors also have
    "named"), most used first. index maps every identity key seen to its position in
    rows, so events can be tagged by position and the export never carries a key,
    hash or server name. "agents" counts agents and sub-agents together: any session
    of either role. Sub-agents act through the same identities as the agent that
    started them. A connector is named after its product ("Gmail connector") when its
    tool names point at exactly one (see connector_product). Every other connector is
    still one real login, so it stays a row with "named": False and the shared name
    UNNAMED_CONNECTOR, which the page shows as one group. Nothing from a raw server
    name is kept.
    """
    fixed = Counter()
    connectors = {}
    products = connector_products(sessions)
    for session in sessions:
        keys = set()
        for event in session.get("events", []):
            for key in event_identity_keys(event):
                if key.startswith("sig:"):
                    continue
                keys.add(key)
                if key.startswith("mcp:"):
                    _, digest, _ = key.split(":", 2)
                    seen = connectors.setdefault(digest, {"first": event.get("at", 0), "agents": 0,
                                                         "keys": set()})
                    seen["keys"].add(key)
                    at = event.get("at")
                    if isinstance(at, (int, float)) and not isinstance(at, bool):
                        seen["first"] = min(seen["first"], at)
        for key in keys:
            if key.startswith("mcp:"):
                connectors[key.split(":", 2)[1]]["agents"] += 1
            else:
                fixed[key] += 1
    rows = []
    for key, agents in fixed.items():
        if key == "account":
            rows.append({"name": ACCOUNT_NAME, "kind": "account", "agents": agents, "keys": {key}})
        else:
            rows.append({"name": CLI_NAMES[key.split(":", 1)[1]], "kind": "cli", "agents": agents,
                         "keys": {key}})
    # Named connectors keep their product; two logins of one product are "Slack connector"
    # and "Slack connector 2", in the order shown. The rest share one name.
    used = Counter()
    ordered = sorted(connectors.items(), key=lambda item: (-item[1]["agents"], item[1]["first"], item[0]))
    for digest, seen in ordered:
        product = products.get(digest)
        if product:
            used[product] += 1
            name = f"{product} connector" if used[product] == 1 else f"{product} connector {used[product]}"
        else:
            name = UNNAMED_CONNECTOR
        rows.append({"name": name, "kind": "connector", "named": bool(product),
                     "agents": seen["agents"], "keys": seen["keys"]})
    # Rows that tie keep the order they were made in (connectors: most used first).
    order = {id(row): i for i, row in enumerate(rows)}
    rows.sort(key=lambda row: (-row["agents"], natural(row["name"]), order[id(row)]))
    index = {key: i for i, row in enumerate(rows) for key in row["keys"]}
    return [{k: row[k] for k in ("name", "kind", "named", "agents") if k in row} for row in rows], index


def identity_list(sessions):
    """[{"id", "name", "kind", "agents", "usedBy"}], most used first.

    "agents" is how many agents and sub-agents used the identity; "usedBy" repeats
    it under the name the page should show ("used by 970"). The page may read either.
    """
    rows, _ = identity_rows(sessions)
    return [{"id": i + 1, **row, "usedBy": row["agents"]} for i, row in enumerate(rows)]


def tag_identities(sessions):
    """Replace each event's identity keys with positions in identity_list(sessions).

    The page counts an identity at its first tagged event. Positions are 0-based
    and only name a place in the exported list, never a key, server or ID.
    """
    _, index = identity_rows(sessions)
    for session in sessions:
        for event in session.get("events", []):
            positions = sorted({index[key] for key in event_identity_keys(event) if key in index})
            event.pop("idn", None)
            if positions:
                event["idn"] = positions


def identity_summary(sessions):
    """Agents and sub-agents started, the identities they used, and what they reached.

    agentsStarted / subagentsStarted count every session by role. list holds the
    distinct identities (see identity_list) and count its length. systems maps
    each access label to the number of agents that reached it (agents) and, per
    channel, how many of them used that channel at least once (one agent can use
    several channels, so the channel counts can add up to more than "agents").
    Only named external systems are "systems" (SYSTEM_LABELS): each entry says
    whether it counts, and systemCount is the one systems number every screen
    and the command line print. Shell, files, Docker, local Git, agents, public
    web pages and local tools are places "on this computer" and are never counted.
    The key "identities" inside each system repeats "agents" for the previous
    page script and goes away once the page reads "agents". unnamedConnectors is
    {count, usedBy}: the connector logins Rewind cannot name and the number of
    agents (any role) that used at least one of them.
    """
    roles = Counter(s.get("role", "agent") for s in sessions)
    systems = {}
    for session in sessions:
        reached = {}
        for event in session.get("events", []):
            via = event.get("via") if isinstance(event.get("via"), dict) else {}
            for label in event.get("access", []):
                channels = reached.setdefault(label, set())
                if via.get(label) in CHANNELS:
                    channels.add(via[label])
        for label, channels in reached.items():
            entry = systems.setdefault(label, {"agents": 0, "via": dict.fromkeys(CHANNELS, 0)})
            entry["agents"] += 1
            for channel in channels:
                entry["via"][channel] += 1
    systems = dict(sorted(systems.items(), key=lambda item: (-item[1]["agents"], item[0])))
    listing = identity_list(sessions)
    # The connectors Rewind cannot name are one group for the page: how many logins
    # they are and how many agents used at least one of them (not a sum of rows).
    _, index = identity_rows(sessions)
    other = {i for i, row in enumerate(listing) if row["kind"] == "connector" and not row["named"]}
    other_users = sum(any(index.get(key) in other for event in session.get("events", [])
                          for key in event_identity_keys(event)) for session in sessions) if other else 0
    return {"agentsStarted": roles["agent"], "subagentsStarted": roles["subagent"],
            "count": len(listing), "list": listing,
            "unnamedConnectors": {"count": len(other), "usedBy": other_users},
            "systemCount": sum(label in SYSTEM_LABELS for label in systems),
            "systems": {label: {"agents": entry["agents"], "identities": entry["agents"],
                                "counted": label in SYSTEM_LABELS, "via": entry["via"]}
                        for label, entry in systems.items()}}


def finish(sessions, links, issues, demo):
    apply_connector_names(sessions)
    sessions.sort(key=lambda s: (s["start"], s["id"]))
    links.sort(key=lambda e: (e["at"], e["from"], e["to"]))
    for i, session in enumerate(sessions):
        session["label"] = f'{session["harness"].capitalize()} {i + 1:03}'
    times = [e["at"] for s in sessions for e in s["events"]]
    floor = full_usage_from(sessions)
    return {"version": 1, "demo": demo, "sessions": sessions, "links": links,
            "start": min(times) if times else 0, "end": max(times) if times else 0,
            "fullUsageFrom": floor if times and floor and floor > min(times) else None,
            "usageCoverage": usage_coverage(sessions),
            "identities": identity_summary(sessions),
            "issues": dict(sorted(issues.items())),
            "usageNote": "Recorded input + output, including cache reads and writes. "
                         "Reasoning already included in output. Not a billing estimate."}


def demo_via(labels, rng=None):
    """Realistic invented channels for demo access labels.

    Files, Shell and Agents are local, Web is a web fetch and Git remotes, Local Git and
    Remote hosts are command-line tools. GitHub and Snowflake can come through a connector or a command-line tool
    (the choice needs rng); every other system is a connector.
    """
    via = {}
    for label in labels:
        if label in ("Files", "Shell", "Agents"):
            via[label] = "local"
        elif label == "Web":
            via[label] = "web"
        elif label in ("Git remotes", "Local Git", "Remote hosts"):
            via[label] = "cli"
        elif label in ("GitHub", "Snowflake") and rng is not None:
            via[label] = "connector" if rng.random() < .6 else "cli"
        else:
            via[label] = "connector"
    return via


def dense_demo_sessions(first_start):
    """Synthetic parents with many subagents, shaped like a real delegation-heavy history.

    One Claude parent has about 300 subagents and three more have dozens. Uses
    its own generator so the default demo is unchanged.
    """
    rng = random.Random(99)
    pool = ["Files", "Shell", "Local Git", "Web", "Files", "Shell"]
    sessions = []
    for p, (count, offset, life) in enumerate(((300, 2 * 86400 + 3600, 21600), (48, 3 * 86400, 9000),
                                                (32, 4 * 86400 + 7200, 7200), (24, 5 * 86400, 5400))):
        at = first_start + offset
        model = "claude-opus" if p == 0 else "claude-sonnet"
        parent_id = f"demo-dense-{p}"
        events = [{"at": at, "kind": "activity", "model": model, "access": ["Agents"],
                   "via": {"Agents": "local"}}]
        for j in range(12):
            events.append({"at": at + (j + 1) * life / 12, "kind": "usage", "model": model,
                           "input": rng.randrange(500, 3500), "output": rng.randrange(100, 900),
                           "cacheRead": rng.randrange(5000, 22000), "cacheWrite": rng.randrange(100, 1000)})
        sessions.append({"id": parent_id, "harness": "claude", "start": at,
                         "end": events[-1]["at"], "events": events, "role": "agent"})
        for c in range(count):
            begin = at + rng.uniform(0, life * .9)
            span = rng.uniform(90, 1500)
            events = [{"at": begin, "kind": "activity", "model": model}]
            for j in range(rng.randrange(2, 6)):
                event = {"at": begin + (j + 1) * span / 6, "kind": "usage", "model": model,
                         "input": rng.randrange(200, 2500), "output": rng.randrange(50, 600),
                         "cacheRead": rng.randrange(2000, 15000), "cacheWrite": rng.randrange(50, 600)}
                if rng.random() < .4:
                    event["access"] = [rng.choice(pool)]
                    event["via"] = demo_via(event["access"])
                events.append(event)
            sessions.append({"id": f"{parent_id}-{c:03}", "harness": "claude", "start": begin,
                             "end": events[-1]["at"], "events": events, "role": "subagent",
                             "parent": parent_id})
    return sessions


def demo_data(persona=None, dense=False):
    rng = random.Random(24)
    start = timestamp("2026-09-01T08:00:00Z")
    sessions = []
    models = {"claude": ["claude-sonnet", "claude-opus"],
              "codex": ["gpt-codex"], "pi": ["claude-sonnet", "gpt-codex"]}
    for i in range(38):
        kind = HARNESSES[rng.choices(range(3), [6, 3, 1])[0]]
        day = i // 6
        at = start + day * 86400 + rng.randrange(0, 20000)
        life = rng.randrange(1800, 16000)
        model = models[kind][-1] if day >= 3 else models[kind][0]
        events = [{"at": at, "kind": "activity", "model": model}]
        for j in range(rng.randrange(8, 26)):
            events.append({"at": at + (j + 1) * life / 26, "kind": "usage", "model": model,
                           "input": rng.randrange(500, 3500), "output": rng.randrange(100, 900),
                           "cacheRead": rng.randrange(5000, 22000), "cacheWrite": rng.randrange(100, 1000)})
        sessions.append({"id": f"demo-{i}", "harness": kind, "start": at,
                         "end": events[-1]["at"], "events": events, "role": "agent"})
    # Identity details use their own generator so the original demo stays unchanged.
    identity = random.Random(7)
    pool = ["Files", "Files", "Shell", "Shell", "Git remotes", "GitHub", "Web", "Slack", "Snowflake",
            "Agents"]
    for s in sessions:
        for e in s["events"][1:]:
            if identity.random() < .35:
                e["access"] = sorted(set(identity.sample(pool, identity.randrange(1, 3))))
    for i, s in enumerate(sessions):
        parents = [p for p in sessions[:i] if p["harness"] == "claude" == s["harness"]
                   and p["role"] == "agent" and p["start"] <= s["start"] <= p["end"]]
        if parents and identity.random() < .6:
            s.update(role="subagent", parent=parents[-1]["id"])
    # Channels and no-access sessions use their own generator, so nothing above moves.
    channels = random.Random(11)
    for s in sessions:
        for e in s["events"]:
            if "access" in e:
                e["via"] = demo_via(e["access"], channels)
    # Two unnamed connectors and SSH keys use their own generator, so nothing above moves.
    more = random.Random(17)
    unnamed = [connector_key(f"demo-connector-{n}", "") for n in (1, 2)]
    for s in sessions:
        for e in s["events"][1:]:
            draw = more.random()
            if draw < .10:
                add_access(e, {"Other connectors": "connector"})
                e["_conn"] = unnamed[0 if draw < .06 else 1]
            elif draw < .13:
                add_access(e, {"Remote hosts": "cli"})
    # Three more invented connectors that Rewind can name from their tool names, as it does
    # for a real UUID connector: each call is first recorded as "Other connectors" with a
    # key for one distinctive tool, and finish() then names the connector. Own generator.
    named = random.Random(23)
    # Google Drive needs three moderate tools (NEED), so its events take turns among three.
    signed = (("demo-gmail", ("search_threads",), .05),
              ("demo-drive", ("list_recent_files", "read_file_content", "get_file_metadata"), .085),
              ("demo-zoom", ("get_meeting_assets",), .105))
    turns = {}
    for s in sessions:
        for e in s["events"][1:]:
            draw = named.random()
            if "_conn" in e:
                continue
            for server, tools, limit in signed:
                if draw < limit:
                    tool = tools[turns.get(server, 0) % len(tools)]
                    turns[server] = turns.get(server, 0) + 1
                    add_access(e, {"Other connectors": "connector"})
                    e["_conn"] = (connector_key(server, ""), signature_key(server, SIGNATURE_TOOLS[tool]))
                    break
    # The access map shows when each system was first reached, so the
    # invented week reaches them on different days. Reaches before a system's first day
    # are dropped; no generator above draws anything new, so nothing else moves.
    midnight = start - start % 86400
    first_day = {"Slack": 0, "Git remotes": 0, "Shell": 0, "Files": 0, "GitHub": 1, "Snowflake": 1, "Agents": 1,
                 "Web": 2, "Other connectors": 2, "demo-drive": 2, "Remote hosts": 3, "demo-gmail": 3, "demo-zoom": 5}
    for s in sessions:
        for e in s["events"]:
            if "access" not in e:
                continue
            day = int((e["at"] - midnight) // 86400)
            conn = e.get("_conn")
            server = conn[0] if isinstance(conn, tuple) else None
            gate = {key: first_day.get(key, 0) for key in e["access"]}
            if "Other connectors" in gate and server:
                gate["Other connectors"] = next((first_day[name] for name in ("demo-gmail", "demo-drive", "demo-zoom")
                                                 if connector_key(name, "") == server), gate["Other connectors"])
            keep = [name for name in e["access"] if gate[name] <= day]
            if "Other connectors" not in keep:
                e.pop("_conn", None)
            if keep:
                e["access"] = keep
                e["via"] = {k: v for k, v in e["via"].items() if k in keep}
            else:
                e.pop("access", None)
                e.pop("via", None)
    parents = {s.get("parent") for s in sessions}
    quiet = random.Random(13).sample([s for s in sessions if s["id"] not in parents], 5)
    for s in quiet:
        # Started, but nothing shows access: an agent started, not an identity.
        for e in s["events"]:
            e.pop("access", None)
            e.pop("via", None)
    links = []
    for s in sessions:
        for other in sessions:
            if s["id"] >= other["id"] or s["harness"] != "claude" or other["harness"] != "claude":
                continue
            lo, hi = max(s["start"], other["start"]), min(s["end"], other["end"])
            if hi > lo:
                links.append({"at": (lo + hi) / 2, "from": s["id"], "to": other["id"]})
    if dense:
        # Added after the links, so the extra subagents draw no connections.
        sessions.extend(dense_demo_sessions(start))
    # Identity keys follow the access labels, as the scanner records them from tool names.
    # An invented unnamed connector gets its own key; quiet sessions have no access left.
    other = connector_key("name:Other connectors", "")
    for s in sessions:
        for e in s["events"]:
            extra = e.pop("_conn", None)
            if "access" in e:
                keys = derive_identity_keys(e)
                if extra:
                    keys = (keys - {other}) | ({extra} if isinstance(extra, str) else set(extra))
                add_identities(e, keys)
    data = finish(sessions, links, {}, True)
    # Invented sizes and dates for the storage view.
    data["storage"] = storage_summary({"claude": 1_840_000_000, "codex": 412_000_000, "pi": 36_500_000},
                                      {"claude": timestamp("2025-03-14T09:00:00Z"),
                                       "codex": timestamp("2025-11-02T09:00:00Z"),
                                       "pi": timestamp("2026-06-20T09:00:00Z")})
    if persona is not None:
        if persona not in PERSONAS:
            raise ValueError("unknown persona: " + str(persona))
        data["demoPersona"] = persona
    if data["links"]:
        data["firstMessage"] = dict(data["links"][0],
                                    text="The parser is ready. Can you run the tests and check the output?",
                                    recipient="another Claude agent")
    return data


# Only Haffer is used by the page; nothing else is embedded.
BRAND_FONTS = (("Haffer", "HafferUprightsVF.ttf"),)


def brand_fonts():
    """Embed licensed brand fonts only when a local build supplies them.

    The files live in the git-ignored assets/brand-fonts folder. Without them
    the stylesheet falls back to system sans-serif faces.
    """
    rules = []
    for family, name in BRAND_FONTS:
        path = BASE / "assets/brand-fonts" / name
        if path.is_file():
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            rules.append(f'@font-face{{font-family:"{family}";src:url(data:font/ttf;base64,{encoded}) '
                         'format("truetype");font-weight:100 900;font-style:normal;font-display:block}')
    return "\n".join(rules)


# One photo per persona. Each is a WebP
# in assets/personas (scripts/persona_photos.py makes them from the design's originals),
# embedded as data so the page loads nothing (the CSP allows img-src data: only).
PERSONA_PHOTOS = ("red-giant", "satellite", "constellation", "eclipse", "supernova", "orbiter", "moon", "galaxy")


def persona_photos():
    """The persona photos as a JSON map of name to data URL. A missing file is left out
    and the page shows a plain Black tile in its place."""
    photos = {}
    for name in PERSONA_PHOTOS:
        path = BASE / "assets/personas" / f"{name}.webp"
        if path.is_file():
            photos[name] = "data:image/webp;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return json.dumps(photos, separators=(",", ":"))


# A model name leaves the scanner only when it looks like a model id. Vendor paths such
# as "anthropic/claude-opus-4.6" or "@cf/openai/gpt-oss-20b" and version tags such as
# "claude-opus-4-5@20251101" keep their name; anything that could be a file path, an
# email address or free text becomes "Unknown model". Spaces are never allowed.
MODEL_NAME = re.compile(r"^[A-Za-z0-9._:@+/-]{1,64}$")
MODEL_HOME_PATH = re.compile(r"(?:users|home)/", re.I)
# An "@" with a dotted domain after it (name@example.com) is an address, not a version tag.
MODEL_EMAIL = re.compile(r"[^@/]@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?:$|[/:])")


def export_model(model):
    """The model name as exported: kept only when it looks like a model id.

    Allowed: letters, digits and . _ : @ + / -, 1 to 64 characters, at most two "/",
    never starting with "/" or "~", and never "..", "//", a backslash, a home folder
    ("users/", "home/") or an email address."""
    if not isinstance(model, str) or not MODEL_NAME.match(model):
        return "Unknown model"
    if (model.count("/") > 2 or model.startswith(("/", "~")) or ".." in model or "//" in model
            or "\\" in model or MODEL_HOME_PATH.search(model) or MODEL_EMAIL.search(model)):
        return "Unknown model"
    return model


def exported_identity_keys(data):
    """{position: key} for a replay that was already exported, so a refresh keeps its identities.

    An export replaces identity keys with positions in data.identities.list. This rebuilds
    one stable key per row from its kind and name only: the account, a known command-line
    credential, or a connector with its product (or none when unnamed). Each connector gets
    its own made-up hash from its position, so two logins of one product stay two rows.
    """
    rows = data.get("identities", {}).get("list") if isinstance(data.get("identities"), dict) else None
    if not isinstance(rows, list):
        return {}
    cli = {name: tool for tool, name in CLI_NAMES.items()}
    keys = {}
    for position, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        kind, name = row.get("kind"), row.get("name")
        if kind == "account":
            key = "account"
        elif kind == "cli" and name in cli:
            key = "cli:" + cli[name]
        elif kind == "connector":
            product = re.sub(r" connector(?: [0-9]+)?$", "", name) if row.get("named") and isinstance(
                name, str) else ""
            digest = hashlib.sha256(f"exported:{position}".encode()).hexdigest()[:12]
            key = f"mcp:{digest}:{product if product in CONNECTOR_SYSTEMS else ''}"
        else:
            continue
        if valid_identity_key(key):
            keys[position] = key
    return keys


def write_html(data, output, fonts=True):
    """Write the self-contained replay. fonts=False leaves the licensed fonts out."""
    template = (BASE / "web/index.html").read_text(encoding="utf-8")
    # Explicit export schema also sanitizes cached exports from older versions.
    # Replace native IDs and labels, and never copy arbitrary record metadata.
    identities = {s["id"]: f"agent-{i + 1:04}" for i, s in enumerate(data["sessions"])}
    restored = exported_identity_keys(data)
    sessions = []
    for i, s in enumerate(data["sessions"]):
        session = {k: s[k] for k in ("harness", "start", "end", "coverage") if k in s}
        session.update(id=identities[s["id"]], label=f'{s["harness"].capitalize()} {i + 1:03}',
                       role="subagent" if s.get("role") == "subagent" else "agent",
                       events=[{k: e[k] for k in (
                           "at", "kind", "model", "input", "output", "cacheRead", "cacheWrite", "source",
                           "access", "via", "idn"
                       ) if k in e} for e in s["events"]])
        for e in session["events"]:
            if "model" in e:
                e["model"] = export_model(e["model"])
            # Only known labels and channels leave the scanner; via only for kept labels.
            labels = sorted({l for l in e["access"] if isinstance(l, str)} & ACCESS_LABELS) if isinstance(
                e.get("access"), list) else []
            via = e.get("via") if isinstance(e.get("via"), dict) else {}
            via = {l: via[l] for l in labels if isinstance(via.get(l), str) and via[l] in CHANNELS}
            e.pop("access", None)
            e.pop("via", None)
            # Identity keys are checked against a fixed pattern. They only feed the
            # identity summary and are replaced by list positions below, so no hash is exported.
            # A refreshed export carries positions; they map back through restored.
            keys = sorted({restored.get(k) if type(k) is int else k for k in e["idn"]} - {None}) if isinstance(
                e.get("idn"), list) else []
            keys = [k for k in keys if valid_identity_key(k)]
            e.pop("idn", None)
            if keys:
                e["idn"] = keys
            if labels:
                e["access"] = labels
                if via:
                    e["via"] = via
        if s.get("parent") in identities and s["parent"] != s["id"]:
            session["parent"] = identities[s["parent"]]
        sessions.append(session)
    links = [{"at": link["at"], "from": identities[link["from"]], "to": identities[link["to"]]}
             for link in data["links"]
             if link["from"] in identities and link["to"] in identities and link["from"] != link["to"]]
    exported = finish(sessions, links, data.get("issues", {}), data.get("demo", False))
    # Keys become positions in the exported identity list; no key or hash is written.
    tag_identities(exported["sessions"])
    # Keep an explicitly chosen time zone across cached refreshes. Never guess
    # the subject's local time from whichever browser later opens their replay.
    zone = data.get("timeZone")
    if isinstance(zone, str):
        try:
            ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError):
            pass
        else:
            exported["timeZone"] = zone
    storage = clean_storage(data.get("storage"))
    if storage:
        exported["storage"] = storage
    # What the invite and share buttons use. Fixed text, never built from history.
    exported["invite"] = {"url": REPO_URL, "prompt": INVITE_PROMPT, "public": REPO_PUBLIC}
    # A forced persona is a design-QA aid and is only ever honored in demo builds.
    if data.get("demo") and data.get("demoPersona") in PERSONAS:
        exported["demoPersona"] = data["demoPersona"]
    first = data.get("firstMessage")
    if first and first.get("from") in identities and first.get("to") in identities:
        message = {"at": first["at"], "from": identities[first["from"]], "to": identities[first["to"]]}
        if message in links:
            exported["firstMessage"] = message
    data = exported
    encoded = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    html = template.replace("/* REWIND_FONTS */", brand_fonts() if fonts else "")
    html = html.replace("/* REWIND_STYLE */", (BASE / "web/style.css").read_text(encoding="utf-8"))
    html = html.replace("<!-- CYERA_LOGO -->", (BASE / "assets/cyera-logo.svg").read_text(encoding="utf-8"))
    scripts = "\n".join((BASE / name).read_text(encoding="utf-8")
                        for name in ("web/clock.js", "web/profile.js", "web/logos.js", "web/assets.js",
                                     "web/video.js", "web/music.js", "web/replay.js"))
    html = html.replace("/* REWIND_SCRIPT */", scripts)
    html = html.replace("/* REWIND_PHOTOS */", persona_photos())
    html = html.replace("/* REWIND_DATA */", encoded)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")


def summary_line(ids):
    """The one-line count summary main() prints.

    The systems number is the one every screen shows: named external systems only.
    """
    systems = ids.get("systemCount")
    if systems is None:
        systems = sum(label in SYSTEM_LABELS for label in ids["systems"])
    return (f'{ids["agentsStarted"]} agents started, {ids["subagentsStarted"]} sub-agents started, '
            f'{systems} systems reached')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true",
                        help="use invented example history instead of yours (the same every run)")
    parser.add_argument("--demo-persona", choices=PERSONAS, metavar="NAME",
                        help="with --demo, show this personality instead of the one the rules pick: "
                        + ", ".join(PERSONAS))
    parser.add_argument("--demo-dense", action="store_true",
                        help="with --demo, add agents that each start many sub-agents")
    parser.add_argument("--no-fonts", action="store_true",
                        help="do not embed the licensed brand fonts, for builds that will be shared")
    parser.add_argument("--root", action="append", default=[], metavar="HARNESS=PATH",
                        help="scan only these native homes or JSONL files; repeatable")
    parser.add_argument("--days", type=int, default=365, help="look back this many days (default: 365)")
    parser.add_argument("--since", help="inclusive ISO date or timestamp, UTC if no zone")
    parser.add_argument("--until", help="exclusive ISO date or timestamp, UTC if no zone")
    parser.add_argument("--omit-first-message", action="store_true",
                        help="omit the first preserved agent message and its story pause")
    parser.add_argument("--time-zone", help="IANA time zone for profile dates and Night Watch, e.g. "
                        "Asia/Jerusalem. \"auto\" uses this computer's setting and is skipped if unknown.")
    parser.add_argument("--output", type=Path, default=BASE / "out/rewind.html",
                        help="where to write the HTML (default: out/rewind.html)")
    # Accepted so "python3 rewind.py ... ." style calls work. Scanning is chosen
    # with --root, so this is only ever "." and is otherwise rejected.
    parser.add_argument("here", nargs="?", help=argparse.SUPPRESS)
    parser.add_argument("--open", action="store_true", help="open the result in your default browser")
    args = parser.parse_args()
    # Windows ships no time-zone database for Python; the tzdata package provides one.
    no_database = valid_zone("UTC") is None
    tzdata_hint = " On Windows, run: py -m pip install tzdata" if no_database else ""
    if args.time_zone == "auto":
        args.time_zone = detect_time_zone()
        if not args.time_zone:
            print("Could not tell this computer's time zone. The Eclipse and Night Watch need one: "
                  "add --time-zone Region/City to set it." + tzdata_hint, file=sys.stderr)
    if args.time_zone:
        try:
            ZoneInfo(args.time_zone)
        except (ValueError, ZoneInfoNotFoundError):
            parser.error("time zone not found in the local time-zone database." + tzdata_hint)
    if (args.demo_persona or args.demo_dense) and not args.demo:
        parser.error("--demo-persona and --demo-dense need --demo")
    if args.here not in (None, "."):
        parser.error("unrecognized arguments: " + args.here + " (use --root HARNESS=PATH to choose a history)")
    if not 0 < args.days <= 36500:
        parser.error("--days must be between 1 and 36500")
    since = timestamp(args.since) if args.since else (
        datetime.now(timezone.utc) - timedelta(days=args.days)).timestamp()
    until = timestamp(args.until) if args.until else None
    if since is None or (args.until and until is None):
        parser.error("invalid ISO date")
    if until is not None and until <= since:
        parser.error("--until must be later than --since")
    roots = []
    for value in args.root:
        kind, sep, path = value.partition("=")
        if not sep or kind not in HARNESSES or not path:
            parser.error("--root expects HARNESS=PATH; harnesses: " + ", ".join(HARNESSES))
        roots.append((kind, Path(path)))
    spinner = None
    try:
        if args.demo:
            data = demo_data(args.demo_persona, args.demo_dense)
            if args.omit_first_message:
                data.pop("firstMessage", None)
        else:
            print("Scanning your local agent history. Big histories can take a few minutes; "
                  "leave it running.", file=sys.stderr)
            spinner = Spinner().start("Looking for agent history")
            data = scan(roots or defaults(), since, until, first_message=not args.omit_first_message,
                        progress=spinner.update)
            spinner.update("Building your replay")
        if args.time_zone:
            data["timeZone"] = args.time_zone
        output = args.output.expanduser().resolve()
        write_html(data, output, fonts=not args.no_fonts)
    finally:
        # Stopped on every exit, so the spinner never paints over an error.
        if spinner:
            spinner.stop()
    print(f'{len(data["sessions"])} agents and sub-agents, {len(data["links"])} messages between agents')
    ids = data["identities"]
    print(summary_line(ids))
    stored = sum(row["bytes"] for row in data.get("storage", []))
    if stored:
        unit, size = next((u, n) for u, n in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3), ("bytes", 1))
                          if stored >= n or n == 1)
        print(f"Agent history on this computer: {stored / size:.1f} {unit}" if size > 1 else
              f"Agent history on this computer: {stored} bytes")
    for issue, count in data["issues"].items():
        print(f"  {issue}: {count}", file=sys.stderr)
    print(output)
    if args.open:
        webbrowser.open(output.as_uri())


if __name__ == "__main__":
    main()
