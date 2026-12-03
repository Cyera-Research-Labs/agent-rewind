"""Additional native history readers. No clients, network requests or writes."""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
import sqlite3


def obj(value):
    return value if isinstance(value, dict) else {}


def number(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def session(kind, root, native):
    home = str(root.resolve())
    native = str(native)
    sid = hashlib.sha256(f"{kind}:{home}:{native}".encode()).hexdigest()[:16]
    return {"id": sid, "native": native, "harness": kind, "home": home,
            "aliases": {native}, "pending": [], "events": []}


def event(at, model="Unknown model", usage=None):
    value = {"at": at, "kind": "activity", "model": model or "Unknown model"}
    if usage is not None:
        value["kind"] = "usage"
        value.update(zip(("input", "output", "cacheRead", "cacheWrite"), usage))
    return value


def json_rows(path, issues):
    try:
        if path.suffix == ".json":
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                yield value
            return
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        yield row
                except ValueError:
                    issues["Malformed records skipped"] += 1
    except (OSError, ValueError):
        issues["Unreadable history records"] += 1


def gemini(root, issues, timestamp):
    paths = [root] if root.is_file() else sorted(
        p for p in (root / "tmp").rglob("session-*")
        if p.suffix in (".json", ".jsonl") and p.parent.name == "chats")
    for path in paths:
        rows = list(json_rows(path, issues))
        if not rows:
            continue
        header = rows[0]
        native = header.get("sessionId")
        if not native:
            issues["Gemini records without native identity"] += 1
            continue
        result = session("gemini", root, native)
        records = header.get("messages") if path.suffix == ".json" else rows[1:]
        if not isinstance(records, list):
            continue
        unique = {}
        for row in records:
            if not isinstance(row, dict):
                continue
            at = timestamp(row.get("timestamp"))
            if at is None or row.get("type") not in ("user", "gemini"):
                continue
            usage = None
            if row.get("type") == "gemini" and isinstance(row.get("tokens"), dict):
                tokens = row["tokens"]
                incoming = number(tokens.get("input"))
                outgoing = number(tokens.get("output")) + number(tokens.get("thoughts"))
                cached = number(tokens.get("cached"))
                total, tool = number(tokens.get("total")), number(tokens.get("tool"))
                if total == incoming + outgoing + tool:
                    incoming += tool
                if (total and total != incoming + outgoing) or cached > incoming:
                    issues["Gemini usage could not be reconciled"] += 1
                else:
                    usage = (incoming - cached, outgoing, cached, 0)
            e = event(at, row.get("model"), usage)
            key = row.get("id") or json.dumps(row, sort_keys=True)
            old = unique.get(key)
            if old is not None and old["kind"] == "usage" and e["kind"] == "usage":
                for field in ("input", "output", "cacheRead", "cacheWrite"):
                    e[field] = max(e[field], old[field])
            unique[key] = e
        result["events"] = list(unique.values())
        yield result


def opencode(root, issues, timestamp):
    path = root if root.is_file() else root / "opencode.db"
    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT id,time_created FROM session ORDER BY id"):
                result = session("opencode", root, row["id"])
                start = timestamp(row["time_created"])
                if start is not None:
                    result["events"].append(event(start))
                for message in db.execute(
                    "SELECT id,time_created,data FROM message WHERE session_id=? ORDER BY time_created,id",
                    (row["id"],),
                ):
                    try:
                        data = json.loads(message["data"])
                    except ValueError:
                        issues["Malformed OpenCode messages"] += 1
                        continue
                    if not isinstance(data, dict):
                        continue
                    at = timestamp(obj(data.get("time")).get("completed")
                                   or obj(data.get("time")).get("created")
                                   or message["time_created"])
                    if at is None:
                        continue
                    model = data.get("modelID") or obj(data.get("model")).get("modelID")
                    tokens = data.get("tokens")
                    usage = None
                    if data.get("role") == "assistant" and isinstance(tokens, dict):
                        cache = obj(tokens.get("cache"))
                        usage = (number(tokens.get("input")),
                                 number(tokens.get("output")) + number(tokens.get("reasoning")),
                                 number(cache.get("read")), number(cache.get("write")))
                    result["events"].append(event(at, model, usage))
                yield result
    except sqlite3.Error:
        issues["Unsupported or unreadable OpenCode database"] += 1


def copilot(root, issues, timestamp):
    paths = [root] if root.is_file() else sorted((root / "session-state").glob("*/events.jsonl"))
    for path in paths:
        result = None
        model = "Unknown model"
        seen = set()
        for row in json_rows(path, issues):
            payload = obj(row.get("data"))
            if row.get("type") == "session.start":
                native = payload.get("sessionId")
                if native:
                    result = session("copilot", root, native)
                    result["_coverage"] = "session-totals"
            if result is None:
                continue
            at = timestamp(row.get("timestamp"))
            if at is None:
                continue
            rid = row.get("id")
            if rid and rid in seen:
                continue
            if rid:
                seen.add(rid)
            if row.get("type") == "session.model_change":
                model = payload.get("newModel") or model
            if row.get("type") == "session.auto_mode_resolved":
                model = payload.get("chosenModel") or model
            if row.get("type") == "assistant.message":
                model = payload.get("model") or model
            result["events"].append(event(at, model))
            if row.get("type") == "session.shutdown":
                for name, metrics in obj(payload.get("modelMetrics")).items():
                    details = obj(obj(metrics).get("tokenDetails"))
                    fields = ("input", "output", "cache_read", "cache_write")
                    if not all(isinstance(obj(details.get(k)).get("tokenCount"), int) for k in fields):
                        issues["Copilot shutdown without complete token details"] += 1
                        continue
                    result["events"].append(event(
                        at, name, tuple(number(details[k]["tokenCount"]) for k in fields)))
        if result:
            yield result


# SQLite json_type names mapped back to the Python value json.loads would give.
JSON_SCALARS = {"true": True, "false": False, "null": None}


def json_field(kind, value):
    """Rebuild the Python value of one json_extract result from its json_type."""
    if kind is None:
        return None
    if kind in JSON_SCALARS:
        return JSON_SCALARS[kind]
    if kind in ("object", "array"):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return None
    return value


# Only the fields Rewind needs leave SQLite: no message text, no full values.
# json_valid guards each row, so one malformed value cannot stop the query.
def cursor_field_sql(prefix, fields):
    columns = ", ".join(f"json_type(v,'$.{f}'), json_extract(v,'$.{f}')" for f in fields)
    return (f"SELECT key, {columns} FROM (SELECT key, CAST(value AS TEXT) AS v FROM cursorDiskKV "
            f"WHERE key LIKE '{prefix}:%' AND value IS NOT NULL) "
            "WHERE json_valid(v) AND json_type(v)='object'")


def cursor_editor_sql(db, root, timestamp):
    """Cursor editor sessions with SQLite reading the JSON, so large values stay in C."""
    results = {}
    for key, kind, value in db.execute(cursor_field_sql("composerData", ["createdAt"])):
        native = key.split(":", 1)[1]
        at = timestamp(json_field(kind, value))
        if at is None:
            continue
        s = session("cursor", root, native)
        s["_coverage"] = "activity-only"
        s["events"].append(event(at))
        results[native] = s
    for key, kind, value, model_kind, model in db.execute(
        cursor_field_sql("bubbleId", ["createdAt", "modelInfo.modelName"])
    ):
        sid = key.split(":")[1]
        if sid not in results:
            continue
        at = timestamp(json_field(kind, value))
        if at is not None:
            results[sid]["events"].append(event(at, json_field(model_kind, model)))
    return results


def cursor_editor_python(db, root, timestamp):
    """The same result, parsed in Python. Used when SQLite has no JSON functions."""
    results = {}
    for key, raw in db.execute(
        "SELECT key,value FROM cursorDiskKV WHERE key LIKE 'composerData:%' AND value IS NOT NULL"
    ):
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        native = key.split(":", 1)[1]
        at = timestamp(data.get("createdAt"))
        if at is None:
            continue
        s = session("cursor", root, native)
        s["_coverage"] = "activity-only"
        s["events"].append(event(at))
        results[native] = s
    for key, raw in db.execute(
        "SELECT key,value FROM cursorDiskKV WHERE key LIKE 'bubbleId:%' AND value IS NOT NULL"
    ):
        sid = key.split(":")[1]
        if sid not in results:
            continue
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        at = timestamp(data.get("createdAt"))
        if at is not None:
            results[sid]["events"].append(
                event(at, obj(data.get("modelInfo")).get("modelName")))
    return results


def cursor(root, issues, timestamp):
    """Cursor timestamps only. Numeric counters are not assumed to be request usage."""
    editor = root if root.is_file() else root / "globalStorage/state.vscdb"
    if editor.exists():
        try:
            with closing(sqlite3.connect(editor.as_uri() + "?mode=ro", uri=True)) as db:
                try:
                    results = cursor_editor_sql(db, root, timestamp)
                except sqlite3.OperationalError as error:
                    if "no such function" not in str(error):
                        raise
                    results = cursor_editor_python(db, root, timestamp)
                yield from results.values()
        except sqlite3.Error:
            issues["Unsupported or unreadable Cursor editor database"] += 1
    if root.is_dir():
        for path in sorted((root / "chats").glob("*/*/store.db")):
            try:
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    for (raw,) in db.execute("SELECT value FROM meta"):
                        try:
                            metadata = json.loads(bytes.fromhex(raw))
                        except (ValueError, TypeError):
                            continue
                        if not isinstance(metadata, dict):
                            continue
                        native = metadata.get("agentId")
                        at = timestamp(metadata.get("createdAt"))
                        if not native or at is None:
                            continue
                        s = session("cursor", root, native)
                        s["_coverage"] = "activity-only"
                        s["events"].append(event(at))
                        yield s
                        break
            except sqlite3.Error:
                issues["Unreadable Cursor CLI metadata"] += 1


def sqlite_files(path):
    """A SQLite database and its write-ahead log, which holds its newest records."""
    return [path, path.with_name(path.name + "-wal")]


def history_files(kind, root):
    """The files each reader above opens, for the storage view. Nothing is opened here."""
    if root.is_file():
        return sqlite_files(root) if kind in ("opencode", "cursor") else [root]
    if not root.is_dir():
        return []
    if kind == "opencode":
        return sqlite_files(root / "opencode.db")
    if kind == "gemini":
        return sorted(p for p in (root / "tmp").rglob("session-*")
                      if p.suffix in (".json", ".jsonl") and p.parent.name == "chats")
    if kind == "copilot":
        return sorted((root / "session-state").glob("*/events.jsonl"))
    if kind == "cursor":
        paths = sqlite_files(root / "globalStorage/state.vscdb")
        for store in sorted((root / "chats").glob("*/*/store.db")):
            paths.extend(sqlite_files(store))
        return paths
    return []


def read(kind, root, issues, timestamp):
    readers = {"opencode": opencode, "gemini": gemini, "copilot": copilot, "cursor": cursor}
    return readers[kind](root, issues, timestamp)
