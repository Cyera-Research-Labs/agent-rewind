import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import rewind
import sources


class NativeSourcesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, rows):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(row) for row in rows))
        return path

    def scan(self, kind, **kwargs):
        return rewind.scan([(kind, self.root)], **kwargs)

    def test_gemini_deduplicates_updates_and_counts_cache_and_reasoning_once(self):
        message = {"id": "reply", "type": "gemini", "timestamp": "2026-09-01T00:00:02Z",
                   "model": "gemini-test", "content": "private response",
                   "tokens": {"input": 100, "output": 8, "thoughts": 2,
                              "cached": 60, "tool": 0, "total": 110}}
        self.write("tmp/project/chats/session-test.jsonl", [
            {"sessionId": "gemini-test"},
            {"id": "user", "type": "user", "timestamp": "2026-09-01T00:00:00Z",
             "content": "private prompt"},
            message, dict(message, toolCalls=[{"name": "write_file"}]),
        ])
        data = self.scan("gemini")
        self.assertEqual(len(data["sessions"]), 1)
        events = data["sessions"][0]["events"]
        self.assertEqual(len(events), 2)
        self.assertEqual((events[1]["input"], events[1]["output"], events[1]["cacheRead"],
                          events[1]["cacheWrite"]), (40, 10, 60, 0))
        self.assertNotIn("private", json.dumps(data))
        self.assertEqual(data["sessions"][0]["coverage"], "transcript")

    def test_gemini_legacy_json_and_unreconciled_usage(self):
        path = self.root / "tmp/p/chats/session-old.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"sessionId": "old", "messages": [
            {"id": "m", "type": "gemini", "timestamp": "2026-09-01",
             "model": "g", "tokens": {"input": 10, "output": 2, "total": 999}}]}))
        data = self.scan("gemini")
        self.assertEqual(data["sessions"][0]["events"][0]["kind"], "activity")
        self.assertEqual(data["issues"]["Gemini usage could not be reconciled"], 1)

    def test_opencode_reads_message_usage_without_adding_session_totals(self):
        with closing(sqlite3.connect(self.root / "opencode.db")) as db, db:
            db.execute("CREATE TABLE session(id TEXT,time_created INTEGER,tokens_input INTEGER)")
            db.execute("CREATE TABLE message(id TEXT,session_id TEXT,time_created INTEGER,data TEXT)")
            db.execute("INSERT INTO session VALUES('s',1788220800000,1000)")
            db.execute("INSERT INTO message VALUES('m','s',1788220801000,?)", (json.dumps({
                "role": "assistant", "modelID": "model", "time": {"completed": 1788220802000},
                "tokens": {"input": 10, "output": 3, "reasoning": 2,
                           "cache": {"read": 20, "write": 5}},
            }),))
        data = self.scan("opencode")
        self.assertEqual(len(data["sessions"]), 1)
        event = data["sessions"][0]["events"][-1]
        self.assertEqual((event["at"], event["model"], event["input"], event["output"],
                          event["cacheRead"], event["cacheWrite"]),
                         (1788220802, "model", 10, 5, 20, 5))
        with closing(sqlite3.connect(self.root / "opencode.db")) as db:
            self.assertEqual(db.execute("SELECT tokens_input FROM session").fetchone()[0], 1000)

    def test_copilot_totals_keep_their_models_and_shutdown_timestamp(self):
        def detail(i, o, c, w):
            return dict(zip(("input", "output", "cache_read", "cache_write"),
                            ({"tokenCount": n} for n in (i, o, c, w))))
        shutdown = {"id": "end", "type": "session.shutdown", "timestamp": "2026-09-01T00:01:00Z",
                    "data": {"modelMetrics": {
                        "model-a": {"tokenDetails": detail(10, 2, 5, 0)},
                        "model-b": {"tokenDetails": detail(20, 3, 7, 4)},
                    }}}
        self.write("session-state/s/events.jsonl", [
            {"id": "start", "type": "session.start", "timestamp": "2026-09-01T00:00:00Z",
             "data": {"sessionId": "s"}},
            {"id": "model", "type": "session.auto_mode_resolved",
             "timestamp": "2026-09-01T00:00:01Z", "data": {"chosenModel": "model-a"}},
            shutdown, shutdown,
        ])
        data = self.scan("copilot")
        s = data["sessions"][0]
        self.assertEqual(s["coverage"], "session-totals")
        events = [e for e in s["events"] if e["kind"] == "usage"]
        self.assertEqual(len(events), 2)
        self.assertEqual({e["model"] for e in events}, {"model-a", "model-b"})
        self.assertTrue(all(e["at"] == rewind.timestamp("2026-09-01T00:01:00Z") for e in events))
        self.assertEqual(sum(e["input"] + e["output"] + e["cacheRead"] + e["cacheWrite"]
                             for e in events), 51)

    def test_cursor_timestamps_do_not_become_usage_or_expose_metadata_secrets(self):
        dbpath = self.root / "globalStorage/state.vscdb"
        dbpath.parent.mkdir()
        with closing(sqlite3.connect(dbpath)) as db, db:
            db.execute("CREATE TABLE cursorDiskKV(key TEXT,value TEXT)")
            db.execute("INSERT INTO cursorDiskKV VALUES(?,?)", ("composerData:s", json.dumps({
                "createdAt": 1788220800000, "text": "private content"})))
            db.execute("INSERT INTO cursorDiskKV VALUES(?,?)", ("bubbleId:s:m", json.dumps({
                "createdAt": "2026-09-01T00:01:00Z", "modelInfo": {"modelName": "cursor-model"},
                "tokenCount": {"inputTokens": 999, "outputTokens": 99}, "text": "private content"})))
        cli = self.root / "chats/project/cli/store.db"
        cli.parent.mkdir(parents=True)
        with closing(sqlite3.connect(cli)) as db, db:
            db.execute("CREATE TABLE meta(key TEXT,value TEXT)")
            raw = json.dumps({"agentId": "cli", "createdAt": 1788220805000,
                              "blobEncryptionKey": "SECRET_SENTINEL"}).encode().hex()
            db.execute("INSERT INTO meta VALUES('0',?)", (raw,))
        data = self.scan("cursor")
        self.assertEqual(len(data["sessions"]), 2)
        self.assertTrue(all(s["coverage"] == "activity-only" for s in data["sessions"]))
        self.assertFalse(any(e["kind"] == "usage" for s in data["sessions"] for e in s["events"]))
        self.assertNotIn("SECRET_SENTINEL", json.dumps(data))
        self.assertNotIn("private content", json.dumps(data))
        self.assertEqual(sorted(len(s["events"]) for s in data["sessions"]), [1, 2])

    def cursor_editor(self):
        """A Cursor editor database with the odd values real histories can hold."""
        dbpath = self.root / "globalStorage/state.vscdb"
        dbpath.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            ("composerData:a", json.dumps({"createdAt": 1788220800000, "text": "private content"})),
            ("composerData:b", json.dumps({"createdAt": "2026-09-02T10:00:00Z"})),
            ("composerData:c", json.dumps({"createdAt": True})),
            ("composerData:d", json.dumps({"createdAt": {"nested": 1}})),
            ("composerData:e", "not json"),
            ("composerData:f", json.dumps(["list"])),
            ("composerData:g", json.dumps({"createdAt": 1788220800.5})),
            ("composerData:h", json.dumps({"other": 1})),
            ("bubbleId:a:1", json.dumps({"createdAt": "2026-09-01T00:01:00Z",
                                          "modelInfo": {"modelName": "cursor-model"}})),
            ("bubbleId:a:2", json.dumps({"createdAt": 1788220900000, "modelInfo": "text"})),
            ("bubbleId:a:3", json.dumps({"createdAt": 1788221000000, "modelInfo": {"modelName": None}})),
            ("bubbleId:a:4", json.dumps({"createdAt": 1788221100000, "modelInfo": {"modelName": 7}})),
            ("bubbleId:a:5", json.dumps({"createdAt": False})),
            ("bubbleId:a:6", "{broken"),
            ("bubbleId:b:1", json.dumps({"createdAt": "2026-09-02T10:05:00Z", "modelInfo": {}})),
            ("bubbleId:zzz:1", json.dumps({"createdAt": 1788220800000})),
            ("bubbleId:g:1", None),
        ]
        with closing(sqlite3.connect(dbpath)) as db, db:
            db.execute("CREATE TABLE cursorDiskKV(key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
            db.executemany("INSERT INTO cursorDiskKV VALUES(?,?)", rows)
            db.execute("INSERT INTO cursorDiskKV VALUES(?,?)",
                       ("bubbleId:g:2", json.dumps({"createdAt": 1788220801000}).encode()))
        return dbpath

    def test_cursor_sql_scan_matches_the_python_scan(self):
        dbpath = self.cursor_editor()
        with closing(sqlite3.connect(dbpath)) as db:
            fast = sources.cursor_editor_sql(db, self.root, rewind.timestamp)
            slow = sources.cursor_editor_python(db, self.root, rewind.timestamp)
        self.assertEqual(sorted(fast), ["a", "b", "g"])
        self.assertEqual(fast, slow)
        self.assertEqual([e.get("model") for e in fast["a"]["events"]],
                         ["Unknown model", "cursor-model", "Unknown model", "Unknown model", 7])

    def test_cursor_scan_falls_back_when_sqlite_has_no_json(self):
        self.cursor_editor()
        original = sources.cursor_editor_sql

        def no_json(db, root, timestamp):
            raise sqlite3.OperationalError("no such function: json_valid")
        sources.cursor_editor_sql = no_json
        try:
            slow = self.scan("cursor")
        finally:
            sources.cursor_editor_sql = original
        self.assertEqual(slow, self.scan("cursor"))

    def test_storage_sums_history_sizes_once_and_exports_no_real_paths(self):
        self.write("tmp/project/chats/session-a.jsonl", [
            {"sessionId": "g1"}, {"id": "u", "type": "user", "timestamp": "2024-01-05T00:00:00Z"}])
        (self.root / "tmp/project/chats/session-b.json").write_text(json.dumps(
            {"sessionId": "g2", "messages": [{"id": "u", "type": "user", "timestamp": "2026-09-01T00:00:00Z"}]}))
        (self.root / "tmp/project/notes.txt").write_text("x" * 5000)  # not history: not counted
        files = sorted((self.root / "tmp/project/chats").iterdir())
        expected = sum(f.stat().st_size for f in files)
        # The second root is a file the first root already reaches: counted once.
        data = rewind.scan([("gemini", self.root), ("gemini", files[0])],
                           since=rewind.timestamp("2026-01-01T00:00:00Z"))
        self.assertEqual(data["storage"], [{"harness": "gemini", "bytes": expected,
                                            "label": "Gemini chats", "location": "~/.gemini",
                                            "oldest": rewind.timestamp("2024-01-05T00:00:00Z")}])
        out = self.root / "out.html"
        data["storage"].append({"harness": "gemini", "bytes": 10, "location": str(self.root),
                                "path": str(self.root)})
        data["storage"].append({"harness": "unknown", "bytes": 10, "location": "/Users/someone"})
        rewind.write_html(data, out, fonts=False)
        html = out.read_text()
        self.assertNotIn(str(self.root), html)
        self.assertNotIn("/Users/someone", html)
        exported = json.loads(html.split('<script id="rewind-data" type="application/json">', 1)[1]
                              .split("</script>", 1)[0])
        self.assertEqual(exported["storage"], [{"harness": "gemini", "bytes": expected + 10,
                                                "label": "Gemini chats", "location": "~/.gemini",
                                                "oldest": rewind.timestamp("2024-01-05T00:00:00Z")}])

    def test_storage_counts_a_hard_link_once(self):
        first = self.write("session-state/one/events.jsonl", [{"type": "session.start"}])
        (self.root / "session-state/two").mkdir()
        try:
            (self.root / "session-state/two/events.jsonl").hardlink_to(first)
        except (AttributeError, OSError):
            import os
            os.link(first, self.root / "session-state/two/events.jsonl")
        self.assertEqual(len(sources.history_files("copilot", self.root)), 2)
        sizes = rewind.scan([("copilot", self.root)])["storage"]
        # No session has events, so there is no oldest date, but the bytes still count once.
        self.assertEqual(sizes, [{"harness": "copilot", "bytes": first.stat().st_size,
                                  "label": "Copilot sessions", "location": "~/.copilot", "oldest": None}])

    def test_storage_summary_math_and_order(self):
        rows = rewind.storage_summary({"codex": 2_000, "claude": 3_000, "pi": 0, "bad": 5,
                                       "cursor": True}, {"claude": 10.0, "codex": float("nan")})
        self.assertEqual(rows, [
            {"harness": "claude", "bytes": 3000, "label": "Claude Code history",
             "location": "~/.claude", "oldest": 10.0},
            {"harness": "codex", "bytes": 2000, "label": "Codex sessions",
             "location": "~/.codex", "oldest": None}])
        self.assertEqual(rewind.clean_storage("nope"), [])
        self.assertEqual(rewind.clean_storage([{"harness": "pi", "bytes": 5, "oldest": 3},
                                               {"harness": "pi", "bytes": 7, "oldest": 2}]),
                         [{"harness": "pi", "bytes": 12, "label": "Pi sessions",
                          "location": "~/.pi/agent", "oldest": 2.0}])

    def test_demo_storage_is_exported(self):
        out = self.root / "demo.html"
        rewind.write_html(rewind.demo_data(), out, fonts=False)
        html = out.read_text()
        self.assertIn('"location":"~/.claude"', html)


if __name__ == "__main__":
    unittest.main()
