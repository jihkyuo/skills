import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.helpers import harness, run, tmpdir, transcript, user  # noqa: E402


class Extract(unittest.TestCase):
    def setUp(self):
        self.d = tmpdir()
        self.h = harness(self.d, os.path.join(self.d, "t", "*.jsonl"), os.path.join(self.d, "cfg"))
        self.out = os.path.join(self.d, "out")
        self.run_dir = os.path.join(self.d, "run")

    def rows(self):
        return [json.loads(l) for l in open(os.path.join(self.out, "messages.jsonl"))]

    def test_kinds(self):
        long_rule = "같은 긴 지시를 여러 세션에 직접 반복하는 사람도 있다. " * 5
        recs = [user("이거 쉽게 설명해줘", uuid="a"),
                user("<system-reminder>x</system-reminder>", uuid="b"),
                user("하위 에이전트 대화", uuid="c", isSidechain=True),
                user("자동 실행 프롬프트", uuid="d", entrypoint="sdk-cli"),
                user("[Coordinator: worker preamble]", uuid="e"),
                {"type": "user", "sessionId": "s1", "uuid": "f", "timestamp": "2026-01-02T03:05:00Z",
                 "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}},
                {"type": "ai-title", "title": "x"}]
        recs += [user(long_rule, sid=f"s{i}", uuid=f"r{i}") for i in range(5)]
        transcript(os.path.join(self.d, "t", "a.jsonl"), recs)
        code, out = run("messages.py", "extract", "--harness", self.h, "--out", self.out, "--run", self.run_dir)
        self.assertEqual(code, 0, out)
        kinds = {r["id"].split(":")[1]: r["kind"] for r in self.rows()}
        self.assertEqual(kinds["a"], "human")
        self.assertEqual(kinds["b"], "injected")
        self.assertEqual(kinds["c"], "agent")
        self.assertEqual(kinds["d"], "auto")
        self.assertEqual(kinds["e"], "injected")
        self.assertEqual(kinds["f"], "tool")
        reps = [r for r in self.rows() if r["id"].split(":")[1].startswith("r")]
        self.assertEqual(len(reps), 5)
        self.assertTrue(all(r["kind"] == "human" and r["repeated"] for r in reps), "repeated human text must stay human")
        st = json.load(open(os.path.join(self.run_dir, "state.json")))
        self.assertEqual(st["scope"], "full", "ignorable types are not gaps")

    def test_unknown_user_record_stops(self):
        transcript(os.path.join(self.d, "t", "a.jsonl"), [user("hi"), {"type": "user-v2", "message": {"role": "user", "content": "x"}}])
        code, out = run("messages.py", "extract", "--harness", self.h, "--out", self.out)
        self.assertEqual(code, 3, out)

    def test_unknown_block_stops(self):
        transcript(os.path.join(self.d, "t", "a.jsonl"), [user("hi"), {"type": "user", "uuid": "z", "message": {"role": "user",
                   "content": [{"type": "page", "items": []}]}}])
        code, out = run("messages.py", "extract", "--harness", self.h, "--out", self.out)
        self.assertEqual(code, 3, out)

    def test_unknown_other_record_is_a_gap(self):
        transcript(os.path.join(self.d, "t", "a.jsonl"), [user("hi"), {"type": "new-wrapper", "blob": 1}])
        code, out = run("messages.py", "extract", "--harness", self.h, "--out", self.out, "--run", self.run_dir)
        self.assertEqual(code, 0, out)
        st = json.load(open(os.path.join(self.run_dir, "state.json")))
        self.assertEqual(st["scope"], "partial")
        self.assertFalse(st["may_apply"])

    def test_zero_human_stops(self):
        transcript(os.path.join(self.d, "t", "a.jsonl"), [user("<command-name>x</command-name>")])
        code, _ = run("messages.py", "extract", "--harness", self.h, "--out", self.out)
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
