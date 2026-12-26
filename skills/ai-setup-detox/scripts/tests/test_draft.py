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


    def test_rebuild_twice_still_deletes_whole_files(self):
        """Seen in the 7th run: check's fill gave whole-file items fragment ids, so the next rebuild kept the files."""
        run("draft.py", "skeleton", "--run", self.r)
        d = os.path.join(self.r, "draft")
        for _ in range(2):
            code, out = run("draft.py", "apply", "--run", self.r)
            self.assertEqual(code, 0, out)
            code, out = run("ledger.py", "fill", "--run", self.r, "--items", os.path.join(self.r, "items.jsonl"), "--after", d)
            self.assertEqual(code, 0, out)
        code, out = run("draft.py", "apply", "--run", self.r)
        self.assertFalse(os.path.exists(os.path.join(d, M + "pr-7-state.md")), "a whole-file 지움 deletes the file on every rebuild")
        self.assertFalse(os.path.exists(os.path.join(d, M + "go.md")), "a whole-file 합침 removes the source on every rebuild")
        self.assertEqual(open(os.path.join(d, "config/CLAUDE.md")).read().count("- 계획된 단계는 묻지 말고 진행"), 1,
                         "the merged line is added once, not once per rebuild")


    def test_item_covering_every_fragment_is_whole_file(self):
        """Items written before the «whole» mark (or by hand) list every fragment id of the file: still a file delete."""
        ids = [u["uid"] for u in map(json.loads, open(os.path.join(self.r, "units-src.jsonl"))) if u["file"] == M + "pr-7-state.md"]
        write(os.path.join(self.r, "items.jsonl"), json.dumps({"id": "P1", "action": "지움", "file": M + "pr-7-state.md", "units": ids,
                                                               "effect": "e", "evidence": [{"type": "ai-judgment", "note": "n"}]}) + "\n")
        code, out = run("draft.py", "apply", "--run", self.r)
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(self.r, "draft", M + "pr-7-state.md")))

    def test_undoing_a_delete_brings_its_index_line_back(self):
        """Review #9: the last draft's index (already without the deleted file's line) was kept as «your rewrite»."""
        run("draft.py", "skeleton", "--run", self.r)
        merge = next(i["id"] for i in map(json.loads, open(os.path.join(self.r, "items.jsonl"))) if i["file"].endswith("go.md"))
        write(os.path.join(self.r, "items-edits.jsonl"), json.dumps({"id": merge, "drop": True}) + "\n")  # keep one index line alive
        run("draft.py", "apply", "--run", self.r)
        idx = os.path.join(self.r, "draft", M + "MEMORY.md")
        self.assertNotIn("pr-7-state", open(idx).read())
        self.assertIn("go.md", open(idx).read())
        sid = next(i["id"] for i in map(json.loads, open(os.path.join(self.r, "items.jsonl"))) if i["file"].endswith("pr-7-state.md"))
        write(os.path.join(self.r, "items-edits.jsonl"), json.dumps({"id": sid, "drop": True}) + "\n")
        run("draft.py", "apply", "--run", self.r)
        self.assertTrue(os.path.exists(os.path.join(self.r, "draft", M + "pr-7-state.md")))
        self.assertIn("pr-7-state", open(idx).read(), "the file is back, so is its index line")

    def test_a_failed_rebuild_keeps_your_edits(self):
        """Review #12: edits were renamed to .merged before the rebuild, so a failure lost them."""
        write(os.path.join(self.r, "items.jsonl"), json.dumps({"id": "P1", "action": "고침", "file": "config/CLAUDE.md", "lines": [5, 5],
                                                               "new": "작업은 직접 한다.", "effect": "e", "evidence": []}) + "\n")
        edits = write(os.path.join(self.r, "items-edits.jsonl"), json.dumps({"id": "P1", "new": "작업은 직접 한다!"}) + "\n")
        os.chmod(os.path.join(self.r, "snap", "config"), 0o000)  # the rebuild cannot read the frozen copy
        try:
            code, out = run("draft.py", "apply", "--run", self.r)
        finally:
            os.chmod(os.path.join(self.r, "snap", "config"), 0o755)
        self.assertNotEqual(code, 0)
        self.assertTrue(os.path.exists(edits), "your edits are still there to retry")
        self.assertEqual(json.loads(open(os.path.join(self.r, "items.jsonl")).readline())["new"], "작업은 직접 한다.", "items unchanged")

    def test_moving_an_item_to_other_lines_takes_effect(self):
        """Review #13: an edit to «lines» kept the old units, so the old lines were still deleted."""
        write(os.path.join(self.r, "items.jsonl"), json.dumps({"id": "P1", "action": "지움", "file": "config/CLAUDE.md", "lines": [7, 7],
                                                               "effect": "e", "evidence": [{"type": "ai-judgment", "note": "n"}]}) + "\n")
        run("draft.py", "apply", "--run", self.r)
        run("ledger.py", "fill", "--run", self.r, "--items", os.path.join(self.r, "items.jsonl"), "--after", os.path.join(self.r, "draft"))
        write(os.path.join(self.r, "items-edits.jsonl"), json.dumps({"id": "P1", "lines": [8, 8]}) + "\n")
        run("draft.py", "apply", "--run", self.r)
        g = open(os.path.join(self.r, "draft", "config/CLAUDE.md")).read()
        self.assertIn("불확실하면 묻는다", g, "line 7 is no longer deleted")
        self.assertNotIn("설명은 쉽게", g, "line 8 is")

    def test_holding_the_index_repair_still_builds_the_approved_tree(self):
        """Recheck #3: with the index repair held, the approved-only tree still changed the index, so coverage refused."""
        run("draft.py", "skeleton", "--run", self.r)
        run("draft.py", "apply", "--run", self.r)
        I = os.path.join(self.r, "items.jsonl")
        run("ledger.py", "index-fix", "--run", self.r, "--before", os.path.join(self.r, "snap"), "--after", os.path.join(self.r, "draft"),
            "--out", os.path.join(self.r, "items-index.jsonl"))
        rows = [json.loads(l) for l in open(I)] + [json.loads(l) for l in open(os.path.join(self.r, "items-index.jsonl"))]
        write(I, "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
        run("ledger.py", "fill", "--run", self.r, "--items", I, "--after", os.path.join(self.r, "draft"))
        import hashlib
        st = {x["id"]: ("hold" if x.get("kind") == "index-repair" else "approve") for x in rows}
        ap = write(os.path.join(self.r, "approvals.json"), json.dumps({"items_sha256": hashlib.sha256(open(I, "rb").read()).hexdigest(), "status": st}))
        out_d = os.path.join(self.r, "draft-approved")
        code, out = run("draft.py", "apply", "--run", self.r, "--approvals", ap, "--out", out_d)
        self.assertEqual(code, 0, out)
        self.assertIn("index repair not approved", out, "the dangling index lines are named")
        self.assertEqual(open(os.path.join(out_d, M + "MEMORY.md")).read(), open(os.path.join(self.r, "snap", M + "MEMORY.md")).read())
        code, out = run("ledger.py", "coverage", "--run", self.r, "--items", I, "--before", os.path.join(self.r, "snap"), "--after", out_d,
                        "--approvals", ap)
        self.assertEqual(code, 0, out)

    def test_repo_rule_in_a_global_file_is_generalized_here(self):
        """8th run (A1): «move it to that repo» became «needs dest» and then «outside». The global line is fixed here."""
        table = ("| 파일 | 줄 | 판정 | 종류 | 이유 |\n|---|---|---|---|---|\n"
                 "| config/CLAUDE.md | 5 | 옮김 | 한 레포 사정이 전역에 | 특정 레포의 규칙이다. 그 레포 CLAUDE.md로 옮긴다 |\n")
        write(os.path.join(self.r, "audit", "U2.out"), json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": table}, ensure_ascii=False))
        run("draft.py", "skeleton", "--run", self.r)
        it = next(i for i in map(json.loads, open(os.path.join(self.r, "items.jsonl"))) if i.get("lines") == [5, 5])
        self.assertEqual(it["action"], "고침")
        self.assertEqual(it.get("needs"), "new", "the general wording is the conductor's to write")
        self.assertIn("move_note", it, "where the repo-specific part belongs is kept as a note")

    def test_scope_mark_uses_the_heading_the_check_spelled_out(self):
        """8th run (A9): the mark went on the old heading, the conductor rewrote the heading and lost the mark."""
        write(os.path.join(self.r, "snap", "config/CLAUDE.md"), "# rules\n\n## 라우팅 (자동 적용 — 적극적)\n\n작업은 전문가에게 맡긴다.\n")
        run("ledger.py", "units", "--root", os.path.join(self.r, "snap"), "--out", os.path.join(self.r, "units-src.jsonl"))
        table = ("| 파일 | 줄 | 판정 | 종류 | 이유 |\n|---|---|---|---|---|\n"
                 "| config/CLAUDE.md | 3 | 고침 | 상속 | 제목을 `## 라우팅 (메인 세션에만)`으로 바꾸고 «자동 적용 — 적극적»을 지운다 |\n")
        write(os.path.join(self.r, "audit", "U2.out"), json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": table}, ensure_ascii=False))
        write(os.path.join(self.r, "audit", "findings.jsonl"), "")
        run("draft.py", "skeleton", "--run", self.r)
        it = next(i for i in map(json.loads, open(os.path.join(self.r, "items.jsonl"))) if i.get("lines") == [3, 3])
        self.assertEqual(it["new"], "## 라우팅 (메인 세션에만)")

    def test_pressure_row_that_asks_for_more_needs_words(self):
        """8th run (A7): only the pressure word was taken out; «…도 지운다» in the same row was dropped."""
        write(os.path.join(self.r, "snap", "config/CLAUDE.md"), "# rules\n\ndescription: PROACTIVELY 사용. 해석을 모두 제시하며 정한다.\n")
        run("ledger.py", "units", "--root", os.path.join(self.r, "snap"), "--out", os.path.join(self.r, "units-src.jsonl"))
        table = ("| 파일 | 줄 | 판정 | 종류 | 이유 |\n|---|---|---|---|---|\n"
                 "| config/CLAUDE.md | 3 | 고침 | 위임 압박 | «PROACTIVELY 사용»을 지운다. «해석을 모두 제시하며»도 같은 이유로 지운다 |\n")
        write(os.path.join(self.r, "audit", "U2.out"), json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": table}, ensure_ascii=False))
        write(os.path.join(self.r, "audit", "findings.jsonl"), "")
        run("draft.py", "skeleton", "--run", self.r)
        it = next(i for i in map(json.loads, open(os.path.join(self.r, "items.jsonl"))) if i.get("lines") == [3, 3])
        self.assertEqual(it.get("needs"), "new")
        self.assertNotIn("new", it)

    def test_merge_plan_turns_the_index_question_into_items(self):
        """8th run (A5): «merge similar topic files?» was a loose question; approving «권장안대로» could not change items.
        Now the script proposes the merges as items carrying the question (approve = merge, 보류 = keep)."""
        import datetime
        snap = os.path.join(self.r, "snap")
        idx = ["- [st](pr-7-state.md) — PR #7 머지 현황", "- [go](go.md) — 계획된 단계는 묻지 말고 진행"]
        man = json.load(open(os.path.join(self.r, "snap.json")))
        for i in range(4):
            n = f"release-file-rule-{i}"
            write(os.path.join(snap, M + n + ".md"), f"---\nname: {n}\ndescription: 릴리즈 파일 규칙 {i}\nmetadata:\n  type: feedback\n---\n릴리즈 파일 규칙 {i}의 본문이다.\n")
            man[M + n + ".md"] = {"sha256": "x", "live": "/nowhere", "editable": True, "owner": "user", "kind": "memory-topic"}
            idx.append(f"- [{n}]({n}.md) — 릴리즈 파일 규칙 {i}에 관한 꽤 긴 설명을 여기에 적어 둔다 " + "글자 " * 12)
        write(os.path.join(snap, M + "MEMORY.md"), "\n".join(idx) + "\n")
        write(os.path.join(snap, M + "go.md"), open(os.path.join(snap, M + "go.md")).read() + "\n관련: [[release-file-rule-2]]\n")
        json.dump(man, open(os.path.join(self.r, "snap.json"), "w"))
        run("ledger.py", "units", "--root", snap, "--out", os.path.join(self.r, "units-src.jsonl"))
        lim = write(os.path.join(self.r, "limits.json"), json.dumps({"checked_on": datetime.date.today().isoformat(),
                    "values": {"memory_index_max_lines": 200, "memory_index_max_bytes": 600}}))
        write(os.path.join(self.r, "items.jsonl"), "")
        run("draft.py", "apply", "--run", self.r)
        code, out = run("draft.py", "merge-plan", "--run", self.r, "--limits", lim)
        self.assertEqual(code, 0, out)
        edits = [json.loads(l) for l in open(os.path.join(self.r, "items-edits.jsonl"))]
        merges = [e for e in edits if e["action"] == "합침"]
        self.assertTrue(merges and all(e.get("question") and e.get("whole") for e in merges), edits)
        self.assertEqual({e["dest"] for e in merges}, {M + "release-file-rule-0.md"}, "one leader per topic")
        self.assertTrue(any(e["action"] == "고침" and "[[release-file-rule-0]]" in e["new"] for e in edits), "and the link to a merged file")
        run("draft.py", "apply", "--run", self.r)
        d = os.path.join(self.r, "draft")
        self.assertFalse(os.path.exists(os.path.join(d, M + "release-file-rule-1.md")))
        self.assertIn("릴리즈 파일 규칙 3의 본문이다.", open(os.path.join(d, M + "release-file-rule-0.md")).read())
        self.assertNotIn("release-file-rule-1", open(os.path.join(d, M + "MEMORY.md")).read())
        self.assertIn("[[release-file-rule-0]]", open(os.path.join(d, M + "go.md")).read(), "links to a merged file follow it to its new home")
        I = os.path.join(self.r, "items.jsonl")
        run("ledger.py", "fill", "--run", self.r, "--items", I, "--after", d)
        code, out = run("ledger.py", "coverage", "--run", self.r, "--items", I, "--before", snap, "--after", d)
        self.assertNotIn("unsourced", out, out)
        self.assertNotIn("no fate", out, out)

    def test_index_worksheet_and_checked_answers(self):
        """The index rewrite goes through a worksheet (only the lines that must shrink) and a checked apply."""
        import datetime
        lim = limits(self.r)
        d = os.path.join(self.r, "draft")
        os.system(f"rm -rf '{d}'; cp -R '{os.path.join(self.r, 'snap')}' '{d}'")
        long = "계획된 단계는 묻지 말고 진행하되 결과를 보고하고 " + "다음 단계도 같은 방식으로 이어서 처리한다 " * 6
        lines = ["- [go](go.md) — " + long.strip()] + [f"- [t{i}](t{i}.md) — 짧은 설명 {i}" for i in range(5)]
        write(os.path.join(d, M + "MEMORY.md"), "\n".join(lines) + "\n")
        for i in range(5):
            write(os.path.join(d, M + f"t{i}.md"), f"---\nname: t{i}\ndescription: 짧은 설명 {i}\n---\n본문\n")
        json.dump({"checked_on": datetime.date.today().isoformat(), "values": {"memory_index_max_lines": 200, "memory_index_max_bytes": 330}},
                  open(lim, "w"))
        code, out = run("draft.py", "index-sheet", "--run", self.r, "--limits", lim)
        sheet = json.load(open(os.path.join(self.r, "index-sheet.json")))
        self.assertTrue(sheet.get("merge_needed"), "decision 3: under a 90-byte cap, cutting every line is not the answer — ask to merge")
        self.assertEqual(sheet["lines"], [])
        self.assertIn("merge", out)
        json.dump({"checked_on": datetime.date.today().isoformat(), "values": {"memory_index_max_lines": 200, "memory_index_max_bytes": 650}},
                  open(lim, "w"))
        code, out = run("draft.py", "index-sheet", "--run", self.r, "--limits", lim)
        self.assertEqual(code, 0, out)
        sheet = json.load(open(os.path.join(self.r, "index-sheet.json")))
        self.assertGreaterEqual(sheet["lines"][0]["max_bytes"], 90)
        self.assertEqual([x["target"] for x in sheet["lines"]], ["go.md"], "only the lines that must shrink are on the sheet")
        cap = sheet["lines"][0]["max_bytes"]
        ans = os.path.join(self.r, "answers.json")
        json.dump({"go.md": "계획된 단계는 묻지 말고 진행하되"}, open(ans, "w"), ensure_ascii=False)
        code, out = run("draft.py", "index-apply", "--run", self.r, "--answers", ans)
        self.assertIn("cut short", out, "a prefix of the old text is refused")
        json.dump({"go.md": "계획된 단계는 진행하고 결과를 보고"}, open(ans, "w"), ensure_ascii=False)
        code, out = run("draft.py", "index-apply", "--run", self.r, "--answers", ans)
        self.assertIn("lost", out, "dropping «묻지 말고» is refused")
        self.assertIn(long.strip()[:20], open(os.path.join(d, M + "MEMORY.md")).read(), "a refused answer leaves the line as it was")
        good = "계획한 단계는 묻지 않고 진행해 결과를 보고한다"
        self.assertLessEqual(len(good.encode()), cap)
        json.dump({"go.md": good}, open(ans, "w"), ensure_ascii=False)
        code, out = run("draft.py", "index-apply", "--run", self.r, "--answers", ans)
        self.assertEqual(code, 0, out)
        self.assertIn("- [go](go.md) — " + good, open(os.path.join(d, M + "MEMORY.md")).read())


if __name__ == "__main__":
    unittest.main()
