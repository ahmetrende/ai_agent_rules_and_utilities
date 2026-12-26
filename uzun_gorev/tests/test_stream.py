"""Tests of the stream-json reader. The events have the shape that the trial recorded."""
import json
import unittest

from uzun_gorev.stream import StreamState


def assistant(input=2, create=1000, read=50000, parent=None, message_id=None, content=(), model="claude-opus-5-6"):
    assistant.count += 1
    usage = {"input_tokens": input, "cache_creation_input_tokens": create, "cache_read_input_tokens": read,
             "output_tokens": 7}
    return json.dumps({"type": "assistant", "parent_tool_use_id": parent, "session_id": "s", "message": {
        "id": message_id or "msg_%d" % assistant.count, "role": "assistant", "model": model, "usage": usage,
        "content": list(content)}}, ensure_ascii=False)


assistant.count = 0


def tool(name, **inputs):
    return {"type": "tool_use", "id": "toolu_1", "name": name, "input": inputs}


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.s = StreamState()

    def test_context_is_the_sum_of_the_main_thread(self):
        self.s.feed(assistant(input=2, create=1000, read=50000), 1.0)
        self.s.feed(assistant(input=2, create=9, read=900000, parent="toolu_1"), 2.0)
        self.assertEqual((self.s.context, self.s.calls), (51002, 1))

    def test_one_answer_in_two_events_is_one_call(self):
        self.s.feed(assistant(message_id="a"), 1.0)
        self.s.feed(assistant(message_id="a"), 1.0)
        self.assertEqual(self.s.calls, 1)

    def test_context_follows_the_last_call_and_ignores_empty_usage(self):
        self.s.feed(assistant(read=300000), 1.0)
        self.s.feed(assistant(read=20000), 1.0)
        self.assertEqual(self.s.context, 21002)
        self.s.feed('{"type":"assistant","message":{"id":"x","content":[]}}', 1.0)
        self.assertEqual(self.s.context, 21002)

    def test_heartbeat_is_no_activity(self):
        self.s.feed(assistant(), 10.0)
        self.s.feed('{"type":"tool_progress","heartbeat":true}', 99.0)
        self.assertEqual(self.s.last_activity, 10.0)

    def test_subagent_work_is_activity(self):
        self.s.feed(assistant(parent="toolu_1"), 12.0)
        self.assertEqual(self.s.last_activity, 12.0)

    def test_result_and_denials(self):
        denial = {"tool_name": "Bash", "tool_use_id": "t", "tool_input": {"command": "rm x", "description": "Sil"}}
        self.s.feed(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                                "permission_denials": [denial], "result": "bitti"}), 1.0)
        self.assertEqual(self.s.result["is_error"], False)
        self.assertEqual(self.s.denials, [denial])

    def denied(self, answer, **block):
        """The reason that the reader keeps for a denied call with this answer."""
        block = dict({"type": "tool_result", "tool_use_id": "t", "is_error": True, "content": answer}, **block)
        lines = self.s.feed(json.dumps({"type": "user", "parent_tool_use_id": None,
                                        "message": {"role": "user", "content": [block]}}), 1.0)
        self.assertEqual(lines, [])
        self.s.feed(json.dumps({"type": "result", "is_error": False, "permission_denials": [
            {"tool_name": "Bash", "tool_use_id": "t", "tool_input": {"command": "rm x"}}]}), 1.0)
        return self.s.denials[0].get("reason")

    def test_reason_of_a_denied_call(self):
        auto = "Permission for this action was denied by the Claude Code auto mode classifier. Reason: %s. If you have other"
        guard = "PreToolUse:Bash hook error: secret-guard: blocked (set-dump). The output would put secret file contents"
        for answer, want in (
                (auto % "[Destructive or Unwanted Actions]", "auto mode: [Destructive or Unwanted Actions]"),
                (guard, "hook: secret-guard: blocked (set-dump)"),
                ([{"type": "text", "text": guard}], "hook: secret-guard: blocked (set-dump)"),
                ("PreToolUse:Bash hook error: " + "x" * 500, "hook: " + "x" * 200),
                # The text of a deny rule holds the command. The command never goes into a file.
                ("Permission to use Bash with command rm SECRET. x has been denied.", "deny kuralı")):
            with self.subTest(want):
                self.setUp()
                self.assertEqual(self.denied(answer), want)

    def test_no_reason_from_another_text(self):
        for answer, block in (("rm: SECRET: No such file", {}), (None, {}), ([{"type": "image"}], {}),
                              ("PreToolUse:Bash hook error: x", {"is_error": False}),
                              ("PreToolUse:Bash hook error: x", {"tool_use_id": "other"})):
            with self.subTest(answer=answer, **block):
                self.setUp()
                self.assertIsNone(self.denied(answer, **block))

    def test_a_user_message_is_no_bad_line(self):
        self.assertEqual(self.s.feed('{"type":"user","message":{"role":"user","content":"metin"}}', 1.0), [])

    def test_bad_lines_give_one_log_line(self):
        for line in ("{", "metin", "[1]", "null", '{"type":"assistant","message":7}'):
            with self.subTest(line):
                self.assertEqual(len(self.s.feed(line, 1.0)), 1)
        self.assertEqual(self.s.feed("\n", 1.0), [])

    def test_rate_limit_event(self):
        event = {"type": "rate_limit_event", "rate_limit_info": {"isUsingOverage": True, "unifiedWindows": {
            "five_hour": {"utilization": 0.5, "resetsAt": 50}}}}
        self.s.feed(json.dumps(event), 5.0)
        self.assertEqual((self.s.overage, self.s.reading.five_hour, self.s.reading.at), (True, 50, 5.0))
        event["rate_limit_info"]["isUsingOverage"] = False
        self.s.feed(json.dumps(event), 6.0)
        self.assertTrue(self.s.overage)

    def test_window_of_the_main_model(self):
        usage = {"claude-haiku-5-5": {"contextWindow": 200000}, "claude-opus-5-6": {"contextWindow": 500000}}
        self.s.feed(assistant(model="claude-opus-5-6"), 1.0)
        self.s.feed(assistant(model="claude-haiku-5-5", parent="toolu_1"), 1.0)
        self.s.feed(assistant(model="<synthetic>", input=0, create=0, read=0), 1.0)
        self.s.feed(json.dumps({"type": "result", "is_error": False, "modelUsage": usage}), 1.0)
        self.assertEqual(self.s.window, 500000)

    def test_window_stays_when_the_main_model_is_not_listed(self):
        self.s.feed(json.dumps({"type": "result", "is_error": False,
                                "modelUsage": {"claude-haiku-5-5": {"contextWindow": 200000}}}), 1.0)
        self.assertEqual(self.s.window, 1_000_000)

    def test_log_lines_hold_no_command_output(self):
        result = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "SECRET"}]}}
        self.assertEqual(self.s.feed(json.dumps(result), 1.0), [])
        lines = self.s.feed(assistant(read=66000, create=0, content=[
            tool("Bash", command="echo SECRET", description="Testleri çalıştır"), tool("Bash", command="echo SECRET"),
            tool("Read", file_path="/a/b.md"), {"type": "text", "text": "Bulguları\nyazıyorum."}]), 1.0)
        self.assertEqual(lines, ["66K Bash Testleri çalıştır", "66K Bash", "66K Read /a/b.md",
                                 "66K metin: Bulguları yazıyorum."])

    def test_subagent_lines_are_marked(self):
        lines = self.s.feed(assistant(parent="toolu_1", content=[tool("Grep", pattern="x")]), 1.0)
        self.assertEqual(lines, ["alt agent Grep"])


if __name__ == "__main__":
    unittest.main()
