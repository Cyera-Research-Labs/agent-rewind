import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import rewind


def claude(session, at, mid, usage=None, content=None):
    return {"type": "assistant", "sessionId": session, "timestamp": at,
            "uuid": f"{mid}-{at}", "message": {
                "id": mid, "model": "Claude test", "usage": usage or {
                    "input_tokens": 10, "output_tokens": 3,
                    "cache_read_input_tokens": 7, "cache_creation_input_tokens": 2},
                "content": content or []}}


def codex_count(at, values, last=None):
    def usage(values):
        return dict(zip(("input_tokens", "output_tokens", "cached_input_tokens",
                         "cache_write_input_tokens"), values))
    return {"type": "event_msg", "timestamp": at, "payload": {
        "type": "token_count", "info": {"total_token_usage": usage(values),
                                       "last_token_usage": usage(last or values)}}}


U1 = "4f1c0a9e-1111-4222-8333-0123456789ab"
U2 = "77aa5e21-2222-4333-8444-ba9876543210"


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, path, rows):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        return path

    def scan(self, kind="claude", **kwargs):
        return rewind.scan([(kind, self.root)], **kwargs)

    def test_profile_time_zone_survives_refresh_without_guessing(self):
        data = rewind.demo_data()
        path = self.root / "profile.html"
        def read_export():
            return json.loads(re.search(
                r'<script id="rewind-data" type="application/json">(.*?)</script>',
                path.read_text(encoding="utf-8"), re.S)[1])
        rewind.write_html(data, path)
        self.assertNotIn("timeZone", read_export())
        data["timeZone"] = "Asia/Jerusalem"
        # Make the schema assertion independent of the host's optional tzdata.
        with patch.object(rewind, "ZoneInfo"):
            rewind.write_html(data, path)
            exported = read_export()
            self.assertEqual(exported["timeZone"], "Asia/Jerusalem")
            rewind.write_html(exported, path)
            self.assertEqual(read_export()["timeZone"], "Asia/Jerusalem")
        data["timeZone"] = "PRIVATE_INVALID_ZONE"
        rewind.write_html(data, path)
        self.assertNotIn("PRIVATE_INVALID_ZONE", path.read_text(encoding="utf-8"))
        self.assertNotIn("timeZone", read_export())

    def test_claude_streaming_updates_count_once_including_cache(self):
        self.write("projects/example/a.jsonl", [
            claude("a", "2026-09-01T00:00:00Z", "msg-1"),
            claude("a", "2026-09-01T00:00:01Z", "msg-1", {
                "input_tokens": 10, "output_tokens": 9,
                "cache_read_input_tokens": 7, "cache_creation_input_tokens": 2}),
            claude("a", "2026-09-01T00:00:02Z", "msg-2"),
        ])
        events = self.scan()["sessions"][0]["events"]
        self.assertEqual(len(events), 2)
        self.assertEqual([(e["input"], e["output"], e["cacheRead"], e["cacheWrite"])
                          for e in events], [(10, 9, 7, 2), (10, 3, 7, 2)])

    def test_codex_cumulative_deltas_and_model_switch(self):
        self.write("sessions/a.jsonl", [
            {"type": "session_meta", "payload": {"id": "thread-a"}},
            {"type": "turn_context", "timestamp": "2026-09-01T00:00:00Z",
             "payload": {"model": "First"}},
            codex_count("2026-09-01T00:00:01Z", [100, 10, 60, 0]),
            codex_count("2026-09-01T00:00:02Z", [100, 10, 60, 0]),
            {"type": "turn_context", "timestamp": "2026-09-02T00:00:00Z",
             "payload": {"model": "Second"}},
            codex_count("2026-09-02T00:00:01Z", [160, 30, 80, 0], [60, 20, 20, 0]),
        ])
        result = self.scan("codex")
        events = result["sessions"][0]["events"]
        self.assertEqual(len(events), 2)
        self.assertEqual([e["model"] for e in events], ["First", "Second"])
        self.assertEqual([(e["input"], e["output"], e["cacheRead"]) for e in events],
                         [(40, 10, 60), (40, 20, 20)])
        filtered = self.scan("codex", since=rewind.timestamp("2026-09-02"))
        self.assertEqual(filtered["sessions"][0]["events"], events[1:])

    def test_codex_gap_is_unknown_model_and_reset_is_not_added(self):
        self.write("sessions/a.jsonl", [
            {"type": "turn_context", "timestamp": "2026-09-01T00:00:00Z",
             "payload": {"model": "Known"}},
            codex_count("2026-09-01T00:00:01Z", [100, 10, 60, 0], [20, 2, 10, 0]),
            codex_count("2026-09-01T00:00:02Z", [20, 2, 10, 0]),
            codex_count("2026-09-01T00:00:03Z", [40, 4, 20, 0], [20, 2, 10, 0]),
        ])
        result = self.scan("codex")
        self.assertEqual([e["model"] for e in result["sessions"][0]["events"]],
                         ["Unknown model", "Known"])
        self.assertEqual(result["issues"]["Counter resets: baseline restarted"], 1)

    def test_pi_duplicate_and_cached_usage(self):
        entry = {"type": "message", "id": "m1", "timestamp": "2026-09-01T00:00:01Z",
                 "message": {"role": "assistant", "model": "Pi test",
                             "usage": {"input": 5, "output": 2, "cacheRead": 8, "cacheWrite": 3}}}
        self.write("sessions/a.jsonl", [{"type": "session", "id": "pi-a"},
                                       entry, entry])
        event = self.scan("pi")["sessions"][0]["events"][0]
        self.assertEqual((event["input"], event["output"], event["cacheRead"], event["cacheWrite"]),
                         (5, 2, 8, 3))

    def test_links_resolve_native_recipient_and_hide_excerpts(self):
        content = [{"type": "tool_use", "name": "SendMessage", "id": "tool-1",
                    "input": {"to": "bbbbbbbb", "message": "private message"}}]
        self.write("projects/p/aaaaaaaa-1111.jsonl", [
            claude("aaaaaaaa-1111", "2026-09-01T00:00:01Z", "m1", content=content)])
        self.write("projects/p/bbbbbbbb-2222.jsonl", [
            claude("bbbbbbbb-2222", "2026-09-01T00:00:00Z", "m2")])
        result = self.scan()
        self.assertEqual(len(result["links"]), 1)
        self.assertNotIn("text", result["links"][0])
        self.assertNotIn("private message", json.dumps(result))
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_ambiguous_alias_does_not_draw_a_connection(self):
        for sid in ("a", "b"):
            self.write(f"projects/p/{sid}.jsonl", [
                {"type": "agent-name", "agentName": "worker"},
                claude(sid, "2026-09-01T00:00:00Z", sid)])
        self.write("projects/p/c.jsonl", [
            claude("c", "2026-09-01T00:00:01Z", "c", content=[
                {"type": "tool_use", "name": "SendMessage", "id": "t1",
                 "input": {"recipient": "worker", "content": "hello"}}])])
        result = self.scan()
        self.assertEqual(result["links"], [])
        self.assertEqual(result["issues"]["Messages with unresolved recipients"], 1)

    def test_first_send_contains_only_time_and_anonymous_endpoints(self):
        def send(call, text):
            return [{"type": "tool_use", "name": "SendMessage", "id": call,
                     "input": {"to": "receiver", "message": text}}]
        self.write("projects/p/sender.jsonl", [
            claude("sender", "2026-09-01T00:01:00Z", "m1",
                   content=send("call1", "First preserved message.")),
            claude("sender", "2026-09-02T00:01:00Z", "m2",
                   content=send("call2", "SECOND_MESSAGE_MUST_NOT_BE_EXPORTED")),
        ])
        self.write("projects/p/receiver.jsonl", [
            claude("receiver", "2026-09-01T00:00:00Z", "r1")])
        private = self.scan()
        self.assertNotIn("firstMessage", private)
        data = self.scan(first_message=True)
        self.assertEqual(set(data["firstMessage"]), {"at", "from", "to"})
        self.assertEqual(data["firstMessage"]["at"], rewind.timestamp("2026-09-01T00:01:00Z"))
        self.assertIsNotNone(data["firstMessage"]["to"])
        self.assertNotIn("SECOND_MESSAGE_MUST_NOT_BE_EXPORTED", json.dumps(data))
        self.assertNotIn("First preserved message.", json.dumps(data))
        self.assertTrue(all("text" not in link for link in data["links"]))
        later = self.scan(first_message=True, since=rewind.timestamp("2026-09-02"))
        self.assertNotIn("firstMessage", later)  # Receiver is outside this retained range.

    def test_unresolved_send_is_not_a_first_message_milestone(self):
        self.write("projects/p/sender.jsonl", [
            claude("sender", "2026-09-01T00:01:00Z", "m1", content=[
                {"type": "tool_use", "name": "SendMessage", "id": "call",
                 "input": {"to": "PRIVATE_RECIPIENT", "message": "PRIVATE_BODY"}}])])
        data = self.scan(first_message=True)
        self.assertNotIn("firstMessage", data)
        self.assertNotIn("PRIVATE_", json.dumps(data))
        self.assertEqual(data["links"], [])

    def test_subagent_keeps_separate_identity(self):
        self.write("projects/p/parent.jsonl", [
            claude("parent", "2026-09-01T00:00:00Z", "p")])
        child = claude("parent", "2026-09-01T00:00:01Z", "c")
        child.update({"agentId": "child", "isSidechain": True})
        self.write("projects/p/parent/subagents/agent-child.jsonl", [child])
        result = self.scan()
        self.assertEqual(len(result["sessions"]), 2)
        self.assertEqual(len({s["id"] for s in result["sessions"]}), 2)

    def test_subagent_links_to_its_parent_and_is_counted_separately(self):
        self.write("projects/p/parent.jsonl", [
            claude("parent", "2026-09-01T00:00:00Z", "p")])
        child = claude("parent", "2026-09-01T00:00:01Z", "c")
        child.update({"agentId": "child", "isSidechain": True})
        self.write("projects/p/parent/subagents/agent-child.jsonl", [child])
        result = self.scan()
        roles = {s["role"]: s for s in result["sessions"]}
        self.assertEqual(roles["subagent"]["parent"], roles["agent"]["id"])
        self.assertNotIn("parent", roles["agent"])
        self.assertEqual((result["identities"]["agentsStarted"], result["identities"]["subagentsStarted"]), (1, 1))

    def test_access_is_classified_without_keeping_arguments(self):
        tools = [
            {"type": "tool_use", "name": "Bash", "id": "t1",
             "input": {"command": "cd PRIVATE_DIR && FOO=1 gh pr list | grep x"}},
            {"type": "tool_use", "name": "mcp__slack__slack_send_message", "id": "t2",
             "input": {"text": "PRIVATE_TEXT"}},
        ]
        # Claude streams one record per content block under one message ID.
        self.write("projects/p/a.jsonl", [
            claude("a", "2026-09-01T00:00:00Z", "m1", content=[tools[0]]),
            claude("a", "2026-09-01T00:00:01Z", "m1", content=[tools[1]]),
            claude("a", "2026-09-01T00:00:02Z", "m2", content=[
                {"type": "tool_use", "name": "Read", "id": "t3", "input": {"file_path": "/PRIVATE"}}]),
        ])
        result = self.scan()
        events = result["sessions"][0]["events"]
        self.assertEqual(events[0]["access"], ["GitHub", "Shell", "Slack"])
        self.assertEqual(events[1]["access"], ["Files"])
        self.assertEqual({k: v["agents"] for k, v in result["identities"]["systems"].items()},
                         {"Files": 1, "GitHub": 1, "Shell": 1, "Slack": 1})
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_codex_tool_calls_count_as_access(self):
        self.write("sessions/a.jsonl", [
            {"type": "session_meta", "timestamp": "2026-09-01T00:00:00Z", "payload": {"id": "c"}},
            {"type": "response_item", "timestamp": "2026-09-01T00:00:01Z", "payload": {
                "type": "function_call", "name": "shell", "id": "f1",
                "arguments": json.dumps({"command": ["bash", "-lc", "git status && aws s3 ls"]})}},
            {"type": "response_item", "timestamp": "2026-09-01T00:00:02Z", "payload": {
                "type": "custom_tool_call", "name": "apply_patch", "id": "f2", "input": "PRIVATE"}},
        ])
        events = self.scan("codex")["sessions"][0]["events"]
        self.assertEqual([e.get("access") for e in events], [["AWS", "Local Git", "Shell"], ["Files"]])

    def test_export_keeps_only_known_access_labels(self):
        data = rewind.demo_data()
        data["sessions"][0]["events"][0]["access"] = ["Shell", "/PRIVATE/path"]
        path = self.root / "identity.html"
        rewind.write_html(data, path)
        exported = json.loads(re.search(
            r'<script id="rewind-data" type="application/json">(.*?)</script>',
            path.read_text(encoding="utf-8"), re.S)[1])
        self.assertNotIn("/PRIVATE/path", path.read_text(encoding="utf-8"))
        first = exported["sessions"][0]["events"][0]
        self.assertEqual(first["access"], ["Shell"])
        children = [s for s in exported["sessions"] if s["role"] == "subagent"]
        ids = {s["id"] for s in exported["sessions"]}
        self.assertTrue(children)
        self.assertTrue(all(s["parent"] in ids for s in children))

    def test_copied_parent_records_are_not_replayed_in_fork(self):
        parent = claude("parent", "2026-09-01T00:00:00Z", "p")
        self.write("projects/p/parent.jsonl", [parent])
        self.write("projects/p/child.jsonl", [
            parent, claude("child", "2026-09-02T00:00:00Z", "c")])
        result = self.scan()
        self.assertEqual([len(s["events"]) for s in result["sessions"]], [1, 1])
        self.assertEqual(result["sessions"][1]["start"], rewind.timestamp("2026-09-02"))

    def test_malformed_records_and_alias_roots(self):
        path = self.write("projects/p/a.jsonl", [claude("a", "2026-09-01T00:00:00Z", "a")])
        with path.open("a") as stream:
            stream.write('\n{"partial')
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        result = rewind.scan([("claude", self.root), ("claude", alias)])
        self.assertEqual(len(result["sessions"]), 1)
        self.assertEqual(result["issues"]["Malformed records skipped"], 1)

    def test_exclusive_until_and_empty_range(self):
        self.write("projects/p/a.jsonl", [claude("a", "2026-09-01T00:00:00Z", "a")])
        result = self.scan(until=rewind.timestamp("2026-09-01"))
        self.assertEqual(result["sessions"], [])
        self.assertEqual(result["start"], 0)

    def test_prompt_index_recovers_old_timing_without_prompt_text_or_usage(self):
        at = rewind.timestamp("2025-12-01") * 1000
        self.write("history.jsonl", [
            {"sessionId": "older", "timestamp": at, "display": "private older prompt"},
            {"sessionId": "older", "timestamp": at + 60000, "display": "another prompt"},
        ])
        self.write("projects/p/newer.jsonl", [
            claude("newer", "2026-09-01T00:00:00Z", "new-message")])
        result = self.scan()
        older = result["sessions"][0]
        self.assertEqual(older["coverage"], "timing-only")
        self.assertEqual(older["start"], at / 1000)
        self.assertEqual(older["end"], at / 1000 + 60)
        self.assertEqual(len(older["events"]), 2)
        self.assertTrue(all(e["kind"] == "activity" and "input" not in e for e in older["events"]))
        self.assertNotIn("private older prompt", json.dumps(result))
        self.assertEqual(result["issues"]["Sessions found only in the history index: timing only"], 1)
        self.assertEqual(len(self.scan(since=rewind.timestamp("2026-01-01"))["sessions"]), 1)

    def test_prompt_index_inside_existing_transcript_does_not_duplicate_session(self):
        self.write("history.jsonl", [
            {"sessionId": "a", "timestamp": rewind.timestamp("2026-09-01") * 1000,
             "display": "private prompt"}])
        self.write("projects/p/a.jsonl", [claude("a", "2026-09-01T00:00:00Z", "a")])
        result = self.scan()
        self.assertEqual(len(result["sessions"]), 1)
        self.assertEqual(len(result["sessions"][0]["events"]), 1)
        self.assertEqual(result["sessions"][0]["coverage"], "transcript")

    def test_usage_transition_starts_after_the_last_week_below_threshold(self):
        old = rewind.timestamp("2026-06-01")
        recent = rewind.timestamp("2026-09-01")
        sessions = [{"start": old, "coverage": "timing-only"},
                    {"start": old + 86400, "coverage": "transcript"},
                    {"start": recent, "coverage": "transcript"},
                    {"start": recent + 86400, "coverage": "transcript"}]
        for s in sessions:
            s["events"] = [{"at": s["start"], "kind": "usage", "model": "example"}]
        floor = rewind.full_usage_from(sessions)
        self.assertIsNotNone(floor)
        self.assertLessEqual(floor, recent)
        self.assertGreater(floor, old + 86400)
        # Nothing missing anywhere means no partial-history warning.
        full = [dict(s, coverage="transcript") for s in sessions]
        self.assertLessEqual(rewind.full_usage_from(full), old)

    def test_usage_transition_requires_strictly_over_90_percent_in_each_week(self):
        at = rewind.timestamp("2026-09-01")

        def week(offset, known, total, missing_kind="timing-only"):
            start = at + offset * rewind.WEEK
            return [
                {"start": start, "coverage": "transcript" if i < known else missing_kind,
                 "events": [{"at": start, "kind": "usage",
                             "model": "example" if i < known else "Unknown model"}]}
                for i in range(total)
            ]

        for known in (89, 90):
            with self.subTest(known=known):
                self.assertIsNone(rewind.full_usage_from(week(0, known, 100)))
        for missing_kind in ("timing-only", "partial", "transcript"):
            with self.subTest(missing_kind=missing_kind):
                self.assertEqual(rewind.full_usage_from(week(0, 91, 100, missing_kind)),
                                 int(at // rewind.WEEK) * rewind.WEEK)

        # A busy good week cannot mask a later week at exactly 90%.
        self.assertIsNone(rewind.full_usage_from(week(0, 100, 100) + week(1, 9, 10)))
        # Stop at the most recent bad week, even when earlier weeks qualify.
        sessions = week(0, 100, 100) + week(1, 9, 10) + week(2, 19, 20)
        floor = rewind.full_usage_from(sessions)
        self.assertEqual(floor, int(at // rewind.WEEK) * rewind.WEEK + 2 * rewind.WEEK)
        self.assertEqual(rewind.usage_coverage(sessions)["status"], "partial")

    def test_coverage_distinguishes_missing_usage_from_recorded_zero(self):
        at = rewind.timestamp("2026-09-01")
        missing = {"start": at, "coverage": "timing-only",
                   "events": [{"at": at, "kind": "activity"}]}
        recorded = {"start": at, "coverage": "transcript",
                    "events": [{"at": at, "kind": "usage", "model": "example", "input": 0, "output": 0}]}
        self.assertEqual(rewind.usage_coverage([])["status"], "empty")
        self.assertEqual(rewind.usage_coverage([missing])["status"], "unavailable")
        self.assertEqual(rewind.usage_coverage([recorded])["status"], "recorded")
        self.assertEqual(rewind.usage_coverage([recorded] * 9 + [missing])["status"], "partial")
        self.assertIsNone(rewind.full_usage_from([recorded] * 9 + [missing]))
        unknown = dict(recorded, events=[dict(recorded["events"][0], model="Unknown model")])
        self.assertEqual(rewind.usage_coverage([unknown])["status"], "partial")
        no_totals = dict(missing, coverage="session-totals")
        self.assertEqual(rewind.usage_coverage([no_totals])["status"], "unavailable")

    def test_missing_assistant_usage_marks_a_session_partial(self):
        row = claude("a", "2026-09-01T00:00:01Z", "missing")
        del row["message"]["usage"]
        self.write("projects/p/a.jsonl", [
            claude("a", "2026-09-01T00:00:00Z", "known"), row])
        data = self.scan()
        self.assertEqual(data["sessions"][0]["coverage"], "partial")
        self.assertEqual(data["usageCoverage"]["status"], "partial")

    def test_cached_export_drops_private_metadata_and_relabels_identities(self):
        data = rewind.demo_data()
        data["recipient"] = "PRIVATE_TOP_LEVEL"
        data["firstMessage"].update(recipient="PRIVATE_RECIPIENT", text="PRIVATE_BODY")
        data["sessions"][0].update(label="PRIVATE_LABEL", home="PRIVATE_HOME", native="PRIVATE_NATIVE")
        data["sessions"][0]["events"][0]["text"] = "PRIVATE_EVENT"
        path = self.root / "cached.html"
        rewind.write_html(data, path)
        html = path.read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE_", html)
        exported = json.loads(re.search(
            r'<script id="rewind-data" type="application/json">(.*?)</script>', html, re.S)[1])
        self.assertEqual(set(exported["firstMessage"]), {"at", "from", "to"})
        self.assertTrue(all(s["id"].startswith("agent-") for s in exported["sessions"]))

    def test_demo_can_omit_first_message(self):
        path = self.root / "demo.html"
        subprocess.run([sys.executable, str(rewind.BASE / "rewind.py"), "--demo",
                        "--omit-first-message", "--output", str(path)], check=True, capture_output=True)
        exported = json.loads(re.search(
            r'<script id="rewind-data" type="application/json">(.*?)</script>', path.read_text(encoding="utf-8"), re.S)[1])
        self.assertNotIn("firstMessage", exported)

    def test_export_is_deterministic_and_cannot_close_script(self):
        first = rewind.demo_data()
        self.assertEqual(first, rewind.demo_data())
        first["links"][0]["text"] = "private message content"
        first["sessions"][0]["events"][0]["model"] = "</script><script>alert(1)</script>"
        p = self.root / "a.html"
        rewind.write_html(first, p)
        text = p.read_text(encoding="utf-8")
        self.assertNotIn("</script><script>alert", text)
        self.assertNotIn("private message content", text)
        self.assertNotIn("/* REWIND_", text)
        self.assertIn("connect-src 'none'", text)
        rewind.write_html(first, self.root / "b.html")
        self.assertEqual(p.read_bytes(), (self.root / "b.html").read_bytes())

    def test_orchestration_tools_count_as_agents_access(self):
        for name in ("Agent", "Task", "SendMessage", "Workflow", "ListAgents", "TaskStop",
                     "TaskOutput", "spawn_agent"):
            with self.subTest(name=name):
                self.assertEqual(rewind.access(name, {}), {"Agents"})
        # Todo and file tools are not delegation.
        self.assertEqual(rewind.access("TaskCreate", {}), set())
        self.write("projects/p/a.jsonl", [
            claude("a", "2026-09-01T00:00:00Z", "m1", content=[
                {"type": "tool_use", "name": "Workflow", "id": "t1", "input": {"script": "PRIVATE"}}])])
        events = self.scan()["sessions"][0]["events"]
        self.assertEqual(events[0]["access"], ["Agents"])
        self.assertNotIn("PRIVATE", json.dumps(events))

    def test_codex_shell_like_tools_map_to_shell(self):
        self.assertEqual(rewind.access("shell_command", {"command": "git status"}), {"Shell", "Local Git"})
        self.assertEqual(rewind.access("exec", {"code": "PRIVATE"}), {"Shell"})
        self.assertEqual(rewind.access("exec_command", {"cmd": "gh pr list"}), {"Shell", "GitHub"})
        self.write("sessions/a.jsonl", [
            {"type": "session_meta", "timestamp": "2026-09-01T00:00:00Z", "payload": {"id": "c"}},
            {"type": "response_item", "timestamp": "2026-09-01T00:00:01Z", "payload": {
                "type": "custom_tool_call", "name": "exec", "id": "f1", "input": "PRIVATE code"}},
            {"type": "response_item", "timestamp": "2026-09-01T00:00:02Z", "payload": {
                "type": "function_call", "name": "shell_command", "id": "f2",
                "arguments": json.dumps({"command": "docker ps", "workdir": "/PRIVATE"})}},
        ])
        result = self.scan("codex")
        self.assertEqual([e.get("access") for e in result["sessions"][0]["events"]],
                         [["Shell"], ["Docker", "Shell"]])
        self.assertNotIn("PRIVATE", json.dumps(result))

    def test_identity_with_subagent_children_gets_agents_access(self):
        self.write("projects/p/parent.jsonl", [
            claude("parent", "2026-09-01T00:00:00Z", "p1"),
            claude("parent", "2026-09-01T00:00:05Z", "p2"),
            claude("parent", "2026-09-01T00:10:00Z", "p3")])
        for i in range(2):
            child = claude("parent", f"2026-09-01T00:00:0{i + 1}Z", f"c{i}")
            child.update({"agentId": f"child{i}", "isSidechain": True})
            self.write(f"projects/p/parent/subagents/agent-child{i}.jsonl", [child])
        result = self.scan()
        parent = next(s for s in result["sessions"] if s["role"] == "agent")
        labelled = [e for e in parent["events"] if "Agents" in e.get("access", [])]
        # Once, at the latest event before the first child appears.
        self.assertEqual([e["at"] for e in labelled], [parent["events"][0]["at"]])
        self.assertEqual({k: v["agents"] for k, v in result["identities"]["systems"].items()},
                         {"Agents": 1})
        self.assertEqual([r["name"] for r in result["identities"]["list"]], ["Your user account"])

    def test_shell_parsing_ignores_quoted_text_and_heredoc_bodies(self):
        cases = {
            'git commit -m "fix; gh pr create"': {"git"},
            "git commit -m 'one\ngh pr create'": {"git"},
            'git commit -m "$(cat <<\'EOF\'\nSay \"hi\"\ngit push\ncurl http://x\nEOF\n)"': {"git", "cat"},
            "cat <<EOF\ngit push\ncurl x\nEOF\ndocker ps": {"cat", "docker"},
            "cat <<-EOF\n\tgh pr list\n\tEOF\nls": {"cat", "ls"},
            "cat <<EOF | grep x\naws s3 ls\nEOF": {"cat", "grep"},
            "echo done # git push": {"echo"},
            'echo "$(git rev-parse HEAD)"': {"echo", "git"},
            "cd PRIVATE && FOO=1 gh pr list | grep x": {"cd", "gh", "grep"},
            "git log 2>&1 | grep gh": {"git", "grep"},
            "for f in a b; do git add $f; done": {"git"},
            "command -v docker": set(),
            "git \\\n  status": {"git"},
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(rewind.programs(command), expected)

    def test_shell_parsing_sees_through_wrappers_and_shell_dash_c(self):
        cases = {
            "sudo -u bob git status": {"git"},
            "sudo --user=bob gh pr list": {"gh"},
            "env -i FOO=1 git status": {"git"},
            "timeout 30 gh pr list": {"gh"},
            "timeout -k 3 30 docker ps": {"docker"},
            "nohup docker run x &": {"docker"},
            "nice -n 10 aws s3 ls": {"aws"},
            "sudo env FOO=1 timeout 5 kubectl get pods": {"kubectl"},
            "/usr/bin/git status": {"git"},
            "ls | xargs -n1 curl": {"ls", "curl"},
            'bash -c "git status && aws s3 ls"': {"git", "aws"},
            "zsh -lc 'gh pr list; curl x'": {"gh", "curl"},
            "sh -ec 'docker ps'": {"docker"},
            "sudo bash -lc \"bash -c 'git push'\"": {"git"},
            "bash script.sh": {"bash"},
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(rewind.programs(command), expected)
        self.assertEqual(rewind.programs(["bash", "-lc", "git status && aws s3 ls"]), {"git", "aws"})
        self.assertEqual(rewind.programs(["sudo", "-u", "bob", "git", "log"]), {"git"})
        self.assertEqual(rewind.programs(None), set())
        # Quoted text in a commit message no longer creates access categories.
        self.assertEqual(
            rewind.access("Bash", {"command": 'git commit -m "fix; gh pr create && curl x"'}),
            {"Shell", "Local Git"})

    def test_mcp_system_matches_whole_tokens_of_server_and_tool_names(self):
        cases = {
            "mcp__x__laws_lookup": "Other tools",
            "mcp__srv__draws_chart": "Other tools",
            "mcp__srv__awsome_tool": "Other tools",
            "mcp__aws__s3_list": "AWS",
            # A named server is matched on its server name only.
            "mcp__srv__aws_s3_list": "Other tools",
            "mcp__claude_ai_Slack__slack_send_message": "Slack",
            "mcp__x1__slack_send_message": "Other tools",
            "mcp__search__google_search": "Other tools",
            "mcp__meet__zoom_join_meeting": "Other tools",
            "mcp__tracker__linear_create_issue": "Other tools",
            "mcp__zoom__list_meetings": "Zoom",
            "mcp__linear__create_issue": "Linear",
            "mcp__0a0a0a0a-1b1b-4c2c-8d3d-0e0e0e0e0e01__batch": "Other connectors",
            "mcp__0a0a0a0a-1b1b-4c2c-8d3d-0e0e0e0e0e02__notion-fetch": "Notion",
            "mcp__claude-in-chrome__navigate": "Browser control",
            "mcp__Claude_in_Chrome__navigate": "Browser control",
            "mcp__Control_Chrome__open_url": "Browser control",
            "mcp__playwright__browser_click": "Other tools",
            "mcp__terraformish__plan": "Other tools",
            "mcp__claude_ai_Google_Drive__search_files": "Google Drive",
            "mcp__claude_ai_Gmail__search_threads": "Gmail",
            "mcp__claude_ai_Google_Calendar__list_events": "Google Calendar",
            "mcp__google_stuff__thing": "Google Workspace",
            "mcp_github_list_prs": "GitHub",
            "mcp__unknown__thing": "Other tools",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(rewind.access(name, {}), {expected})
        # Servers built into the coding app give no access label at all.
        for name in ("mcp__ccd_turn__update_plan", "mcp__ccd_session_mgmt__list_sessions",
                     "mcp__ccd_directory__change_directory", "mcp__ccd_view__show_pane",
                     "mcp__terminal__run_in_terminal", "mcp__visualize__show_widget",
                     "mcp__scheduled-tasks__list_scheduled_tasks", "mcp__Claude_Browser__preview_click"):
            with self.subTest(name=name):
                self.assertEqual(rewind.access(name, {}), set())
                self.assertEqual(rewind.identity_keys(name, {}), set())
        # Whole names only: a name that merely contains an app-internal name is a local tool.
        for name in ("mcp__my_terminal_helper__x", "mcp__ccdx__x", "mcp__browser_claude__x"):
            with self.subTest(name=name):
                self.assertEqual(rewind.access(name, {}), {"Other tools"})

    def test_subagent_parent_comes_from_the_folder_above_subagents(self):
        # Nested folders and rows without a sessionId must not lose the tether.
        self.write("projects/p/parent.jsonl", [claude("parent", "2026-09-01T00:00:00Z", "p")])
        child = claude("parent", "2026-09-01T00:00:01Z", "c")
        child.update({"agentId": "child", "isSidechain": True})
        del child["sessionId"]
        self.write("projects/p/parent/subagents/workflows/run1/agent-child.jsonl", [child])
        roles = {s["role"]: s for s in self.scan()["sessions"]}
        self.assertEqual(roles["subagent"]["parent"], roles["agent"]["id"])

    def test_root_inside_a_folder_named_subagents_is_not_all_subagents(self):
        nested = self.root / "subagents" / "home"
        (nested / "projects/p").mkdir(parents=True)
        (nested / "projects/p/a.jsonl").write_text(
            json.dumps(claude("a", "2026-09-01T00:00:00Z", "m1")), encoding="utf-8")
        data = rewind.scan([("claude", nested)])
        self.assertEqual([s["role"] for s in data["sessions"]], ["agent"])

    def test_message_shared_across_sessions_keeps_the_union_of_access(self):
        read = {"type": "tool_use", "name": "Read", "id": "t1", "input": {}}
        fetch = {"type": "tool_use", "name": "WebFetch", "id": "t2", "input": {}}
        self.write("projects/p/parent.jsonl", [
            claude("parent", "2026-09-01T00:00:00Z", "dup", content=[read])])
        child = claude("parent", "2026-09-01T00:00:00Z", "dup", content=[fetch])
        child.update({"agentId": "child", "isSidechain": True})
        self.write("projects/p/parent/subagents/agent-child.jsonl", [child])
        usage = [e for s in self.scan()["sessions"] for e in s["events"] if e["kind"] == "usage"]
        self.assertEqual(len(usage), 1)
        self.assertLessEqual({"Files", "Web"}, set(usage[0]["access"]))

    def test_dense_demo_has_a_parent_with_hundreds_of_subagents(self):
        data = rewind.demo_data(dense=True)
        children = {}
        for s in data["sessions"]:
            if s.get("role") == "subagent":
                children.setdefault(s["parent"], []).append(s)
        sizes = sorted((len(v) for v in children.values()), reverse=True)
        self.assertGreaterEqual(sizes[0], 300)
        self.assertGreaterEqual(sum(size >= 20 for size in sizes), 4)
        ids = {s["id"] for s in data["sessions"]}
        self.assertTrue(all(parent in ids for parent in children))
        # The default demo is unchanged and deterministic, and dense is also stable.
        self.assertEqual(rewind.demo_data(), rewind.demo_data())
        self.assertEqual(rewind.demo_data(dense=True), rewind.demo_data(dense=True))
        self.assertLess(len(rewind.demo_data()["sessions"]), 100)

    def test_exported_model_names_must_look_like_a_model_id(self):
        # Free text in a model field never leaves the scanner.
        for good in ("claude-opus-4-5-20251101", "gpt-5-codex", "us.anthropic.claude-sonnet-4-6",
                     "claude-opus-4-5@20251101", "claude-opus-4.6:thinking:max", "x" * 64,
                     "anthropic/claude-opus-4.6", "@cf/openai/gpt-oss-20b", "anthropic/claude-opus-4.6:thinking:max"):
            with self.subTest(model=good):
                self.assertEqual(rewind.export_model(good), good)
        for bad in ("Claude Opus", "see /Users/me/secret.txt", "x" * 65, "", None, 7, "model\nname",
                    "<script>", "a b", "/Users/x/model", "~/m", "a/b/c/d", "..\\x", "../x", "a//b", "Users/me/m",
                    "x/home/m", "/model", "a\\b",  # paths and free text
                    "me@corp.com", "first.last@sub.example.io", "me@corp.com/model", "x@example.org:1"):  # addresses
            with self.subTest(model=bad):
                self.assertEqual(rewind.export_model(bad), "Unknown model")
        data = rewind.demo_data()
        data["sessions"][0]["events"][0]["model"] = "PRIVATE prompt text in a model field"
        data["sessions"][0]["events"][1]["model"] = "claude-opus-4-5"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "out.html"
            rewind.write_html(data, path)
            text = path.read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE prompt text", text)
        exported = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>', text, re.S)[1])
        models = {e.get("model") for s in exported["sessions"] for e in s["events"]}
        self.assertIn("claude-opus-4-5", models)
        self.assertTrue(all(m is None or rewind.MODEL_NAME.match(m) or m == "Unknown model" for m in models), models)

    def test_persona_photos_are_embedded_once_each_as_webp_data(self):
        """One WebP per persona in assets/personas, embedded as data (img-src data:
        only, nothing loaded), named exactly as web/profile.js maps the persona ids."""
        path = self.root / "photos.html"
        rewind.write_html(rewind.demo_data(), path)
        html = path.read_text(encoding="utf-8")
        photos = json.loads(re.search(
            r'<script id="persona-photos" type="application/json">(.*?)</script>', html, re.S)[1])
        profile = (rewind.BASE / "web/profile.js").read_text(encoding="utf-8")
        mapped = dict(re.findall(r'"?([\w-]+)"?:"([\w-]+)"', re.search(r"const photos = \{(.*?)\};", profile, re.S)[1]))
        self.assertEqual(sorted(mapped), sorted(rewind.PERSONAS))
        self.assertEqual(sorted(mapped.values()), sorted(rewind.PERSONA_PHOTOS))
        self.assertEqual(sorted(photos), sorted(rewind.PERSONA_PHOTOS))
        for name, url in photos.items():
            self.assertTrue(url.startswith("data:image/webp;base64,"), name)
            raw = base64.b64decode(url.split(",", 1)[1])
            self.assertEqual(raw[:4] + raw[8:12], b"RIFFWEBP", name)
            self.assertEqual(raw, (rewind.BASE / "assets/personas" / f"{name}.webp").read_bytes())
        # The page still loads nothing: the CSP is unchanged and no photo is a URL.
        self.assertIn("img-src data:;", html)
        self.assertNotIn("/* REWIND_PHOTOS */", html)

    def test_photo_names_agree_and_a_missing_photo_is_left_out(self):
        """scripts/persona_photos.py, rewind.py and web/profile.js name the
        same eight photos; a missing file is left out of the page, never a broken URL."""
        sys.path.insert(0, str(rewind.BASE / "scripts"))
        try:
            import persona_photos
        finally:
            sys.path.pop(0)
        profile = (rewind.BASE / "web/profile.js").read_text(encoding="utf-8")
        mapped = re.findall(r':"([\w-]+)"', re.search(r"const photos = \{(.*?)\};", profile, re.S)[1])
        self.assertEqual(tuple(persona_photos.NAMES), rewind.PERSONA_PHOTOS)
        self.assertEqual(sorted(mapped), sorted(rewind.PERSONA_PHOTOS))
        (self.root / "assets/personas").mkdir(parents=True)
        source = rewind.BASE / "assets/personas/moon.webp"
        (self.root / "assets/personas/moon.webp").write_bytes(source.read_bytes())
        with patch.object(rewind, "BASE", self.root):
            photos = json.loads(rewind.persona_photos())
        self.assertEqual(list(photos), ["moon"])

    def test_the_span_word_is_always_year(self):
        """No "week" or "month" span word in the template or the built page;
        coverage wording such as "each week shown" or "4 weeks" is fine."""
        path = self.root / "span.html"
        rewind.write_html(rewind.demo_data(), path)
        for text in ((rewind.BASE / "web/index.html").read_text(encoding="utf-8"), path.read_text(encoding="utf-8")):
            self.assertIsNone(re.search(r"[Yy]our (week|month)\b", text))
        replay = (rewind.BASE / "web/replay.js").read_text(encoding="utf-8")
        self.assertIn('const span="year";', replay)

    def test_demo_persona_is_validated_and_exported_only_for_demos(self):
        def exported(data, **kwargs):
            path = self.root / "persona.html"
            rewind.write_html(data, path, **kwargs)
            return json.loads(re.search(
                r'<script id="rewind-data" type="application/json">(.*?)</script>',
                path.read_text(encoding="utf-8"), re.S)[1])
        # The design's eight personas; Pilot, Station and Cadet are gone.
        self.assertEqual(rewind.PERSONAS, (
            "conductor", "switchboard", "prism", "night-owl", "supernova", "pulsar",
            "loyalist", "original"))
        for retired in ("pilot", "sculptor", "pathfinder"):
            with self.assertRaises(ValueError):
                rewind.demo_data(retired)
        self.assertNotIn("demoPersona", exported(rewind.demo_data()))
        for persona in rewind.PERSONAS:
            self.assertEqual(exported(rewind.demo_data(persona))["demoPersona"], persona)
        with self.assertRaises(ValueError):
            rewind.demo_data("not-a-persona")
        # Real histories ignore the field, even from a tampered cache.
        real = rewind.demo_data("prism")
        real["demo"] = False
        self.assertNotIn("demoPersona", exported(real))
        bad = rewind.demo_data()
        bad["demoPersona"] = "</script>"
        self.assertNotIn("demoPersona", exported(bad))

    def test_demo_flags_work_from_the_command_line(self):
        script = str(rewind.BASE / "rewind.py")
        path = self.root / "flags.html"
        subprocess.run([sys.executable, script, "--demo", "--demo-persona", "night-owl",
                        "--demo-dense", "--output", str(path)], check=True, capture_output=True)
        exported = json.loads(re.search(
            r'<script id="rewind-data" type="application/json">(.*?)</script>',
            path.read_text(encoding="utf-8"), re.S)[1])
        self.assertEqual(exported["demoPersona"], "night-owl")
        self.assertGreater(exported["identities"]["subagentsStarted"], 300)
        for args in (["--demo-persona", "night-owl"], ["--demo-dense"],
                     ["--demo", "--demo-persona", "nobody"]):
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, script, *args, "--output", str(path)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)

    def export(self, data, name="export.html"):
        path = self.root / name
        rewind.write_html(data, path)
        text = path.read_text(encoding="utf-8")
        return json.loads(re.search(
            r'<script id="rewind-data" type="application/json">(.*?)</script>', text, re.S)[1]), text

    def test_channels_for_each_kind_of_access(self):
        channels = rewind.access_channels
        self.assertEqual(channels("mcp__claude_ai_Slack__slack_send_message", {}),
                         {"Slack": "connector"})
        self.assertEqual(channels("mcp__unknown_server__do_thing", {}), {"Other tools": "local"})
        self.assertEqual(channels("mcp__0a0a0a0a-1b1b-4c2c-8d3d-0e0e0e0e0e01__do_thing", {}),
                         {"Other connectors": "connector"})
        self.assertEqual(channels("mcp__claude-in-chrome__navigate", {}), {"Browser control": "connector"})
        self.assertEqual(channels("mcp_playwright_click", {}), {"Other tools": "local"})
        self.assertEqual(channels("mcp__ccd_turn__update_plan", {}), {})
        self.assertEqual(channels("Bash", {"command": "gh pr list && git status | aws s3 ls"}),
                         {"Shell": "local", "GitHub": "cli", "Local Git": "cli", "AWS": "cli"})
        self.assertEqual(channels("Bash", {"command": "kubectl get pods; docker ps; snowsql -q x"}),
                         {"Shell": "local", "Kubernetes": "cli", "Docker": "cli", "Snowflake": "cli"})
        self.assertEqual(channels("Bash", {"command": "ssh host && psql -c x"}),
                         {"Shell": "local", "Remote hosts": "cli", "Databases": "cli"})
        # curl run from a shell is a command-line tool, not a web fetch tool.
        self.assertEqual(channels("Bash", {"command": "curl https://example.com"}),
                         {"Shell": "local", "Web": "cli"})
        self.assertEqual(channels("Bash", {"command": "ls -la"}), {"Shell": "local"})
        self.assertEqual(channels("shell_command", {"command": "git log"}),
                         {"Shell": "local", "Local Git": "cli"})
        self.assertEqual(channels("shell_command", {"command": "git push origin main"}),
                         {"Shell": "local", "Git remotes": "cli"})
        for tool in ("Read", "Edit", "Grep", "apply_patch"):
            self.assertEqual(channels(tool, {}), {"Files": "local"})
        for tool in ("WebFetch", "WebSearch"):
            self.assertEqual(channels(tool, {}), {"Web": "web"})
        for tool in ("Agent", "Task", "SendMessage", "spawn_agent"):
            self.assertEqual(channels(tool, {}), {"Agents": "local"})
        self.assertEqual(channels("TodoWrite", {}), {})
        self.assertEqual(channels(None, {}), {})
        self.assertEqual(set(rewind.CHANNELS), {"connector", "cli", "web", "local"})

    def test_channel_choice_when_one_event_reaches_a_label_several_ways(self):
        # A connector is the most specific, then a command-line tool, then web, then local.
        self.assertEqual(rewind.merge_via({"GitHub": "cli"}, {"GitHub": "connector"}),
                         {"GitHub": "connector"})
        self.assertEqual(rewind.merge_via({"GitHub": "connector"}, {"GitHub": "cli"}),
                         {"GitHub": "connector"})
        self.assertEqual(rewind.merge_via({"Web": "web"}, {"Web": "cli"}), {"Web": "cli"})
        self.assertEqual(rewind.merge_via({"Agents": "local"}, {"Slack": "connector"}),
                         {"Agents": "local", "Slack": "connector"})
        self.write("projects/p/a.jsonl", [
            claude("a", "2026-09-01T00:00:00Z", "m1", content=[
                {"type": "tool_use", "name": "mcp__github__create_issue", "id": "t1", "input": {}},
                {"type": "tool_use", "name": "Bash", "id": "t2",
                 "input": {"command": "gh issue list"}},
                {"type": "tool_use", "name": "WebFetch", "id": "t3", "input": {}},
                {"type": "tool_use", "name": "Bash", "id": "t4",
                 "input": {"command": "curl https://example.com"}}])])
        event = self.scan()["sessions"][0]["events"][0]
        self.assertEqual(event["access"], ["GitHub", "Shell", "Web"])
        self.assertEqual(event["via"], {"GitHub": "connector", "Shell": "local", "Web": "cli"})

    def test_scan_records_via_next_to_access_without_command_text(self):
        self.write("projects/p/a.jsonl", [
            claude("a", "2026-09-01T00:00:00Z", "m1", content=[
                {"type": "tool_use", "name": "Bash", "id": "t1",
                 "input": {"command": "cd PRIVATE_DIR && gh pr list --repo PRIVATE/repo"}}]),
            claude("a", "2026-09-01T00:00:01Z", "m1", content=[
                {"type": "tool_use", "name": "mcp__slack__slack_send_message", "id": "t2",
                 "input": {"text": "PRIVATE_TEXT"}}]),
            claude("a", "2026-09-01T00:00:02Z", "m2", content=[
                {"type": "tool_use", "name": "WebSearch", "id": "t3", "input": {"query": "PRIVATE"}}]),
        ])
        events = self.scan()["sessions"][0]["events"]
        # The two streamed records of m1 are one event with both channels.
        self.assertEqual(events[0]["via"],
                         {"GitHub": "cli", "Shell": "local", "Slack": "connector"})
        self.assertEqual(events[1]["via"], {"Web": "web"})
        for event in events:
            self.assertEqual(set(event["via"]), set(event["access"]))
        self.assertNotIn("PRIVATE", json.dumps(self.scan()))

    def test_codex_and_pi_record_channels(self):
        self.write("sessions/a.jsonl", [
            {"type": "session_meta", "timestamp": "2026-09-01T00:00:00Z", "payload": {"id": "c"}},
            {"type": "response_item", "timestamp": "2026-09-01T00:00:01Z", "payload": {
                "type": "function_call", "name": "shell", "id": "f1",
                "arguments": json.dumps({"command": ["bash", "-lc", "git status && aws s3 ls"]})}},
            {"type": "response_item", "timestamp": "2026-09-01T00:00:02Z", "payload": {
                "type": "custom_tool_call", "name": "apply_patch", "id": "f2", "input": "PRIVATE"}},
        ])
        events = self.scan("codex")["sessions"][0]["events"]
        self.assertEqual(events[0]["via"], {"AWS": "cli", "Local Git": "cli", "Shell": "local"})
        self.assertEqual(events[1]["via"], {"Files": "local"})

    def test_agents_label_from_children_is_local(self):
        self.write("projects/p/parent.jsonl", [claude("parent", "2026-09-01T00:00:00Z", "p1")])
        child = claude("parent", "2026-09-01T00:00:01Z", "c")
        child.update({"agentId": "child", "isSidechain": True})
        self.write("projects/p/parent/subagents/agent-child.jsonl", [child])
        parent = next(s for s in self.scan()["sessions"] if s["role"] == "agent")
        self.assertEqual(parent["events"][0]["via"], {"Agents": "local"})

    def test_shared_message_unions_channels_and_keeps_the_most_specific(self):
        read = {"type": "tool_use", "name": "Read", "id": "t1", "input": {}}
        fetch = {"type": "tool_use", "name": "Bash", "id": "t2", "input": {"command": "curl x"}}
        self.write("projects/p/parent.jsonl", [
            claude("parent", "2026-09-01T00:00:00Z", "dup", content=[read])])
        child = claude("parent", "2026-09-01T00:00:00Z", "dup", content=[fetch])
        child.update({"agentId": "child", "isSidechain": True})
        self.write("projects/p/parent/subagents/agent-child.jsonl", [child])
        usage = [e for s in self.scan()["sessions"] for e in s["events"] if e["kind"] == "usage"]
        self.assertEqual(len(usage), 1)
        self.assertEqual(usage[0]["via"].get("Files"), "local")
        self.assertEqual(usage[0]["via"].get("Web"), "cli")

    def test_access_of_started_sessions_is_not_a_flag_on_sessions(self):
        # A parent with a child that used access, a quiet agent, and a quiet child.
        self.write("projects/p/parent.jsonl", [
            claude("parent", "2026-09-01T00:00:00Z", "p1", content=[
                {"type": "tool_use", "name": "Read", "id": "t1", "input": {}}])])
        busy = claude("parent", "2026-09-01T00:00:01Z", "c1", content=[
            {"type": "tool_use", "name": "Bash", "id": "t2", "input": {"command": "ls"}}])
        busy.update({"agentId": "busy", "isSidechain": True})
        self.write("projects/p/parent/subagents/agent-busy.jsonl", [busy])
        quiet_child = claude("parent", "2026-09-01T00:00:02Z", "c2")
        quiet_child.update({"agentId": "kid", "isSidechain": True})
        self.write("projects/p/parent/subagents/agent-kid.jsonl", [quiet_child])
        self.write("projects/p/quiet.jsonl", [claude("quiet", "2026-09-01T00:00:03Z", "q1")])
        result = self.scan()
        self.assertTrue(all("identity" not in s for s in result["sessions"]))
        ids = result["identities"]
        self.assertEqual((ids["agentsStarted"], ids["subagentsStarted"]), (2, 2))
        # Two acting agents (one parent, one sub-agent) share one identity: the user account.
        self.assertEqual(ids["list"], [{"id": 1, "name": "Your user account", "kind": "account",
                                        "agents": 2, "usedBy": 2}])
        self.assertEqual(ids["count"], 1)
        for key in ("childIdentities", "totalIdentities", "identities", "access", "agents", "subagents"):
            self.assertNotIn(key, ids)

    def test_sessions_without_access_use_no_identity(self):
        data = rewind.demo_data()
        quiet = data["sessions"][0]
        quiet["events"] = [{"at": quiet["start"], "kind": "activity", "model": "Unknown model",
                            "source": "history-index"}]
        summary = rewind.identity_summary([quiet])
        self.assertEqual((summary["count"], summary["list"]), (0, []))
        self.assertEqual(summary["agentsStarted"], 1)

    def tool_event(self, *names, command=None):
        """Scan one assistant record with the given tool calls; return the identity list."""
        content = []
        for i, name in enumerate(names):
            args = {"command": command} if command and name == "Bash" else {}
            content.append({"type": "tool_use", "name": name, "id": f"t{i}", "input": args})
        self.write("projects/p/a.jsonl", [claude("a", "2026-09-01T00:00:00Z", "m1", content=content)])
        return {(r["name"], r["kind"]) for r in self.scan()["identities"]["list"]}

    def test_each_channel_maps_to_its_credential(self):
        account = ("Your user account", "account")
        git = ("Git credentials", "cli")
        ssh = ("SSH keys", "cli")
        self.assertEqual(self.tool_event("Read"), {account})
        self.assertEqual(self.tool_event("Agent"), {account})
        self.assertEqual(self.tool_event("Bash", command="ls"), {account})
        self.assertEqual(self.tool_event("Bash", command="docker ps"), {account})
        self.assertEqual(self.tool_event("Bash", command="git status"), {account})
        self.assertEqual(self.tool_event("Bash", command="git push origin main"), {account, git})
        self.assertEqual(self.tool_event("Bash", command="gh pr list"),
                         {account, ("GitHub CLI token", "cli")})
        self.assertEqual(self.tool_event("Bash", command="ssh host true; scp a b:c; rsync a b:c"),
                         {account, ssh})
        self.assertEqual(self.tool_event("Bash", command="aws s3 ls && gcloud auth list && az login"),
                         {account, ("AWS credentials", "cli"), ("Google Cloud credentials", "cli"),
                          ("Azure credentials", "cli")})
        self.assertEqual(self.tool_event("Bash", command="kubectl get pods; helm install x y; terraform plan"),
                         {account, ("Kubernetes credentials", "cli"), ("Terraform credentials", "cli")})
        self.assertEqual(self.tool_event("Bash", command="snowsql -q x"),
                         {account, ("Snowflake credentials", "cli")})
        # Databases are tools, not identities.
        self.assertEqual(self.tool_event("Bash", command="psql x; mysql x; sqlite3 x"), {account})
        self.assertEqual(self.tool_event("mcp__claude_ai_Slack__slack_send_message"),
                         {("Slack connector", "connector")})

    def test_git_only_counts_when_it_reaches_a_remote(self):
        git = lambda command: rewind.identity_keys("Bash", {"command": command}) - {"account"}
        for command in ("git status", "git commit -m x", "git diff HEAD", "git log --oneline",
                        "git -C /somewhere status", "git -c core.pager=cat log", "git remote -v",
                        "git remote add origin x", "git commit -m 'git push'", "git", "git checkout -b x",
                        "git --no-pager branch"):
            with self.subTest(command=command):
                self.assertEqual(git(command), set())
                self.assertIn("Local Git", rewind.access("Bash", {"command": command}))
        # Only git push makes Git remotes a counted system and a
        # Git login. Clone, fetch, pull, ls-remote and remote update are Local Git.
        for command in ("git push", "git -C /somewhere push", "sudo -u bob git push", "cd x && git push",
                        "bash -lc 'git push origin main'"):
            with self.subTest(command=command):
                self.assertEqual(git(command), {"cli:git"})
                self.assertIn("Git remotes", rewind.access("Bash", {"command": command}))
                self.assertNotIn("Local Git", rewind.access("Bash", {"command": command}))
        self.assertEqual(git("git fetch && git push"), {"cli:git"})
        self.assertEqual(rewind.access("Bash", {"command": "git fetch && git push"}), {"Shell", "Local Git", "Git remotes"})
        for command in ("git pull --rebase", "git fetch --all", "git clone x y",
                        "git ls-remote x", "git remote update", "git remote -v update",
                        "git -c a=b --no-pager fetch", "bash -lc 'git pull'", "git commit -m 'git push'"):
            with self.subTest(command=command):
                self.assertEqual(git(command), set())
                self.assertIn("Local Git", rewind.access("Bash", {"command": command}))
                self.assertNotIn("Git remotes", rewind.access("Bash", {"command": command}))
        # Not a counted system either.
        self.assertEqual(rewind.access("Bash", {"command": "git clone x y"}) & rewind.SYSTEM_LABELS, set())

    def test_terraform_helm_rsync_and_ssh_rules(self):
        keys = lambda command: rewind.identity_keys("Bash", {"command": command}) - {"account"}
        for command in ("terraform fmt", "terraform validate", "terraform", "terraform -chdir=x output",
                        "helm list", "helm template x y", "helm lint x", "helm -n ns status x",
                        "rsync -av a b", "rsync -av ./a:b /c", "rsync -av C:/data D:/backup", "rsync rsync://host/mod/x y", "psql x",
                        "mysql x", "curl https://x.example", "docker ps"):
            with self.subTest(command=command):
                self.assertEqual(keys(command), set())
        cases = {"terraform init": "cli:terraform", "terraform -chdir=x plan": "cli:terraform",
                 "terraform apply -auto-approve": "cli:terraform", "terraform import a b": "cli:terraform",
                 "helm install x y": "cli:kubectl", "helm upgrade x y": "cli:kubectl",
                 "helm -n ns pull x": "cli:kubectl", "helm push x y": "cli:kubectl",
                 "rsync -av a host:b": "cli:ssh", "rsync -av a user@host:/b": "cli:ssh",
                 "rsync -e ssh a b": "cli:ssh", "rsync -avze ssh a b": "cli:ssh",
                 "rsync --rsh='ssh -p 22' a b": "cli:ssh", "ssh host": "cli:ssh", "scp a b": "cli:ssh",
                 "kubectl get pods": "cli:kubectl", "gh pr list": "cli:gh", "aws s3 ls": "cli:aws",
                 "gsutil ls": "cli:gcloud", "az login": "cli:az", "snowsql -q x": "cli:snowsql"}
        for command, key in cases.items():
            with self.subTest(command=command):
                self.assertEqual(keys(command), {key})
        # Labels follow the same rule, and a local rsync is no remote host.
        self.assertEqual(rewind.access("Bash", {"command": "rsync -av a b"}), {"Shell"})
        self.assertEqual(rewind.access("Bash", {"command": "rsync -av a host:b"}), {"Shell", "Remote hosts"})
        self.assertEqual(rewind.access("Bash", {"command": "terraform fmt"}), {"Shell"})
        self.assertEqual(rewind.access("Bash", {"command": "terraform plan"}), {"Shell", "Terraform"})
        self.assertEqual(rewind.access("Bash", {"command": "helm list"}), {"Shell"})
        self.assertEqual(rewind.access("Bash", {"command": "helm install a b"}), {"Shell", "Kubernetes"})
        self.assertEqual(rewind.access("Bash", {"command": "psql x"}), {"Shell", "Databases"})

    def test_no_argument_text_is_stored_for_credential_commands(self):
        secret = "PRIVATE_HOST_9f8e"
        self.write("projects/p/a.jsonl", [claude("a", "2026-09-01T00:00:00Z", "m1", content=[
            {"type": "tool_use", "name": "Bash", "id": "t1", "input": {"command": f"git push {secret} main"}},
            {"type": "tool_use", "name": "Bash", "id": "t2", "input": {"command": f"rsync -av a {secret}:/x"}},
            {"type": "tool_use", "name": "Bash", "id": "t3", "input": {"command": f"ssh {secret}"}}])])
        data = self.scan()
        exported, text = self.export(data)
        self.assertNotIn(secret, text)
        self.assertNotIn(secret, json.dumps(data))
        self.assertEqual({r["name"] for r in exported["identities"]["list"]},
                         {"Your user account", "Git credentials", "SSH keys"})

    def test_app_internal_servers_are_neither_identities_nor_access(self):
        app = ["mcp__ccd_turn__update_plan", "mcp__ccd_session__start_session",
               "mcp__ccd_session_mgmt__list_sessions", "mcp__ccd_directory__request_directory",
               "mcp__ccd_view__show_pane", "mcp__terminal__run_in_terminal",
               "mcp__visualize__show_widget", "mcp__scheduled-tasks__create_scheduled_task",
               "mcp__Claude_Browser__preview_click"]
        self.assertEqual(self.tool_event(*app), set())
        self.write("projects/p/a.jsonl", self.mcp_session("a", *app))
        ids = self.scan()["identities"]
        self.assertEqual((ids["count"], ids["list"], ids["systems"], ids["systemCount"]), (0, [], {}, 0))
        self.assertEqual(ids["agentsStarted"], 1)

    def test_no_browser_is_an_identity(self):
        # Driving your browser is the system "Browser control", not a login.
        for name in ("mcp__claude-in-chrome__navigate", "mcp__Claude_in_Chrome__tabs_context_mcp",
                     "mcp__Control_Chrome__open_url"):
            with self.subTest(name=name):
                self.assertEqual(self.tool_event(name), set())
                self.assertEqual(rewind.identity_keys(name, {}), set())
                self.assertEqual(rewind.mcp_system(name), "Browser control")
        # The app's own preview browser and playwright are not signed in as you.
        for name in ("mcp__Claude_Browser__preview_click", "mcp__playwright__browser_click",
                     "mcp_playwright_click", "mcp__browserbase__navigate", "mcp__chrome_devtools__click"):
            with self.subTest(name=name):
                self.assertEqual(self.tool_event(name), set())
                self.assertNotIn("browser", rewind.identity_keys(name, {}))

    def test_named_servers_are_local_tools_unless_the_server_name_is_a_system(self):
        self.assertEqual(self.tool_event("mcp__localthing__do_it"), set())
        # Tool names of a named server are free text, never a login.
        for name in ("mcp__localthing__github_open", "mcp__search__google_search",
                     "mcp__meet__zoom_join_meeting", "mcp__tracker__linear_create_issue"):
            with self.subTest(name=name):
                self.assertEqual(self.tool_event(name), set())
                self.assertEqual(rewind.identity_keys(name, {}), set())
                self.assertEqual(rewind.mcp_system(name), "Other tools")
        self.assertEqual(self.tool_event("mcp__github__open"), {("GitHub connector", "connector")})
        self.assertEqual(self.tool_event("mcp__zoom__list_meetings"), {("Zoom connector", "connector")})
        self.assertEqual(self.tool_event("mcp__claude_ai_Slack__slack_search"), {("Slack connector", "connector")})
        self.write("projects/p/a.jsonl", self.mcp_session("a", "mcp__localthing__do_it"))
        ids = self.scan()["identities"]
        self.assertEqual((ids["count"], list(ids["systems"]), ids["systemCount"]), (0, ["Other tools"], 0))

    def test_public_web_is_not_an_identity(self):
        self.assertEqual(self.tool_event("WebFetch", "WebSearch"), set())
        # curl runs in the shell, so only the user account is an identity; Web stays a system.
        self.write("projects/p/a.jsonl", [claude("a", "2026-09-01T00:00:00Z", "m1", content=[
            {"type": "tool_use", "name": "Bash", "id": "t", "input": {"command": "curl https://x.example"}},
            {"type": "tool_use", "name": "WebFetch", "id": "w", "input": {}}])])
        ids = self.scan()["identities"]
        self.assertEqual([r["name"] for r in ids["list"]], ["Your user account"])
        self.assertIn("Web", ids["systems"])
        for row in rewind.identity_list([{"id": "a", "events": [
                {"at": 1, "kind": "activity", "model": "m", "access": ["Web"], "via": {"Web": "web"}}]}]):
            self.fail("Web alone must not create an identity: " + row["name"])

    def mcp_session(self, session, *names):
        return [claude(session, f"2026-09-01T00:00:0{i}Z", f"{session}{i}", content=[
            {"type": "tool_use", "name": name, "id": f"{session}t{i}", "input": {}}])
            for i, name in enumerate(names)]

    def test_each_connector_server_counts_separately_and_unnamed_ones_are_numbered(self):
        self.write("projects/p/a.jsonl", self.mcp_session(
            "a", f"mcp__{U1}__list_things", "mcp__claude_ai_Slack__slack_search",
            f"mcp__{U2}__fetch_row", "mcp__claude_ai_Slack__slack_send_message"))
        self.write("projects/p/b.jsonl", self.mcp_session("b", f"mcp__{U1}__other_tool"))
        ids = self.scan()["identities"]
        rows = {r["name"]: r for r in ids["list"]}
        # Unnamed connectors are still separate logins, so each one is a row; they share a name.
        self.assertEqual([r["name"] for r in ids["list"]].count(rewind.UNNAMED_CONNECTOR), 2)
        self.assertEqual(set(rows), {"Slack connector", rewind.UNNAMED_CONNECTOR})
        self.assertTrue(all(r["kind"] == "connector" for r in rows.values()))
        self.assertEqual(ids["count"], 3)
        self.assertEqual([(r["named"], r["agents"]) for r in ids["list"]],
                         [(False, 2), (False, 1), (True, 1)])
        self.assertEqual(ids["unnamedConnectors"], {"count": 2, "usedBy": 2})
        self.assertEqual([r["agents"] for r in ids["list"]], sorted(
            (r["agents"] for r in ids["list"]), reverse=True))

    def test_server_named_by_one_tool_and_two_servers_with_one_name(self):
        self.write("projects/p/a.jsonl", self.mcp_session(
            "a", f"mcp__{U1}__github_create_issue", f"mcp__{U1}__list_things",
            "mcp__claude_ai_Slack__slack_search", "mcp__other_slack__slack_search"))
        names = sorted(r["name"] for r in self.scan()["identities"]["list"])
        self.assertEqual(names, ["GitHub connector", "Slack connector", "Slack connector 2"])
        # A server whose tool names point at two systems stays unnamed.
        self.write("projects/p/a.jsonl", self.mcp_session(
            "a", f"mcp__{U2}__github_x", f"mcp__{U2}__slack_x"))
        self.assertEqual([r["name"] for r in self.scan()["identities"]["list"]], [rewind.UNNAMED_CONNECTOR])

    def names_for(self, **servers):
        """Scan one session per invented server; {label: [tool names]} -> identity names."""
        calls = [f"mcp__{uuid}__{tool}" for uuid, tools in servers.items() for tool in tools]
        self.write("projects/p/a.jsonl", self.mcp_session("a", *calls))
        return [r["name"] for r in self.scan()["identities"]["list"]]

    def test_uuid_connectors_are_named_from_distinctive_tool_names(self):
        cases = {
            ("search_threads",): "Gmail connector",                  # one strong tool is enough
            ("create_draft", "label_message"): "Gmail connector",    # two moderate tools
            ("suggest_time",): "Google Calendar connector",
            ("suggest_time", "list_events"): "Google Calendar connector",
            ("list_recent_files", "read_file_content", "get_file_metadata"): "Google Drive connector",
            ("search_files", "copy_file", "share_file"): "Google Drive connector",
            ("search_tasks", "create_tasks", "update_tasks"): "Asana connector",
            ("get_metadata", "get_screenshot", "get_libraries"): "Figma connector",
            ("list_cycles", "list_teams"): "Linear connector",
            ("get_spreadsheet",): "Google Sheets connector",
            ("get_values", "append_values"): "Google Sheets connector",
            ("read_doc", "update_doc"): "Google Docs connector",
            ("read_slide_page",): "Google Slides connector",
            ("recordings_list",): "Zoom connector",
            ("get_my_tasks",): "Asana connector",
            ("use_figma",): "Figma connector",
            ("Commons_getCompanyInfo",): "HiBob connector",
            ("time-off_getTimeoffRequests",): "HiBob connector",
            ("performanceReviews_getMyReviews",): "HiBob connector",
            ("searchJiraIssuesUsingJql",): "Jira connector",
            ("getConfluencePage",): "Confluence connector",
            ("searchJiraIssuesUsingJql", "getConfluencePage"): "Atlassian connector",
            ("save_issue",): "Linear connector",
            ("soql_query",): "Salesforce connector",
            ("search_crm_objects",): "HubSpot connector",
            ("slack_search", "batch"): "Slack connector",            # token naming still works
        }
        for tools, expected in cases.items():
            with self.subTest(tools=tools):
                self.assertEqual(self.names_for(**{U1: tools}), [expected])

    def test_uuid_connectors_with_weak_or_mixed_tool_names_stay_unnamed(self):
        unnamed = [rewind.UNNAMED_CONNECTOR]
        cases = {
            ("create_draft",),                      # one moderate tool is not enough
            ("list_events", "create_draft"),        # one moderate tool for each of two products
            ("search_threads", "list_recent_files"),  # two products: a Gmail and a Drive tool
            ("search_threads", "list_events"),      # a strong hit and a moderate hit of another product
            ("get_my_tasks", "use_figma"),
            ("create_draft", "create_draft"),       # the same moderate tool twice
            ("do_a_thing", "other_thing", "get_all_the_things"),   # invented names
            ("search_threads_extra", "my_get_my_tasks", "xcommons_x"),   # whole name only
            ("slack_search", "search_threads"),     # a token for Slack and a Gmail tool
            # Generic names other products share are not enough on their own.
            ("get_issue", "list_issues"),           # any issue tracker (GitHub too)
            ("read_file_content", "search_files"),  # OneDrive, Box or Dropbox could expose these
            ("get_file_permissions",),
            ("list_events", "get_event", "create_event", "respond_to_event"),   # Outlook-like
            ("list_calendars",),
            ("search_tasks", "create_tasks"),       # Todoist, ClickUp or Monday could match
            ("get_metadata", "get_screenshot"),
        }
        for tools in cases:
            with self.subTest(tools=tools):
                self.assertEqual(self.names_for(**{U1: tools}), unnamed)

    def test_connector_names_are_per_login_and_separate_products_stay_separate(self):
        names = self.names_for(**{U1: ("search_threads",), U2: ("list_recent_files", "read_file_content",
                                                                "get_file_metadata"),
                                  "5b2d0f77-3333-4444-8555-0f0f0f0f0f03": ("get_thread", "list_drafts"),
                                  "6c3e1a88-4444-4555-8666-1a1a1a1a1a04": ("get_values",)})
        self.assertEqual(sorted(names), ["Gmail connector", "Gmail connector 2",
                                         "Google Drive connector", rewind.UNNAMED_CONNECTOR])
        # A Google server named after the whole suite takes the one specific product.
        self.write("projects/p/a.jsonl", self.mcp_session("a", "mcp__claude_ai_Google_Drive__x"))
        self.assertEqual([r["name"] for r in self.scan()["identities"]["list"]], ["Google Drive connector"])

    def test_connector_calls_show_by_product_in_what_agents_accessed(self):
        # Calls recorded before the connector could be named are labelled by its product afterwards.
        self.write("projects/p/a.jsonl", self.mcp_session(
            "a", f"mcp__{U1}__list_things", f"mcp__{U1}__search_threads", f"mcp__{U2}__list_things"))
        ids = self.scan()["identities"]
        self.assertEqual(sorted(ids["systems"]), ["Gmail", "Other connectors"])
        self.assertEqual(ids["systems"]["Gmail"]["agents"], 1)
        self.assertTrue(ids["systems"]["Gmail"]["counted"])
        self.assertEqual(ids["systems"]["Gmail"]["via"]["connector"], 1)
        # "Other connectors" stays while a second, unnamed connector is used.
        self.assertEqual(ids["systemCount"], 2)
        self.write("projects/p/a.jsonl", self.mcp_session("a", f"mcp__{U1}__list_things",
                                                          f"mcp__{U1}__search_threads"))
        self.assertEqual(list(self.scan()["identities"]["systems"]), ["Gmail"])
        # One event that reaches a named and an unnamed connector keeps both labels.
        self.write("projects/p/a.jsonl", [claude("a", "2026-09-01T00:00:00Z", "m1", content=[
            {"type": "tool_use", "name": f"mcp__{U1}__search_threads", "id": "t1", "input": {}},
            {"type": "tool_use", "name": f"mcp__{U2}__list_things", "id": "t2", "input": {}}])])
        self.assertEqual(sorted(self.scan()["identities"]["systems"]), ["Gmail", "Other connectors"])

    def test_unnamed_connectors_export_a_flag_and_one_group_count(self):
        self.write("projects/p/a.jsonl", self.mcp_session(
            "a", f"mcp__{U1}__search_threads", f"mcp__{U2}__x",
            "mcp__5b2d0f77-3333-4444-8555-0f0f0f0f0f03__y"))
        self.write("projects/p/b.jsonl", self.mcp_session("b", f"mcp__{U2}__x"))
        self.write("projects/p/c.jsonl", self.mcp_session("c", f"mcp__{U1}__search_threads"))
        exported, text = self.export(self.scan())
        ids = exported["identities"]
        self.assertEqual(ids["count"], 3)
        self.assertEqual([(r["named"], r["agents"]) for r in ids["list"]],
                         [(True, 2), (False, 2), (False, 1)])
        # Two logins; three agents started but only two used one of them, so usedBy is not a sum.
        self.assertEqual(ids["unnamedConnectors"], {"count": 2, "usedBy": 2})
        # The page can group the rows without ever seeing an id, a hash or a tool name.
        for needle in ("search_threads", U1, U2):
            self.assertNotIn(needle, text)
        self.assertIsNone(re.search(r"(?:mcp|sig):[0-9a-f]{12}", text))
        self.assertNotIn("Connector 1", json.dumps(exported))
        self.assertNotIn("sig:", json.dumps(exported))

    def test_signature_table_is_conservative_and_well_formed(self):
        tools = [text for _, tier, text in rewind.SIGNATURE_ENTRIES if tier != "prefix"]
        self.assertEqual(len(tools), len(set(tools)), "a tool name belongs to one product only")
        for product, tier, text in rewind.SIGNATURE_ENTRIES:
            self.assertEqual(text, text.lower().replace("-", "_"))
            self.assertIn(tier, ("strong", "moderate", "prefix"))
            self.assertIn(product, rewind.CONNECTOR_SYSTEMS)
            self.assertIn(product, rewind.SYSTEM_LABELS)
        # Products that only have moderate tools need two of them to be named.
        self.assertIsNone(rewind.connector_product(set(), {rewind.signature_index("read_doc")}))
        self.assertEqual(rewind.connector_product(set(), {rewind.signature_index("read_doc"),
                                                          rewind.signature_index("update_doc")}),
                         "Google Docs")
        self.assertIsNone(rewind.signature_index("Totally-Invented"))
        self.assertEqual(rewind.signature_index("Time-Off_getX"), rewind.signature_index("time_off_y"))
        # Keys carry a table position and a hash, never a tool name.
        key = rewind.signature_key("srv", rewind.SIGNATURE_TOOLS["search_threads"])
        self.assertTrue(rewind.valid_identity_key(key))
        self.assertFalse(rewind.valid_identity_key(f"sig:{'a' * 12}:{len(rewind.SIGNATURE_ENTRIES)}"))
        self.assertFalse(rewind.valid_identity_key("sig:xyz:1"))

    def test_raw_connector_ids_are_never_exported(self):
        secret = f"mcp__{U1}__do_thing"
        self.write("projects/p/a.jsonl", self.mcp_session("a", secret, f"mcp__{U2}__x",
                                                          "mcp__another_secret__x"))
        data = self.scan()
        exported, text = self.export(data)
        for needle in (U1, U2, U1.split("-")[0], U2.split("-")[0], "another_secret"):
            self.assertNotIn(needle, text)
        keys = {k for s in data["sessions"] for e in s["events"] for k in e.get("idn", [])}
        digests = {k.split(":")[1] for k in keys if k.startswith("mcp:")}
        self.assertEqual(len(digests), 2)
        for digest in digests:
            self.assertNotIn(digest, text)
        listed = exported["identities"]["list"]
        self.assertEqual([r["name"] for r in listed], [rewind.UNNAMED_CONNECTOR] * 2)
        for row in listed:
            self.assertEqual(set(row), {"id", "name", "kind", "named", "agents", "usedBy"})
            self.assertIs(row["named"], False)
            self.assertEqual(row["agents"], row["usedBy"])

    def test_exported_events_carry_list_positions_not_keys(self):
        self.write("projects/p/a.jsonl", self.mcp_session(
            "a", "mcp__ccd_turn__update_plan", f"mcp__{U1}__x", "mcp__claude_ai_Slack__slack_search",
            "mcp__ccd_session__list_sessions", "mcp__Claude_Browser__preview_click",
            "mcp__claude-in-chrome__navigate", "Read"))
        exported, text = self.export(self.scan())
        listed = exported["identities"]["list"]
        self.assertEqual(sorted(r["name"] for r in listed),
                         [rewind.UNNAMED_CONNECTOR, "Slack connector", "Your user account"])
        seen = set()
        for session in exported["sessions"]:
            for e in session["events"]:
                for position in e.get("idn", []):
                    self.assertIs(type(position), int)
                    self.assertTrue(0 <= position < len(listed))
                    seen.add(position)
        # Every listed identity is first used by a tagged event, so a live counter ends at count.
        self.assertEqual(seen, set(range(len(listed))))
        self.assertEqual(exported["identities"]["count"], len(seen))
        self.assertNotIn("mcp:", json.dumps(exported))

    def test_demo_events_are_tagged_and_the_live_counter_ends_at_the_count(self):
        exported, _ = self.export(rewind.demo_data())
        listed = exported["identities"]["list"]
        seen = {p for s in exported["sessions"] for e in s["events"] for p in e.get("idn", [])}
        self.assertEqual(seen, set(range(len(listed))))
        self.assertEqual(exported["identities"]["count"], len(listed))

    def test_export_drops_invalid_identity_keys(self):
        data = rewind.demo_data()
        for s in data["sessions"]:
            for e in s["events"]:
                e.pop("idn", None)
        event = data["sessions"][0]["events"][0]
        event["idn"] = ["/PRIVATE/path", "cli:rm", "mcp:zzzz:Slack", "account"]
        exported, text = self.export(data)
        self.assertNotIn("/PRIVATE/path", text)
        self.assertNotIn("cli:rm", text)

    def test_identity_summary_math(self):
        def session(sid, role, *events):
            return {"id": sid, "role": role, "events": [
                {"at": i, "kind": "activity", "model": "m", "access": sorted(via), "via": via}
                for i, via in enumerate(events)]}
        sessions = [
            session("a", "agent", {"GitHub": "connector", "Shell": "local"}, {"GitHub": "cli"}),
            session("b", "agent", {"GitHub": "cli"}),
            session("c", "subagent", {"Slack": "connector"}, {"Files": "local"}),
            session("d", "subagent"),
            session("e", "agent"),
        ]
        summary = rewind.identity_summary(sessions)
        self.assertEqual((summary["agentsStarted"], summary["subagentsStarted"]), (3, 2))
        none = {"connector": 0, "cli": 0, "web": 0, "local": 0}
        self.assertEqual(summary["systems"], {
            "GitHub": {"agents": 2, "identities": 2, "counted": True,
                       "via": {**none, "connector": 1, "cli": 2}},
            "Files": {"agents": 1, "identities": 1, "counted": False, "via": {**none, "local": 1}},
            "Shell": {"agents": 1, "identities": 1, "counted": False, "via": {**none, "local": 1}},
            "Slack": {"agents": 1, "identities": 1, "counted": True, "via": {**none, "connector": 1}},
        })
        # One systems number: named external systems only. Files and Shell are on this computer.
        self.assertEqual(summary["systemCount"], 2)
        self.assertEqual(list(summary["systems"]), ["GitHub", "Files", "Shell", "Slack"])
        # Without recorded keys, identities come from labels and channels. Agent "a" used
        # the GitHub connector, the shell and (through a command) the GitHub CLI token;
        # "b" the CLI token; "c" the Slack connector and files.
        self.assertEqual([(r["name"], r["agents"]) for r in summary["list"]], [
            ("GitHub CLI token", 2), ("Your user account", 2),
            ("GitHub connector", 1), ("Slack connector", 1)])
        self.assertEqual(summary["count"], 4)
        self.assertEqual(rewind.identity_summary([]), {
            "agentsStarted": 0, "subagentsStarted": 0, "count": 0, "list": [],
            "unnamedConnectors": {"count": 0, "usedBy": 0}, "systemCount": 0, "systems": {}})

    def test_identity_agents_count_sessions_of_both_roles_once(self):
        def event(*keys, at=0):
            return {"at": at, "kind": "activity", "model": "m", "idn": list(keys)}
        digest = rewind.connector_key("srv", "Slack")
        sessions = [
            {"id": "a", "role": "agent", "events": [event("account"), event("account", digest, at=1)]},
            {"id": "b", "role": "subagent", "events": [event("account", "cli:git", at=2)]},
            {"id": "c", "role": "agent", "events": [event(digest, at=3)]},
        ]
        summary = rewind.identity_summary(sessions)
        self.assertEqual([(r["name"], r["kind"], r["agents"]) for r in summary["list"]], [
            ("Slack connector", "connector", 2), ("Your user account", "account", 2),
            ("Git credentials", "cli", 1)])
        self.assertEqual(summary["count"], 3)
        self.assertEqual([r["id"] for r in summary["list"]], [1, 2, 3])

    def test_export_whitelists_via_labels_and_channels(self):
        data = rewind.demo_data()
        events = data["sessions"][0]["events"]
        events[1]["access"] = ["Shell", "GitHub", "/PRIVATE/path"]
        events[1]["via"] = {"Shell": "local", "GitHub": "teleport", "/PRIVATE/path": "cli",
                            "Slack": "connector"}
        events[2]["access"] = ["Slack"]
        events[2]["via"] = ["connector"]
        events[3]["access"] = ["Files"]
        events[3]["via"] = {"Files": ["cli"]}
        events[4]["via"] = {"Shell": "local"}
        events[4].pop("access", None)
        for s in data["sessions"][:3]:
            s["identity"] = "admin"
        exported, text = self.export(data)
        self.assertNotIn("/PRIVATE/path", text)
        self.assertNotIn("teleport", text)
        out = exported["sessions"][0]["events"]
        self.assertEqual(out[1]["access"], ["GitHub", "Shell"])
        self.assertEqual(out[1]["via"], {"Shell": "local"})
        self.assertEqual(out[2]["access"], ["Slack"])
        self.assertNotIn("via", out[2])
        self.assertNotIn("via", out[3])
        self.assertNotIn("via", out[4])
        self.assertNotIn("access", out[4])
        for s in exported["sessions"]:
            # Neither the old per-session flag nor any identity key leaves the scanner.
            self.assertNotIn("identity", s)
            for e in s["events"]:
                # Identity keys never leave the scanner: only list positions do.
                self.assertTrue(all(type(p) is int for p in e.get("idn", [])))
                self.assertLessEqual(set(e.get("via", {})), set(e.get("access", [])))
                self.assertLessEqual(set(e.get("via", {}).values()), set(rewind.CHANNELS))
        ids = exported["identities"]
        self.assertEqual(ids["count"], len(ids["list"]))
        self.assertEqual(ids["list"], sorted(ids["list"], key=lambda r: (-r["agents"], rewind.natural(r["name"]))))
        self.assertTrue(all(r["kind"] in rewind.IDENTITY_KINDS for r in ids["list"]))

    def test_cached_export_without_keys_or_via_still_counts_identities(self):
        data = rewind.demo_data()
        for s in data["sessions"]:
            for e in s["events"]:
                e.pop("via", None)
                e.pop("idn", None)
        exported, _ = self.export(data)
        ids = exported["identities"]
        # Without channels only the local labels can be mapped: the user account.
        self.assertEqual([r["name"] for r in ids["list"]], ["Your user account"])
        self.assertTrue(all(sum(system["via"].values()) == 0 for system in ids["systems"].values()))

    def test_export_carries_no_command_text_with_channels(self):
        self.write("projects/p/a.jsonl", [
            claude("a", "2026-09-01T00:00:00Z", "m1", content=[
                {"type": "tool_use", "name": "Bash", "id": "t1",
                 "input": {"command": "gh pr list --repo SECRET/repo; curl https://SECRET.example"}},
                {"type": "tool_use", "name": "mcp__slack__slack_send_message", "id": "t2",
                 "input": {"text": "SECRET text"}}])])
        _, text = self.export(self.scan())
        self.assertNotIn("SECRET", text)

    def test_demo_has_channels_and_realistic_identities(self):
        data = rewind.demo_data()
        ids = data["identities"]
        self.assertGreater(ids["agentsStarted"], 0)
        self.assertGreaterEqual(ids["count"], 8)
        names = [r["name"] for r in ids["list"]]
        self.assertIn("Your user account", names)
        # Two unnamed connectors (one shared name, flagged named False) plus named ones,
        # some of them named from invented tool names.
        unnamed = [r for r in ids["list"] if r["kind"] == "connector" and not r["named"]]
        self.assertEqual((len(unnamed), ids["unnamedConnectors"]["count"]), (2, 2))
        self.assertTrue(all(r["name"] == rewind.UNNAMED_CONNECTOR for r in unnamed))
        self.assertTrue(0 < ids["unnamedConnectors"]["usedBy"] <= ids["agentsStarted"] + ids["subagentsStarted"])
        self.assertTrue({"Slack connector", "Gmail connector", "Google Drive connector",
                         "Zoom connector"} <= set(names))
        self.assertNotIn("Connector 1", names)
        self.assertEqual(len(names), len(set(names)) + 1)  # only the unnamed name repeats
        # Agents started exceeds the agents that used any single identity less than all of them.
        total = ids["agentsStarted"] + ids["subagentsStarted"]
        self.assertTrue(all(0 < r["agents"] <= total for r in ids["list"]))
        quiet = [s for s in data["sessions"] if not any("access" in e for e in s["events"])]
        self.assertGreaterEqual(len(quiet), 3)
        self.assertTrue(all(not any("idn" in e for e in s["events"]) for s in quiet))
        parents = {s.get("parent") for s in data["sessions"]}
        self.assertFalse(any(s["id"] in parents for s in quiet))
        for s in data["sessions"]:
            for e in s["events"]:
                if "access" in e:
                    self.assertEqual(set(e["via"]), set(e["access"]))
                    self.assertLessEqual(set(e["via"].values()), set(rewind.CHANNELS))
                self.assertNotIn("_conn", e)
        seen = {c for s in ids["systems"].values() for c, n in s["via"].items() if n}
        self.assertEqual(seen, set(rewind.CHANNELS))
        self.assertEqual(ids["systems"]["Files"]["via"]["local"], ids["systems"]["Files"]["agents"])
        self.assertEqual(rewind.demo_data(), rewind.demo_data())
        dense = rewind.demo_data(dense=True)
        self.assertGreater(dense["identities"]["agentsStarted"], 0)
        self.assertEqual(rewind.demo_data(dense=True), dense)

    def test_main_prints_started_and_identity_counts(self):
        path = self.root / "main.html"
        result = subprocess.run([sys.executable, str(rewind.BASE / "rewind.py"), "--demo",
                                 "--output", str(path)], check=True, capture_output=True, text=True)
        ids = rewind.demo_data()["identities"]
        line = (f'{ids["agentsStarted"]} agents started, {ids["subagentsStarted"]} sub-agents started, '
                f'{ids["systemCount"]} systems reached')
        self.assertIn(line, result.stdout)
        self.assertEqual(rewind.summary_line(ids), line)
        data = rewind.demo_data()
        self.assertIn(f'{len(data["sessions"])} agents and sub-agents, {len(data["links"])} messages between agents',
                      result.stdout)
        self.assertNotIn("connections", result.stdout)
        self.assertNotIn("child", result.stdout)
        self.assertNotIn("identities", result.stdout)

    def test_cli_rejects_a_look_back_too_long_to_compute(self):
        base = [sys.executable, str(rewind.BASE / "rewind.py"), "--demo", "--output", str(self.root / "d.html")]
        for days in ("0", "36501", "99999999999"):
            with self.subTest(days=days):
                bad = subprocess.run(base + ["--days", days], capture_output=True, text=True)
                self.assertEqual(bad.returncode, 2, bad.stderr)
                self.assertIn("--days must be between 1 and 36500", bad.stderr)
                self.assertNotIn("Traceback", bad.stderr)

    def test_missing_time_zone_database_names_the_tzdata_fix(self):
        def no_database(name):
            raise rewind.ZoneInfoNotFoundError(name)
        argv = ["rewind.py", "--demo", "--time-zone", "Asia/Jerusalem", "--output", str(self.root / "z.html")]
        with patch.object(rewind, "ZoneInfo", no_database), patch.object(sys, "argv", argv), \
                patch("sys.stderr") as stderr, self.assertRaises(SystemExit):
            rewind.main()
        written = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("pip install tzdata", written)

    def test_help_names_the_output_default(self):
        result = subprocess.run([sys.executable, str(rewind.BASE / "rewind.py"), "--help"],
                                check=True, capture_output=True, text=True)
        self.assertIn("default: out/rewind.html", " ".join(result.stdout.split()))
        self.assertNotIn("QA", result.stdout)

    def test_cli_accepts_a_lone_dot_and_rejects_other_paths(self):
        path = self.root / "dot.html"
        base = [sys.executable, str(rewind.BASE / "rewind.py"), "--demo", "--output", str(path)]
        subprocess.run(base + ["."], check=True, capture_output=True, text=True)
        self.assertTrue(path.is_file())
        bad = subprocess.run(base + ["/somewhere"], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)

    def test_no_fonts_leaves_licensed_fonts_out(self):
        fonts = rewind.BASE / "assets/brand-fonts"
        data = rewind.demo_data()
        with_fonts, without = self.root / "with.html", self.root / "without.html"
        rewind.write_html(data, with_fonts)
        rewind.write_html(data, without, fonts=False)
        self.assertNotIn("@font-face", without.read_text(encoding="utf-8"))
        self.assertNotIn("data:font/", without.read_text(encoding="utf-8"))
        self.assertNotIn("/* REWIND_", without.read_text(encoding="utf-8"))
        if fonts.is_dir() and any(fonts.glob("*.ttf")):
            self.assertIn("@font-face", with_fonts.read_text(encoding="utf-8"))
        command = self.root / "cli.html"
        subprocess.run([sys.executable, str(rewind.BASE / "rewind.py"), "--demo", "--no-fonts",
                        "--output", str(command)], check=True, capture_output=True)
        self.assertEqual(command.read_bytes(), without.read_bytes())


class StartFilesTests(unittest.TestCase):
    """The start files, the docs and the one public address stay in step."""

    def text(self, name):
        return (rewind.BASE / name).read_text(encoding="utf-8")

    def test_one_repository_address_everywhere(self):
        pattern = re.compile(r"github\.com/[\w.-]+/agent-rewind\d*(?![\w.-])")
        self.assertEqual(rewind.REPO_URL, "https://github.com/Cyera-Research-Labs/agent-rewind")
        self.assertTrue(rewind.REPO_PUBLIC)
        for name in ("README.md", "RUN.md", "START-HERE.html", "web/replay.js"):
            with self.subTest(name=name):
                found = set(pattern.findall(self.text(name)))
                self.assertTrue(all("https://" + hit == rewind.REPO_URL for hit in found), found)
        for name in ("README.md", "RUN.md", "START-HERE.html"):
            with self.subTest(name=name):
                self.assertIn(rewind.REPO_URL, self.text(name))
        self.assertIn(rewind.REPO_URL, rewind.INVITE_PROMPT)
        self.assertTrue(rewind.INVITE_PROMPT.endswith("Read RUN.md before running."))
        for name in ("README.md", "START-HERE.html"):
            self.assertIn(rewind.INVITE_PROMPT, self.text(name))

    def test_invite_data_is_fixed_text_in_the_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.html"
            rewind.write_html(rewind.demo_data(), path, fonts=False)
            text = path.read_text(encoding="utf-8")
        data = json.loads(re.search(
            r'<script id="rewind-data" type="application/json">(.*?)</script>', text, re.S)[1])
        self.assertEqual(data["invite"], {"url": rewind.REPO_URL, "prompt": rewind.INVITE_PROMPT,
                                          "public": rewind.REPO_PUBLIC})

    def test_start_here_is_static_and_says_it_cannot_open_terminal(self):
        page = self.text("START-HERE.html")
        self.assertIn("cannot open Terminal", page)
        self.assertIn("default-src 'none'", page)
        for needle in ("<script src", "<link", "@import", "url(http", "fetch(", "XMLHttpRequest",
                       "WebSocket", "sendBeacon", "<img", "<iframe"):
            self.assertNotIn(needle, page)
        for banned in ("MCP", "helpers", "First Light", "never read", "Sends nothing to Cyera",
                       "\u2014", "\u2013", "right-click"):
            self.assertNotIn(banned, page)
        self.assertEqual(page.count("data-copy="), 3)

    def test_mac_launcher(self):
        path = rewind.BASE / "Start Agent Rewind.command"
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        self.assertTrue(text.startswith("#!/bin/bash\n"))
        self.assertNotIn(b"\r", raw)
        if sys.platform != "win32":  # Windows checkouts do not keep the executable bit
            self.assertTrue(path.stat().st_mode & 0o111, "must be executable")
        self.assertIn('cd "$(dirname "$0")"', text)
        self.assertIn("sys.version_info >= (3, 9)", text)
        self.assertIn("--time-zone auto", text)
        self.assertIn("--open", text)
        self.assertIn("out/rewind-", text)
        self.assertIn("pause", text)
        # Tracked as an executable once it is added to git (git ls-files -s shows 100755).
        listed = subprocess.run(["git", "ls-files", "-s", "--", path.name], cwd=rewind.BASE,
                                capture_output=True, text=True)
        if listed.returncode == 0 and listed.stdout.strip():
            self.assertTrue(listed.stdout.startswith("100755"), listed.stdout)

    def test_windows_launcher(self):
        raw = (rewind.BASE / "Start Agent Rewind.bat").read_bytes()
        text = raw.decode("utf-8")
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"), "every line ends in CRLF")
        self.assertIn('cd /d "%~dp0"', text)
        self.assertLess(text.index("py -3"), text.index("python -c"))
        self.assertIn("sys.version_info >= (3, 9)", text)
        self.assertIn("--time-zone auto", text)
        self.assertIn("--open", text)
        self.assertTrue(text.rstrip().endswith("pause"))

    def test_gitattributes_keeps_launcher_line_endings(self):
        lines = self.text(".gitattributes").splitlines()
        self.assertIn("*.command text eol=lf", lines)
        self.assertIn("*.bat text eol=crlf", lines)

    def test_time_zone_detection_uses_the_system_setting_or_nothing(self):
        for zone in ("Asia/Jerusalem", "America/New_York"):
            try:
                rewind.ZoneInfo(zone)
            except Exception:
                self.skipTest("no time-zone database")
        with patch.dict("os.environ", {"TZ": "Asia/Jerusalem"}):
            self.assertEqual(rewind.detect_time_zone(), "Asia/Jerusalem")
        with patch.dict("os.environ", {"TZ": ":America/New_York"}):
            self.assertEqual(rewind.detect_time_zone(), "America/New_York")
        for bad in ("", "Not/AZone", "/etc/passwd", "../x", None, 5):
            self.assertIsNone(rewind.valid_zone(bad))
        for windows, iana in rewind.WINDOWS_ZONES.items():
            self.assertRegex(iana, r"^[A-Za-z_]+(/[A-Za-z_]+)*$", windows)

    def test_time_zone_auto_is_accepted_and_embeds_a_valid_zone_or_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auto.html"
            done = subprocess.run([sys.executable, str(rewind.BASE / "rewind.py"), "--demo",
                                   "--time-zone", "auto", "--output", str(path)],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            data = json.loads(re.search(r'<script id="rewind-data" type="application/json">(.*?)</script>',
                                        path.read_text(encoding="utf-8"), re.S)[1])
        zone = data.get("timeZone")
        self.assertTrue(zone is None or rewind.valid_zone(zone) == zone)

    def test_cursor_and_windows_roots(self):
        with patch.dict("os.environ", {"APPDATA": "/fake/AppData/Roaming"}):
            roots = rewind.defaults()
        cursor = [path.as_posix() for kind, path in roots if kind == "cursor"]
        self.assertIn(Path("/fake/AppData/Roaming/Cursor/User").as_posix(), cursor)
        self.assertTrue(any(p.endswith("Library/Application Support/Cursor/User") for p in cursor))


if __name__ == "__main__":
    unittest.main()
