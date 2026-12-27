"""steps.py wiring with a zero-cost stand-in for the runner command: start → prepare → audit → propose → apply → cost → clean."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.helpers import harness, run, tmpdir, transcript, user, write  # noqa: E402

MEM = "projects/-tmp-x/memory"
STUB = '''import json, sys
prompt = sys.stdin.read()
table = "| 파일 | 줄 | 판정 | 종류 | 이유 |\\n|---|---|---|---|---|\\n| M1/pr-7-state.md | 2 | 지움 | 끝난 작업 상태 | PR #7 머지됨 (앞부분 근거) |\\n| M1/go.md | 3 | 그대로 | 전역 승격 | 본문 필요 |"
if "본문 전체로 다시 보는 두 번째 점검" in prompt:
    table = "| 파일 | 줄 | 판정 | 종류 | 이유 |\\n|---|---|---|---|---|\\n| M1/go.md | 5 | 그대로 | 전역 승격 | 이 레포 전용 |"
res = table if "빈 곳 점검" in prompt else "| # | 위치 | 권고 |\\n|---|---|---|\\n| 1 | CLAUDE.md:3 | flag |"
open(sys.argv[-1] if sys.argv[-1].endswith(".argv") else "/dev/null", "w").write(" ".join(sys.argv))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.01, "num_turns": 1, "result": res,
                  "usage": {"input_tokens": 3, "cache_read_input_tokens": 10, "output_tokens": 5,
                            "cache_creation": {"ephemeral_5m_input_tokens": 100, "ephemeral_1h_input_tokens": 0}}}))
'''


class Steps(unittest.TestCase):
    def test_flow(self):
        d = tmpdir()
        cfg = os.path.join(d, "cfg")
        write(os.path.join(cfg, "CLAUDE.md"), "# rules\n\n- 불확실하면 묻는다.\n")
        write(os.path.join(cfg, MEM, "MEMORY.md"), "- [pr](pr-7-state.md) — PR #7\n- [go](go.md) — 묻지 말고 진행 " + "그리고 결과를 남긴다 " * 12 + "\n")
        write(os.path.join(cfg, MEM, "pr-7-state.md"), "---\nname: pr-7-state\ndescription: PR #7 머지됨\n---\n현황\n")
        write(os.path.join(cfg, MEM, "go.md"), "---\nname: go\ndescription: 진행\n---\n그냥 한다.\n")
        transcript(os.path.join(d, "t", "a.jsonl"), [user("이거 왜 또 물어봐", uuid="m1")])
        stub = write(os.path.join(d, "stub.py"), STUB)
        h = harness(d, os.path.join(d, "t", "*.jsonl"), cfg, extra={
            "run_root": os.path.join(d, "home", "runs"),
            "runner": {"cmd": [sys.executable, stub], "budget": ["--b", "{usd}"], "tools": ["--t", "{tools}"], "read_tools": "Read",
                       "add_dir": ["--d", "{dir}"], "model": ["--m", "{model}"], "system_file": ["--s", "{file}"], "no_persist": ["--np"],
                       "official_tool": "stub audit", "transcript_glob": os.path.join(d, "none", "SID.jsonl"),
                       "transcript_dir": os.path.join(d, "projects", "{encoded}")},
            "prices_per_mtok": {"write_5m": 5, "write_1h": 8, "read": 0.2, "output": 20},
            "estimate": {"bytes_per_token": 1.8, "runner_base_tokens": 5000, "official_base_tokens": 60000, "official_turns": 6,
                         "official_out": 16000, "rubric_out": 10000, "mirror_out": {"awards": 4000, "gallery": 14000}},
            "mirror_guide": "대화 {human}건 {first}~{last}, 후보 {picked}",
            "doc_sources": [{"id": "memory", "url": "file://" + write(os.path.join(d, "doc", "memory.txt"),
                             "Claude loads the first 200 lines or 25KB of MEMORY.md at the start of a session.\n"), "allowed_domains": [""]}],
            "default_limits": {"memory_index_max_lines": 200, "memory_index_max_bytes": 25000}})
        code, out = run("steps.py", "start", "--harness", h, "--copy", cfg)
        self.assertEqual(code, 0, out)
        r = next(l[4:] for l in out.splitlines() if l.startswith("RUN="))
        self.assertTrue(r.startswith(os.path.join(d, "home", "runs")))
        self.assertEqual(os.stat(os.path.join(d, "home")).st_mode & 0o777, 0o700)
        code, out = run("steps.py", "prepare", "--run", r)
        self.assertEqual(code, 0, out)
        self.assertIn("| U2 | rubric |", out, "the flagged memory gets a gap unit")
        self.assertIn("ask once (usage at API prices — on a subscription it only uses the plan's limit)", out)
        self.assertIn("re-audit after the fix", out)
        self.assertIn("mirror (awards + gallery post)", out, "the optional ones are asked together, with their estimates")
        self.assertIn("body re-read of memory the gap check could not judge (at most", out)
        code, out = run("steps.py", "audit", "--run", r, "--budget", "10")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(r, "audit", "U2b.prompt")), "the body re-read is optional")
        self.assertIn("1 files said «본문 필요»", out)
        code, out = run("steps.py", "bodies", "--run", r)
        self.assertEqual(code, 0, out)
        code, out = run("steps.py", "bodies", "--run", r)
        self.assertIn("body re-read already ran", out)
        f = open(os.path.join(r, "findings.md")).read()
        self.assertIn("M1/pr-7-state.md | 2 | 지움", f, "what the gap runner said, as text")
        self.assertIn("`M1/` = `config/" + MEM + "/`", f)
        bp = os.path.join(r, "audit", "U2b.prompt")
        self.assertTrue(os.path.exists(bp), "a «본문 필요» row starts a second pass with the whole body")
        self.assertIn("그냥 한다.", open(bp).read(), "with that file's body")
        self.assertIn("## U2b", f, "and it runs within the same audit")
        meta = json.load(open(os.path.join(r, "audit", "U2.meta.json")))
        self.assertEqual(meta["cmd"][2:6], ["--b", "0.50", "--t", ""], "the gap unit runs with no tools; prompt is inlined")
        self.assertIn("--np", meta["cmd"], "audit runners keep no transcript")
        u1 = json.load(open(os.path.join(r, "audit", "U1.meta.json")))
        self.assertIn(os.path.join(r, "snap"), u1["cmd"])
        write(os.path.join(r, "items.json"), json.dumps([
            {"title": "끝난 PR 메모리 지움", "why": "PR #7 머지됨", "effect": "목차 한 줄이 빈다", "tag": "AI 판단",
             "changes": [{"file": "config/" + MEM + "/pr-7-state.md", "delete": True}]}], ensure_ascii=False))
        code, out = run("steps.py", "apply", "--run", r, "--approve", "전부")
        self.assertEqual(code, 2, "no proposal shown yet: nothing to approve")
        code, out = run("steps.py", "propose", "--run", r)
        self.assertEqual(code, 0, out)
        self.assertIn("new errors 0", out)
        self.assertIn("### 1. 끝난 PR 메모리 지움 [AI 판단]", open(os.path.join(r, "proposal.md")).read())
        self.assertTrue(os.path.exists(os.path.join(cfg, MEM, "pr-7-state.md")), "building the proposal writes nothing live")
        code, out = run("steps.py", "apply", "--run", r, "--approve", "전부")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(cfg, MEM, "pr-7-state.md")))
        self.assertNotIn("pr-7-state", open(os.path.join(cfg, MEM, "MEMORY.md")).read())
        self.assertIn("edited  config/" + MEM + "/MEMORY.md", out)
        self.assertIn("backup.py restore --run", out)
        code, out = run("steps.py", "cost", "--run", r)
        self.assertIn("| U2 | 0.01 | 1 | 100 | 0 |", out)
        code, out = run("steps.py", "mirror-plan", "--run", r)
        self.assertEqual(code, 0, out)
        self.assertIn("estimate $", out)
        self.assertFalse(os.path.exists(os.path.join(r, "mirror", "runs", "awards.meta.json")), "the plan launches nothing")
        import re as _re
        tr = os.path.join(d, "projects", _re.sub(r"[/.]", "-", os.path.join(r, "mirror")))
        other = os.path.join(d, "projects", _re.sub(r"[/.]", "-", r) + "-tests")  # same start, another project
        write(os.path.join(tr, "s.jsonl"), "{}\n")
        write(os.path.join(other, "s.jsonl"), "{}\n")
        code, out = run("steps.py", "clean", "--run", r)
        self.assertIn("dry run", out)
        self.assertIn(tr, out, "the runner transcript folder is on the list")
        self.assertNotIn(other, out)
        self.assertTrue(os.path.isdir(r))
        code, out = run("steps.py", "clean", "--run", r, "--yes")
        self.assertFalse(os.path.exists(r))
        self.assertFalse(os.path.exists(tr), "runner transcripts go with the run")
        self.assertTrue(os.path.exists(other), "nothing else is touched")


if __name__ == "__main__":
    unittest.main()
