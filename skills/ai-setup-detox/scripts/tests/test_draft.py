"""draft.py: findings → item skeleton → rebuilt draft that passes coverage. Synthetic files only."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.helpers import limits, run, tmpdir, write  # noqa: E402

M = "config/projects/-tmp-x/memory/"


class Draft(unittest.TestCase):
    def setUp(self):
        self.r = r = tmpdir()
        files = {
            "config/CLAUDE.md": "# rules\n\n## 라우팅\n\n작업은 전문가에게 맡긴다.\n\n- 불확실하면 묻는다.\n- 설명은 쉽게 한다.\n",
            M + "MEMORY.md": "- [st](pr-7-state.md) — PR #7 머지 현황\n- [go](go.md) — 계획된 단계는 묻지 말고 진행\n- [gone](gone.md) — 없는 파일\n",
            M + "pr-7-state.md": "---\nname: pr-7-state\ndescription: PR #7 머지됨\n---\n현황\n",
            M + "go.md": "---\nname: go\ndescription: 계획된 단계는 묻지 말고 진행\nmetadata:\n  type: feedback\n---\n"
                         "계획된 단계는 묻지 말고 진행한다. 관련: [[pr-7-state]]\n",
        }
        man = {}
        for rel, t in files.items():
            write(os.path.join(r, "snap", rel), t)
            kind = "global" if rel.endswith("CLAUDE.md") else ("memory-index" if rel.endswith("MEMORY.md") else "memory-topic")
            man[rel] = {"sha256": "x", "live": "/nowhere", "editable": True, "owner": "user", "kind": kind}
        json.dump(man, open(os.path.join(r, "snap.json"), "w"))
        json.dump([{"id": "U1", "files": ["config/CLAUDE.md", M + "MEMORY.md"], "producer_hint": "official-tool"},
                   {"id": "U2", "files": [M + "go.md", M + "pr-7-state.md"], "producer_hint": "rubric-model"}], open(os.path.join(r, "units.json"), "w"))
        json.dump({"M1/": M}, open(os.path.join(r, "aliases.json"), "w"))
        json.dump({"errors": [], "warnings": [], "candidates": [], "stats": {}}, open(os.path.join(r, "lint-before.json"), "w"))
        run("ledger.py", "units", "--root", os.path.join(r, "snap"), "--out", os.path.join(r, "units-src.jsonl"))
        a = os.path.join(r, "audit")
        f = {"finding": "U1#1", "unit": "U1", "file": "config/CLAUDE.md", "span": [7, 7], "atomic": True, "recommendation": "지움",
             "claim": "| 1 | CLAUDE.md:7 | «불확실하면 묻는다» | remove |", "section_kind": "finding"}
        write(os.path.join(a, "findings.jsonl"), json.dumps(f, ensure_ascii=False) + "\n")
        table = ("| 파일 | 줄 | 판정 | 종류 | 이유 |\n|---|---|---|---|---|\n"
                 "| M1/pr-7-state.md | 3 | 지움 | 끝난 작업 상태 | PR #7 머지됨 (앞부분 근거) |\n"
                 "| config/CLAUDE.md | 5 | 고침 | 상속 | 라우팅 절이 하위 에이전트에도 읽힌다 |\n"
                 "| M1/go.md | 3 | 옮김 | 전역 승격 | 모든 레포에 해당 |\n")
        write(os.path.join(a, "U2.out"), json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": table}, ensure_ascii=False))
        write(os.path.join(a, "U2.done"), json.dumps({"unit": "U2", "exit": 0, "producer": "rubric-model"}))

    def test_skeleton_and_rebuild(self):
        code, out = run("draft.py", "skeleton", "--run", self.r)
        self.assertEqual(code, 0, out)
        items = {i["id"]: i for i in map(json.loads, open(os.path.join(self.r, "items.jsonl")))}
        acts = sorted((i["action"], i["file"].split("/")[-1], "lines" in i) for i in items.values())
        self.assertIn(("지움", "pr-7-state.md", False), acts, "finished work: the whole file")
        self.assertIn(("합침", "go.md", False), acts, "promotion: merged into the global file")
        self.assertIn(("지움", "CLAUDE.md", True), acts, "the official remove at its line")
        code, out = run("draft.py", "apply", "--run", self.r)
        self.assertEqual(code, 0, out)
        d = os.path.join(self.r, "draft")
        g = open(os.path.join(d, "config/CLAUDE.md")).read()
        self.assertIn("## 라우팅 (메인 세션에만)", g, "the scope mark goes on the section heading")
        self.assertNotIn("불확실하면 묻는다", g)
        self.assertIn("- 계획된 단계는 묻지 말고 진행", g)
        self.assertFalse(os.path.exists(os.path.join(d, M + "pr-7-state.md")))
        self.assertFalse(os.path.exists(os.path.join(d, M + "go.md")))
        idx = open(os.path.join(d, M + "MEMORY.md")).read()
        self.assertNotIn("pr-7-state", idx)
        self.assertNotIn("gone.md", idx, "index lines to missing files go too")
        write(os.path.join(self.r, "items-edits.jsonl"), json.dumps({"id": "S001", "drop": True}) + "\n")
        run("draft.py", "apply", "--run", self.r)
        self.assertEqual(len(list(open(os.path.join(self.r, "items.jsonl")))), len(items) - 1, "edits merge into the items")
        self.assertTrue(os.path.exists(os.path.join(self.r, "items-edits.jsonl.merged")))


if __name__ == "__main__":
    unittest.main()
