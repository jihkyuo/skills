"""Inventory, lint, proposal and backup refusals — each case is a way a trial run (or a reviewer) broke things."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.helpers import harness, limits, run, tmpdir, transcript, user, write  # noqa: E402

MEM = "projects/-tmp-x/memory"


def common_sha(p):
    import hashlib
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


class Env(unittest.TestCase):
    def setUp(self):
        self.d = tmpdir()
        self.cfg = os.path.join(self.d, "cfg")
        self.run_dir = os.path.join(self.d, "run")
        os.makedirs(self.run_dir)
        write(os.path.join(self.cfg, "CLAUDE.md"), "# rules\n\n- 불확실하면 묻는다.\n- 설명은 쉽게 한다.\n")
        write(os.path.join(self.cfg, "agents", "planner.md"), "---\nname: planner\ndescription: plans\ntools: Read, Grep\n---\n불확실하면 묻는다.\n")
        write(os.path.join(self.cfg, MEM, "MEMORY.md"), "- [go](go.md) — 계획된 단계는 묻지 말고 진행한다.\n")
        write(os.path.join(self.cfg, MEM, "go.md"), "---\nname: go\ndescription: 계획된 단계\n---\n계획된 단계는 묻지 않고 진행한다.\n")
        write(os.path.join(self.cfg, ".env"), "TOKEN=abc\n")
        os.symlink(os.path.join(self.cfg, ".env"), os.path.join(self.cfg, MEM, "notes.md"))
        transcript(os.path.join(self.d, "t", "a.jsonl"), [user("왜 나한테 물어봐", uuid="m1"), user("긴 붙여넣기 " * 400, uuid="m2")])
        self.h = harness(self.d, os.path.join(self.d, "t", "*.jsonl"), self.cfg)
        self.ok("messages.py", "extract", "--harness", self.h, "--out", os.path.join(self.run_dir, "mirror"), "--run", self.run_dir)
        self.ok("inventory.py", "roots", "--harness", self.h, "--run", self.run_dir, "--copy-mode")
        self.ok("inventory.py", "decide", "--run", self.run_dir)
        self.ok("inventory.py", "scan", "--harness", self.h, "--run", self.run_dir)
        self.ok("inventory.py", "contexts", "--harness", self.h, "--run", self.run_dir)
        self.ok("inventory.py", "snap", "--run", self.run_dir)
        limits(self.run_dir)

    def ok(self, *args):
        code, out = run(*args)
        self.assertEqual(code, 0, out)
        return out

    def state(self):
        return json.load(open(os.path.join(self.run_dir, "state.json")))

    def items(self, items):
        p = os.path.join(self.run_dir, "items.json")
        write(p, json.dumps(items, ensure_ascii=False))
        return p

    def proposal(self):
        """Build and «show» the proposal (what the person reads before answering)."""
        code, out = run("propose.py", "build", "--run", self.run_dir)
        return code, out, (open(os.path.join(self.run_dir, "proposal.md")).read() if code == 0 else "")

    def approve(self, answer):
        return run("steps.py", "apply", "--run", self.run_dir, "--approve", answer)


def it(title, *changes, tag="AI 판단"):
    return {"title": title, "why": "w", "effect": "e", "tag": tag, "changes": list(changes)}


G = "config/CLAUDE.md"
GO = "config/" + MEM + "/go.md"
ASK = {"file": G, "old": "- 불확실하면 묻는다.", "new": ""}


class Inventory(Env):
    def test_secret_and_link_to_secret_never_copied(self):
        inv = json.load(open(os.path.join(self.run_dir, "inventory.json")))
        sens = [i for i in inv["items"] if i["sensitive"]]
        self.assertTrue(any(i["rel"].endswith("notes.md") for i in sens), "a link to a secret is secret")
        snapped = json.load(open(os.path.join(self.run_dir, "snap.json")))
        self.assertFalse(any(r.endswith(("notes.md", ".env")) for r in snapped))
        for dp, _, fs in os.walk(self.run_dir):
            for f in fs:
                self.assertNotIn("TOKEN=abc", open(os.path.join(dp, f), errors="ignore").read(), f)

    def test_copy_mode_never_reads_outside_the_copy(self):
        """Review #6: in copy mode «@~/.claude/CLAUDE.md» was followed into the real settings and copied into snap."""
        import subprocess
        home = os.path.join(self.d, "home")
        write(os.path.join(home, ".claude", "CLAUDE.md"), "REAL SETTINGS\n")
        copy = os.path.join(self.d, "copy")
        write(os.path.join(copy, "CLAUDE.md"), "@~/.claude/CLAUDE.md\n@../outside.md\n- copy rule\n")
        write(os.path.join(self.d, "outside.md"), "OUTSIDE\n")
        r = os.path.join(self.d, "run2")
        write(os.path.join(r, "roots.json"), json.dumps({"copy_mode": True, "candidates": []}))
        h = harness(self.d, os.path.join(self.d, "none", "*.jsonl"), copy)
        p_ = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "inventory.py"),
                             "scan", "--harness", h, "--run", r, "--root", copy], capture_output=True, text=True, env=dict(os.environ, HOME=home))
        inv = json.load(open(os.path.join(r, "inventory.json")))
        paths = [it["path"] for it in inv["items"]]
        self.assertFalse(any(x.startswith(home) or x.endswith("outside.md") for x in paths), paths)
        st = json.load(open(os.path.join(r, "state.json")))
        self.assertEqual(st["scope"], "partial", "an import that cannot be followed is a gap")
        self.assertTrue(any("outside the copy" in g["detail"] for g in st["gaps"]), st["gaps"])

    def test_copy_mode_never_follows_a_linked_folder_out(self):
        """Recheck #1: the copy's «projects» was a link to the real one (cp -R keeps links), so real memory was editable."""
        import subprocess
        real = os.path.join(self.d, "real-claude")
        write(os.path.join(real, "projects", "-w", "memory", "MEMORY.md"), "- [a](a.md) — real\n")
        write(os.path.join(real, "projects", "-w", "memory", "a.md"), "REAL MEMORY\n")
        copy = os.path.join(self.d, "copy2")
        write(os.path.join(copy, "CLAUDE.md"), "- copy rule\n")
        os.symlink(os.path.join(real, "projects"), os.path.join(copy, "projects"))
        r = os.path.join(self.d, "run3")
        write(os.path.join(r, "roots.json"), json.dumps({"copy_mode": True, "candidates": []}))
        h = harness(self.d, os.path.join(self.d, "none", "*.jsonl"), copy)
        S = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        subprocess.run([sys.executable, os.path.join(S, "inventory.py"), "scan", "--harness", h, "--run", r, "--root", copy], capture_output=True, text=True)
        inv = json.load(open(os.path.join(r, "inventory.json")))
        mem = [it for it in inv["items"] if "/memory/" in it["rel"]]
        self.assertTrue(mem, "the memory files are listed")
        self.assertFalse(any(it["readable"] or it["editable"] for it in mem), [(it["rel"], it["readable"], it["editable"]) for it in mem])
        subprocess.run([sys.executable, os.path.join(S, "inventory.py"), "snap", "--run", r], capture_output=True, text=True)
        snap = json.load(open(os.path.join(r, "snap.json")))
        self.assertFalse(any(os.path.realpath(m["live"]).startswith(os.path.realpath(real)) for m in snap.values()), snap)
        st = json.load(open(os.path.join(r, "state.json")))
        self.assertEqual(st["scope"], "partial", "files that resolve outside the copy are a gap, not silently skipped")

    def linked_profile(self, target):
        """A profile config root whose top-level «projects» is a link to TARGET; the harness names a home AI folder."""
        prof = os.path.join(self.d, "profile")
        os.makedirs(prof, exist_ok=True)
        write(os.path.join(prof, "CLAUDE.md"), "# p\n\n- 규칙\n")
        os.symlink(target, os.path.join(prof, "projects"))
        home_ai = os.path.join(self.d, "home", ".claude")
        h = harness(self.d, os.path.join(self.d, "t", "*.jsonl"), prof, extra={"home_config_dirs": [home_ai]})
        r = os.path.join(self.d, "run5")
        write(os.path.join(r, "roots.json"), json.dumps({"copy_mode": False, "candidates": []}))
        return h, r, home_ai

    def test_real_mode_link_into_the_home_ai_folder_is_followed_after_a_yes(self):
        """Owner's rule (12-26): a top-level link into the home AI folder is followed — after showing where it really is."""
        import shutil
        home_ai = os.path.join(self.d, "home", ".claude")
        shutil.copytree(os.path.join(self.cfg, "projects"), os.path.join(home_ai, "projects"))
        h, r, _ = self.linked_profile(os.path.join(home_ai, "projects"))
        self.ok("inventory.py", "scan", "--harness", h, "--run", r)
        inv = json.load(open(os.path.join(r, "inventory.json")))
        go = next(it for it in inv["items"] if it["rel"].endswith("memory/go.md"))
        self.assertFalse(go["readable"], "not followed before the person says yes")
        lk = inv["linked_roots"][0]
        self.assertEqual(lk["status"], "needs_confirm")
        self.assertEqual(lk["real"], os.path.realpath(os.path.join(home_ai, "projects")))
        st = json.load(open(os.path.join(r, "state.json")))
        self.assertTrue(any("맞나요" in g["detail"] or "confirm" in g["detail"] for g in st["gaps"]), st["gaps"])
        self.ok("inventory.py", "confirm-links", "--run", r, "--link", lk["link"])
        self.ok("inventory.py", "scan", "--harness", h, "--run", r)
        inv = json.load(open(os.path.join(r, "inventory.json")))
        go = next(it for it in inv["items"] if it["rel"].endswith("memory/go.md"))
        self.assertTrue(go["editable"], "after the yes, it is the config")
        self.assertEqual(inv["linked_roots"][0]["status"], "confirmed")

    def test_real_mode_link_elsewhere_is_not_followed(self):
        """Owner's rule (12-26): a top-level link pointing anywhere but the home AI folder is not followed, with the reason."""
        h, r, _ = self.linked_profile(os.path.join(self.cfg, "projects"))
        self.ok("inventory.py", "scan", "--harness", h, "--run", r)
        inv = json.load(open(os.path.join(r, "inventory.json")))
        self.assertEqual(inv["linked_roots"][0]["status"], "refused")
        go = next(it for it in inv["items"] if it["rel"].endswith("memory/go.md"))
        self.assertFalse(go["readable"])
        self.assertIn("AI", go["why"], "the reason names the rule")
        code, out = run("inventory.py", "confirm-links", "--run", r, "--link", inv["linked_roots"][0]["link"])
        self.assertNotEqual(code, 0, "a yes cannot open a link outside the home AI folder")

    def test_real_mode_reads_but_never_edits_through_a_link_out(self):
        """Recheck #1 (real mode): a linked folder that leads outside the config root is read-only."""
        outside = os.path.join(self.d, "elsewhere")
        write(os.path.join(outside, "x.md"), "---\nname: x\ndescription: d\n---\nbody\n")
        os.symlink(outside, os.path.join(self.cfg, "projects", "-tmp-x", "memory", "linked"))
        os.symlink(os.path.join(outside, "x.md"), os.path.join(self.cfg, "projects", "-tmp-x", "memory", "y.md"))
        r = os.path.join(self.d, "run4")
        write(os.path.join(r, "roots.json"), json.dumps({"copy_mode": False, "candidates": []}))
        self.ok("inventory.py", "scan", "--harness", self.h, "--run", r)
        inv = json.load(open(os.path.join(r, "inventory.json")))
        y = next(it for it in inv["items"] if it["rel"].endswith("y.md"))
        self.assertTrue(y["readable"])
        self.assertFalse(y["editable"], "a file whose real place is outside the config root is never written")

    def test_copy_mode_is_full(self):
        self.assertEqual(self.state()["scope"], "full")

    def test_excluded_repo_makes_partial(self):
        write(os.path.join(self.d, "repo", "AGENTS.md"), "push 전에 묻는다\n")
        self.ok("inventory.py", "roots", "--harness", self.h, "--run", self.run_dir, "--parent", self.d)
        self.assertEqual(self.state()["scope"], "partial", "undecided candidates are gaps")
        self.ok("inventory.py", "decide", "--run", self.run_dir, "--exclude", os.path.join(self.d, "repo"))
        st = self.state()
        self.assertEqual(st["scope"], "partial")
        self.assertFalse(st["may_apply"])

    def test_agent_capability_candidate(self):
        lim = limits(self.run_dir)
        out = self.ok("lint.py", "check", "--root", os.path.join(self.run_dir, "snap"), "--limits", lim,
                      "--contexts", os.path.join(self.run_dir, "contexts.json"))
        self.assertIn("agent told to ask but has no way to ask", out)
        self.assertIn("ask vs proceed", out)


class Lint(Env):
    def test_trial_breakages(self):
        snap = os.path.join(self.run_dir, "snap")
        draft = os.path.join(self.d, "draft")
        os.system(f"cp -R '{snap}' '{draft}'")
        m = os.path.join(draft, "config", MEM)
        write(os.path.join(m, "go.md"), "---\nname: go\ndescription: ## C15 `go.md` (REWRITE, 흡수 1개)\n---\n본문을 이 파일 끝에 그대로 옮긴다.\n[[gone-file]]\n")
        os.remove(os.path.join(m, "MEMORY.md"))
        write(os.path.join(m, "MEMORY.md"), "- [go](go.md) — 계획된 단계는 묻지 말고 진행한다.\n- 예전 메모 planner 참고\n")
        os.remove(os.path.join(draft, "config", "agents", "planner.md"))
        write(os.path.join(m, "x.md"), "---\nname: x\ndescription: x\n---\nplanner 파일을 보라\n")
        code, out = run("lint.py", "check", "--root", draft, "--limits", limits(self.run_dir), "--baseline", snap)
        self.assertEqual(code, 1)
        self.assertIn("working phrase «그대로 옮긴다»", out)
        self.assertIn("description is a heading", out)
        self.assertIn("broken link [[gone-file]]", out)
        self.assertIn("names a deleted file «planner»", out)

    def test_broad_trigger_phrase_is_a_candidate(self):
        """8th run (A10·A11): a second net on always-read files — everyday phrases that switch a heavy mode on."""
        write(os.path.join(self.run_dir, "snap", "config", "CLAUDE.md"),
              "# rules\n\n사용자가 \"다시 봐\", \"정리해줘\" 같은 말을 하면 자동으로 단계별 점검 모드로 전환한다.\n- 설명은 쉽게 한다.\n")
        code, out = run("lint.py", "check", "--root", os.path.join(self.run_dir, "snap"), "--limits", limits(self.run_dir),
                        "--contexts", os.path.join(self.run_dir, "contexts.json"))
        self.assertIn("broad trigger phrase", out)
        self.assertNotIn("broad trigger phrase", out.split("설명은 쉽게")[-1] if "설명은 쉽게" in out else "")

    def test_index_over_80_percent(self):
        m = os.path.join(self.run_dir, "snap", "config", MEM, "MEMORY.md")
        write(m, "".join(f"- [go](go.md) — 줄 {i}입니다.\n" for i in range(170)))
        code, out = run("lint.py", "check", "--root", os.path.join(self.run_dir, "snap"), "--limits", limits(self.run_dir))
        self.assertIn("keep it under 80%", out)


class Proposal(Env):
    def test_meaning_classes_catch_do_not_forms(self):
        """Review #5: «~하지 마라/마세요» and «Avoid» were not negation; «만든다» was «only», «말로» was negation."""
        import common
        cls = common.patterns()["flip_classes"]
        for t in ("가정하지 마라.", "커밋하지 마세요.", "Avoid force-push.", "직접 하지 말 것", "건드리지 마십시오"):
            self.assertIn("negation", common.flips(t, cls), t)
        self.assertNotIn("only", common.flips("새 파일을 만든다.", cls))
        self.assertNotIn("negation", common.flips("말로 설명한다.", cls))
        self.assertIn("only", common.flips("main에만 쓴다.", cls))
        for t in ("권한이 없습니다.", "확인하지 못한다.", "push 안한다.", "그건 안 돼요", "못 쓴다", "You shouldn't push.", "It can't be used.",
                  "This isn't allowed.", "하면 안 된다", "고치지 않았습니다", "쓰지 맙시다", "외부 전송 불가", "Never merge."):
            self.assertIn("negation", common.flips(t, cls), t)
        for t in ("사용자에게 안내한다.", "폴더 안에 둔다.", "잘못된 줄을 고친다.", "안전하게 쓴다.", "말끔하게 정리한다.", "Notes go here."):
            self.assertNotIn("negation", common.flips(t, cls), t)
        self.assertEqual(common.flips("push 금지", cls), common.flips("push 하지 않는다", cls), "금지 → 하지 않는다 keeps the negation")

    def test_ban_line_changes_are_listed_first(self):
        """Owner's rule: an item that deletes or rewrites a «하지 마라» line is set apart at the top of the page."""
        write(os.path.join(self.run_dir, "snap", G), "# rules\n\n- 불확실하면 묻는다.\n- main에는 절대 push하지 않는다.\n- 설명은 쉽게 한다.\n")
        self.items([it("묻기 줄 지움", ASK),
                    it("push 줄 고침", {"file": G, "old": "- main에는 절대 push하지 않는다.", "new": "- 브랜치에서 작업한다."}),
                    it("목차를 지우는 파일", {"file": GO, "delete": True})])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        top = md.index("확인할 것")
        self.assertLess(top, md.index("push 줄 고침"))
        self.assertLess(top, md.index("목차를 지우는 파일"), "a whole-file delete holding «묻지 않고» is a ban change too")
        self.assertLess(md.index("목차를 지우는 파일"), md.index("나머지 항목"))
        self.assertGreater(md.index("묻기 줄 지움"), md.index("나머지 항목"), "«불확실하면 묻는다» holds no ban")
        self.assertIn("«- main에는 절대 push하지 않는다.» → «- 브랜치에서 작업한다.»", md, "the line itself, before and after")
        self.assertIn("### 1. push 줄 고침", md, "numbers follow the page order")
        self.assertIn("[AI 판단]", md)

    def test_a_finished_work_note_is_not_a_ban_delete(self):
        write(os.path.join(self.run_dir, "snap", "config", MEM, "pr-7.md"), "---\nname: pr-7\ndescription: d\nmetadata:\n  type: project\n---\nPR #7 머지됨. 아직 배포하지 않음.\n")
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap["config/" + MEM + "/pr-7.md"] = dict(snap[GO])
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))
        self.items([it("끝난 PR 메모리", {"file": "config/" + MEM + "/pr-7.md", "delete": True})])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        self.assertNotIn("확인할 것", md, "«배포하지 않음» in a status note is not a rule")

    def test_a_kept_ban_line_is_not_flagged(self):
        write(os.path.join(self.run_dir, "snap", G), "# rules\n\n- main에는 push하지 않는다. 늘 확인한다.\n- 설명은 쉽게 한다.\n")
        self.items([it("뒷말만 고침", {"file": G, "old": " 늘 확인한다.", "new": ""})])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        self.assertNotIn("확인할 것", md)

    def test_lines_of_the_frozen_copy_stand_for_their_text(self):
        self.items([it("줄 번호로 지움", {"file": G, "lines": [3, 3]}), it("줄 번호로 고침", {"file": G, "lines": [4], "new": "- 쉬운 말로 쓴다."})])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        self.assertEqual(open(os.path.join(self.run_dir, "draft", G)).read(), "# rules\n\n- 쉬운 말로 쓴다.\n")
        self.assertIn("«- 불확실하면 묻는다.» → 지움", md, "the page shows the text, not the numbers")
        self.items([it("없는 줄", {"file": G, "lines": [40, 41]})])
        code, out, _ = self.proposal()
        self.assertIn("item 1: lines [40, 41] are not in", out)

    def test_added_ban_lines_are_listed_first_too(self):
        """Review: an appended «하지 마라» rule sat among the ordinary items and «전부» wrote it unflagged."""
        self.items([it("평범한 고침", {"file": G, "lines": [4], "new": "- 쉬운 말로 쓴다."}),
                    it("규칙 더함", {"file": G, "append": "- 절대 서브에이전트를 쓰지 마라."}),
                    it("고쳐 쓰며 금지 더함", {"file": GO, "old": "계획된 단계는 묻지 않고 진행한다.", "new": "계획된 단계는 묻지 않고 진행한다.\nmain에만 push한다."})])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        top, rest = md.index("확인할 것"), md.index("나머지 항목")
        self.assertTrue(top < md.index("규칙 더함") < rest, "an added ban rule is on top")
        self.assertTrue(top < md.index("고쳐 쓰며 금지 더함") < rest)
        self.assertGreater(md.index("평범한 고침"), rest)
        self.assertIn("더하는 금지 줄: config/CLAUDE.md «- 절대 서브에이전트를 쓰지 마라.»", md)

    def test_line_ranges_are_one_or_two_numbers(self):
        self.items([it("세 줄", {"file": G, "lines": [3, 4, 5]})])
        code, out, _ = self.proposal()
        self.assertIn("item 1: lines must be [a] or [a, b]", out)

    def test_a_number_only_change_is_still_a_new_error(self):
        """Review: errors were compared with every digit masked, so a new link to note-2 matched an old one to note-1."""
        write(os.path.join(self.run_dir, "snap", "config", MEM, "a.md"), "---\nname: a\ndescription: a\n---\n[[note-1]]\n")
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap["config/" + MEM + "/a.md"] = dict(snap[GO])
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))
        run("lint.py", "check", "--root", os.path.join(self.run_dir, "snap"), "--limits", os.path.join(self.run_dir, "limits.json"),
            "--json", os.path.join(self.run_dir, "lint-before.json"))
        self.items([it("새 링크", {"file": "config/" + MEM + "/a.md", "append": "[[note-2]]"})])
        code, out, md = self.proposal()
        self.assertIn("새 오류 1개", md)

    def test_an_index_that_cannot_be_edited_is_left_alone(self):
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap["config/" + MEM + "/MEMORY.md"]["owner"] = "plugin"
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))
        self.items([it("메모리 지움", {"file": GO, "delete": True})])
        self.proposal()
        self.assertIn("go.md", open(os.path.join(self.run_dir, "draft", "config", MEM, "MEMORY.md")).read())

    def add(self, rel, text):
        write(os.path.join(self.run_dir, "snap", rel), text)
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap[rel] = dict(snap[GO])
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))

    MOVED = ("질문에는 답만 한다.\n**Why:** 질문은 지시가 아니다().\n**How to apply:** 편집하지 않는다.\n"
             "**How to apply:** 순서를 지킨다.\n짧은 확인은 논블로킹 명령으로.의 짝이다.\n1. 하나\n2. 둘\n4. 넷\n3. 셋\n")

    def test_a_move_out_of_memory_deletes_the_memory_file_or_says_why(self):
        """10th run, item 27: lines moved to the global file were cut out of nine memory files that stayed behind."""
        m1 = "config/" + MEM + "/answer-only.md"
        self.add(m1, "---\nname: answer-only\ndescription: d\n---\n질문에는 답만 한다.\n남는 줄\n")
        self.items([it("전역으로 옮김", {"file": G, "append": "- 질문에는 답만 한다."}, {"file": m1, "old": "질문에는 답만 한다.\n", "new": ""})])
        code, out, _ = self.proposal()
        self.assertEqual(code, 2, out)
        self.assertIn("item 1: moves text out of " + m1 + " but keeps the file", out)
        other = "config/" + MEM + "/other.md"
        self.add(other, "---\nname: other\ndescription: o\n---\n관련: [[answer-only]] 참고\n")
        self.items([it("전역으로 옮김", {"file": G, "append": "- 질문에는 답만 한다."}, {"file": m1, "delete": True},
                       {"file": other, "old": " [[answer-only]]", "new": ""})])
        code, out, _ = self.proposal()
        self.assertNotIn("but keeps the file", out, "fixing a link inline in another file is not a move")
        self.items([it("전역으로 옮김", {"file": G, "append": "- 질문에는 답만 한다."}, {"file": m1, "old": "질문에는 답만 한다.\n", "new": ""})])
        items = json.load(open(os.path.join(self.run_dir, "items.json")))
        items[0]["keep_reason"] = "남는 줄은 이 레포 전용이다"
        self.items(items)
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        self.assertIn("남김 이유: 남는 줄은 이 레포 전용이다", md)

    def test_moved_text_that_broke_apart_is_a_new_error(self):
        """10th run, item 27: links stripped to «()», «.의», a «How to apply:» without its rule, lists numbered 1 2 4 3."""
        m1 = "config/" + MEM + "/answer-only.md"
        self.add(m1, "---\nname: answer-only\ndescription: d\n---\n질문에는 답만 한다.\n**Why:** 질문은 지시가 아니다([[go]]).\n")
        self.items([it("전역으로 옮김", {"file": G, "append": self.MOVED}, {"file": m1, "delete": True})])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        for k in ("empty brackets", "starts with «의»", "«How to apply:» right after another", "numbered list jumps 2 → 4", "numbered list jumps 4 → 3"):
            self.assertIn(k, out, k)
        good = ("질문에는 답만 한다.\n**Why:** 질문은 지시가 아니다.\n**How to apply:** 편집하지 않는다.\n보고는 결론 먼저 한다.\n"
                "**How to apply:** 순서를 지킨다.\n1. 하나\n2. 둘\n3. 셋\n4. 넷\n")
        self.items([it("전역으로 옮김", {"file": G, "append": good}, {"file": m1, "delete": True})])
        code, out, md = self.proposal()
        self.assertIn("new errors 0", out, "whole sentences, link text kept, numbers in order")

    def test_a_cut_link_with_a_space_after_the_period_is_caught(self):
        self.items([it("옮김", {"file": G, "append": "- 짧은 확인은 논블로킹으로 한다. 를 보라.\n의 규칙과 한 쌍이다.\n"})])
        code, out, _ = self.proposal()
        self.assertEqual(out.count("a sentence starts with"), 2, out)

    def test_a_conflict_drop_left_elsewhere_in_the_file_is_refused(self):
        write(os.path.join(self.run_dir, "snap", G), "# rules\n\n- 큰 작업은 패널로 돌린다.\n- 위험하면 패널로 돌린다.\n")
        one = it("한쪽만", {"file": G, "lines": [3]})
        one["conflict"] = {"keep": "메모리 쪽", "drop": "패널로 돌린다"}
        self.items([one])
        code, out, _ = self.proposal()
        self.assertIn("item 1: a conflict item removes its «drop» side", out, "the other line still says it")

    def test_a_deleted_list_line_leaves_no_gap_in_the_numbers(self):
        """10th run: planner.md lost its «2.» line and kept 1 3 4 5."""
        self.add("config/agents/steps.md", "---\nname: steps\ndescription: s\n---\n1. 가정을 적는다.\n2. 모두 제시한다.\n3. 기준을 정한다.\n")
        self.items([it("2번 지움", {"file": "config/agents/steps.md", "old": "2. 모두 제시한다.\n", "new": ""})])
        code, out, _ = self.proposal()
        self.assertIn("numbered list jumps 1 → 3", out)
        self.items([it("2번 지우고 번호 다시", {"file": "config/agents/steps.md", "old": "2. 모두 제시한다.\n3. 기준", "new": "2. 기준"})])
        code, out, _ = self.proposal()
        self.assertIn("new errors 0", out)

    def test_an_index_still_over_the_limit_gets_a_per_line_budget(self):
        """10th run: after the deletes the index still left 34 lines unread and no line was rewritten."""
        idx = "config/" + MEM + "/MEMORY.md"
        lines = "".join(f"- [t{i}](t{i}.md) — {'아주 긴 설명이 계속 이어진다 ' * 6}{i}\n" for i in range(150))
        write(os.path.join(self.run_dir, "snap", idx), lines)
        self.items([it("메모리 지움", {"file": GO, "delete": True})])
        code, out, _ = self.proposal()
        self.assertEqual(code, 0, out)
        self.assertIn("index plan", out)
        plan = open(os.path.join(self.run_dir, "index-plan.md")).read()
        self.assertRegex(plan, r"줄마다 \d+바이트 아래")
        self.assertIn("| 1 |", plan, "lines are named by their line in the frozen copy, for a «lines» change")

    def test_a_conflict_item_names_the_side_it_keeps_and_removes_the_other(self):
        """10th run (A12): two verification defaults; the fix rewrote one and both stayed."""
        write(os.path.join(self.run_dir, "snap", G), "# rules\n\n- 큰 작업은 패널로 돌릴까요? 라고 묻는다.\n- 설명은 쉽게 한다.\n")
        both = it("검증 규모 하나로", {"file": G, "old": "- 큰 작업은 패널로 돌릴까요? 라고 묻는다.", "new": "- 큰 작업은 승인된 규모로 패널로 돌릴까요? 라고 묻는다."})
        both["conflict"] = {"keep": "M1/verify-size.md:11 «포크 3»", "drop": "패널로 돌릴까요?"}
        self.items([both])
        code, out, _ = self.proposal()
        self.assertEqual(code, 2, out)
        self.assertIn("item 1: a conflict item removes its «drop» side", out)
        one = it("검증 규모 하나로", {"file": G, "lines": [3]})
        one["conflict"] = {"keep": "M1/verify-size.md:11 «포크 3»", "drop": "패널로 돌릴까요?"}
        self.items([it("평범", {"file": G, "lines": [4], "new": "- 쉬운 말로 쓴다."}), one])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        self.assertLess(md.index("확인할 것"), md.index("검증 규모 하나로"))
        self.assertLess(md.index("검증 규모 하나로"), md.index("나머지 항목"))
        self.assertIn("남길 쪽: M1/verify-size.md:11 «포크 3» · 지울 쪽: «패널로 돌릴까요?»", md)
        self.items([dict(one, conflict={"keep": "", "drop": "x"})])
        code, out, _ = self.proposal()
        self.assertIn("item 1: a conflict item names «keep» and «drop»", out)

    def test_bad_items_are_refused_with_the_reason(self):
        write(os.path.join(self.run_dir, "snap", G), "# rules\n\n- 같은 줄\n- 같은 줄\n")
        self.items([it("두 번 나옴", {"file": G, "old": "- 같은 줄", "new": "x"}),
                    it("없는 글", {"file": G, "old": "없는 글", "new": "x"}),
                    it("남의 파일", {"file": "config/skills/x/SKILL.md", "old": "a", "new": "b"}),
                    dict(it("꼬리표 없음", {"file": GO, "delete": True}), tag="공식"),
                    it("사본 밖에 새 파일", {"file": "../out.md", "create": "x"})])
        code, out, _ = self.proposal()
        self.assertEqual(code, 2)
        for k in ("item 1: «- 같은 줄» is found 2 times", "item 2: «없는 글» is found 0 times", "item 3: config/skills/x/SKILL.md is not in the frozen copy",
                  "item 4: tag must be", "item 5: cannot create"):
            self.assertIn(k, out)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "proposal.json")), "nothing to show, nothing to approve")

    def test_index_line_goes_with_its_file_and_breakages_are_counted(self):
        write(os.path.join(self.run_dir, "snap", "config", MEM, "other.md"), "---\nname: other\ndescription: o\n---\n[[go]] 참고\n")
        self.items([it("끝난 메모리 지움", {"file": GO, "delete": True})])
        code, out, md = self.proposal()
        self.assertEqual(code, 0, out)
        self.assertNotIn("go.md", open(os.path.join(self.run_dir, "draft", "config", MEM, "MEMORY.md")).read(), "the index line went with the file")
        self.assertIn("목차 줄 1개", md)
        self.assertIn("broken link [[go]]", out, "a link left in another file is a new error the conductor must fix")
        self.assertIn("새 오류 1개", md)


class Backup(Env):
    def setUp(self):
        super().setUp()
        self.ok("backup.py", "snapshot", "--run", self.run_dir)

    def shown(self, *items):
        self.items(list(items))
        code, out, _ = self.proposal()
        self.assertEqual(code, 0, out)

    def test_nothing_is_written_before_an_answer(self):
        self.shown(it("묻기 줄 지움", ASK))
        code, out = run("backup.py", "apply", "--run", self.run_dir)
        self.assertEqual(code, 4, out)
        self.assertIn("no approval", out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_none_writes_nothing_and_a_bad_answer_is_asked_again(self):
        self.shown(it("묻기 줄 지움", ASK))
        code, out = self.approve("안 함")
        self.assertEqual(code, 0, out)
        self.assertIn("nothing applied", out)
        code, out = self.approve("1번이랑 아마 2번")
        self.assertEqual(code, 2, out)
        code, out = self.approve("7")
        self.assertEqual(code, 2, out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_zero_is_not_a_number_on_the_page(self):
        """Review: «0» became index -1 and applied the last item."""
        self.shown(it("묻기 줄 지움", ASK), it("메모리 지움", {"file": GO, "delete": True}))
        code, out = self.approve("0")
        self.assertEqual(code, 2, out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())
        self.assertTrue(os.path.exists(os.path.join(self.cfg, MEM, "go.md")))

    def test_a_refused_approval_cannot_be_applied_later(self):
        """Review: approved.json was written before the lint guard, and backup.py apply then wrote the breaking set."""
        write(os.path.join(self.run_dir, "snap", "config", MEM, "other.md"), "---\nname: other\ndescription: o\n---\n[[go]] 참고\n")
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap["config/" + MEM + "/other.md"] = dict(snap[GO])
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))
        self.shown(it("메모리 지움", {"file": GO, "delete": True}))
        self.assertEqual(self.approve("전부")[0], 4)
        code, out = run("backup.py", "apply", "--run", self.run_dir)
        self.assertEqual(code, 4, out)
        self.assertTrue(os.path.exists(os.path.join(self.cfg, MEM, "go.md")))

    def test_a_failed_backup_is_taken_again(self):
        """Review: a half-made backup folder blocked every later apply («no backup yet» forever)."""
        import shutil
        shutil.rmtree(os.path.join(self.run_dir, "backup"))
        os.makedirs(os.path.join(self.run_dir, "backup", "files"))
        self.shown(it("묻기 줄 지움", ASK))
        code, out = self.approve("전부")
        self.assertEqual(code, 0, out)
        self.assertNotIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_a_second_apply_says_it_was_applied(self):
        """10th run: the conductor called apply twice; it was refused only by a hash mismatch deep inside."""
        self.shown(it("묻기 줄 지움", ASK))
        self.ok("steps.py", "apply", "--run", self.run_dir, "--approve", "전부")
        code, out = self.approve("전부")
        self.assertEqual(code, 2, out)
        self.assertIn("applied already", out)
        self.ok("backup.py", "restore", "--run", self.run_dir, "--apply")
        self.assertNotIn("applied already", self.approve("전부")[1], "after an undo it may apply again")

    def test_changed_items_need_a_new_proposal(self):
        self.shown(it("묻기 줄 지움", ASK))
        self.items([it("묻기 줄 지움", ASK), it("몰래 더함", {"file": GO, "delete": True})])
        code, out = self.approve("전부")
        self.assertEqual(code, 2, out)
        self.assertIn("changed since the proposal", out)
        self.assertTrue(os.path.exists(os.path.join(self.cfg, MEM, "go.md")))

    def test_an_approval_does_not_carry_over_to_changed_items(self):
        self.shown(it("묻기 줄 지움", ASK))
        self.ok("steps.py", "apply", "--run", self.run_dir, "--approve", "안 함")
        self.items([it("다른 항목", {"file": GO, "delete": True})])
        code, out = run("backup.py", "apply", "--run", self.run_dir)
        self.assertEqual(code, 4, out)
        self.assertIn("changed after the proposal", out)

    def test_only_the_approved_numbers_are_written(self):
        self.shown(it("묻기 줄 지움", ASK), it("메모리 지움", {"file": GO, "delete": True}))
        code, out = self.approve("1")
        self.assertEqual(code, 0, out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read(), "number 1 on the page is the delete (it holds a ban line)")
        self.assertFalse(os.path.exists(os.path.join(self.cfg, MEM, "go.md")))
        self.assertNotIn("go.md", open(os.path.join(self.cfg, MEM, "MEMORY.md")).read(), "its index line went too")
        self.assertIn("deleted  " + GO, out)
        self.assertIn("restore --run", out, "the undo command is shown")

    def test_a_partial_check_never_applies(self):
        self.shown(it("묻기 줄 지움", ASK))
        import common
        st = self.state()
        st["gaps"].append({"kind": "repo", "detail": "x", "source": "test"})
        common.save_state(self.run_dir, st)
        code, out = self.approve("전부")
        self.assertEqual(code, 4, out)
        self.assertIn("never applies", out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_apply_never_writes_outside_the_config_root(self):
        """Recheck #1 (defense in depth): a live path that really sits outside the config root is refused before writing."""
        import shutil
        outside = os.path.join(self.d, "outside")
        os.makedirs(outside)
        shutil.copy(os.path.join(self.cfg, "CLAUDE.md"), os.path.join(outside, "CLAUDE.md"))
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap[G]["live"] = os.path.join(outside, "CLAUDE.md")
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))
        shutil.rmtree(os.path.join(self.run_dir, "backup"))
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        self.shown(it("묻기 줄 지움", ASK))
        code, out = self.approve("전부")
        self.assertNotEqual(code, 0, out)
        self.assertIn("outside", out)
        self.assertIn("불확실하면", open(os.path.join(outside, "CLAUDE.md")).read())

    def test_restore_reverts_only_what_apply_wrote_and_only_if_unchanged(self):
        """Review #7: restore overwrote every backed-up file that differed, including later good edits."""
        self.shown(it("묻기 줄 지움", ASK))
        self.ok("steps.py", "apply", "--run", self.run_dir, "--approve", "전부")
        later = write(os.path.join(self.cfg, MEM, "go.md"), "---\nname: go\ndescription: 계획된 단계\n---\n나중에 고친 정상 수정\n")
        code, out = run("backup.py", "restore", "--run", self.run_dir)
        self.assertIn("dry run", out, "without --apply it only shows what would change")
        self.assertNotIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())
        self.ok("backup.py", "restore", "--run", self.run_dir, "--apply")
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read(), "the file apply wrote comes back")
        self.assertIn("나중에 고친 정상 수정", open(later).read(), "a file apply never wrote is left alone")
        self.assertTrue(os.path.exists(os.path.join(self.cfg, ".env")))
        self.ok("backup.py", "apply", "--run", self.run_dir)
        write(os.path.join(self.cfg, "CLAUDE.md"), "# rules\n\n- 적용 뒤 사람이 또 고침\n")
        code, out = run("backup.py", "restore", "--run", self.run_dir, "--apply")
        self.assertIn("not overwritten", out, "a file changed after apply is reported, not overwritten")
        self.assertIn("적용 뒤 사람이 또 고침", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_backup_is_private(self):
        self.assertEqual(os.stat(os.path.join(self.run_dir, "backup", "files", G)).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(os.path.join(self.run_dir, "backup")).st_mode & 0o777, 0o700)

    def test_delete_target_changed_is_refused_before_writing(self):
        """Review #11: a file to delete that changed since the copy was skipped silently and counted as deleted."""
        self.shown(it("메모리 지움", {"file": GO, "delete": True}))
        write(os.path.join(self.cfg, MEM, "go.md"), "---\nname: go\ndescription: 계획된 단계\n---\n그사이 바뀜\n")
        code, out = self.approve("전부")
        self.assertNotEqual(code, 0, out)
        self.assertIn("changed since the frozen copy", out)
        self.assertIn("그사이 바뀜", open(os.path.join(self.cfg, MEM, "go.md")).read())

    def test_apply_refuses_when_live_changed(self):
        self.shown(it("묻기 줄 지움", ASK))
        write(os.path.join(self.cfg, "CLAUDE.md"), "edited by another session\n")
        code, out = self.approve("전부")
        self.assertNotEqual(code, 0, out)
        self.assertIn("changed since the frozen copy", out)
        self.assertEqual(open(os.path.join(self.cfg, "CLAUDE.md")).read(), "edited by another session\n")

    def test_apply_rolls_back_on_any_error(self):
        """Review #10: only RuntimeError rolled back; an OS error or Ctrl-C left half-written files."""
        self.shown(it("묻기 줄 지움", ASK), it("메모리 고침", {"file": GO, "old": "계획된 단계는 묻지 않고 진행한다.", "new": "진행한다."}))
        os.chmod(os.path.join(self.cfg, MEM), 0o500)  # the memory write fails with a permission error
        try:
            code, out = self.approve("전부")
        finally:
            os.chmod(os.path.join(self.cfg, MEM), 0o755)
        self.assertNotEqual(code, 0, out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read(), "the first file is put back")

    def test_apply_keeps_file_permissions(self):
        """A reviewer saw a 644 file come back 600 after apply (the temp file's mode replaced the original)."""
        live = os.path.join(self.cfg, "CLAUDE.md")
        os.chmod(live, 0o644)
        self.shown(it("묻기 줄 지움", ASK))
        self.ok("steps.py", "apply", "--run", self.run_dir, "--approve", "전부")
        self.assertNotIn("불확실하면", open(live).read())
        self.assertEqual(os.stat(live).st_mode & 0o777, 0o644)

    def test_apply_refuses_new_breakage(self):
        """The copy must not break: approved items that leave a link to a deleted file are not written."""
        write(os.path.join(self.cfg, MEM, "other.md"), "---\nname: other\ndescription: o\n---\n[[go]] 참고\n")
        write(os.path.join(self.run_dir, "snap", "config", MEM, "other.md"), "---\nname: other\ndescription: o\n---\n[[go]] 참고\n")
        self.shown(it("메모리 지움", {"file": GO, "delete": True}))
        code, out = self.approve("전부")
        self.assertEqual(code, 4, out)
        self.assertIn("would add machine-check errors", out)
        self.assertTrue(os.path.exists(os.path.join(self.cfg, MEM, "go.md")))


class Units(Env):
    """A unit that failed, ran out of budget, or never ran is a gap: scope partial, nothing applies."""

    def done(self, name, unit, exit_code, result):
        a = os.path.join(self.run_dir, "audit")
        write(os.path.join(a, name + ".out"), json.dumps(result))
        write(os.path.join(a, name + ".done"), json.dumps({"unit": unit, "exit": exit_code, "producer": "rubric-model"}))

    def test_failed_and_missing_units_are_gaps(self):
        self.ok("inventory.py", "units", "--run", self.run_dir)
        us = [u["id"] for u in json.load(open(os.path.join(self.run_dir, "units.json")))]
        self.assertGreaterEqual(len(us), 1)
        self.assertEqual(self.state()["scope"], "partial", "units that have not run yet are gaps")
        import time
        for u in us:
            self.done(u, u, 0, {"subtype": "success", "is_error": False, "result": "ok"})
        self.ok("runner.py", "gaps", "--run", self.run_dir)
        self.assertEqual(self.state()["scope"], "full")
        time.sleep(1.1)
        self.done(us[0] + "-again", us[0], 1, {"subtype": "error_max_budget_usd", "is_error": True})
        out = self.ok("runner.py", "gaps", "--run", self.run_dir)
        st = self.state()
        self.assertEqual(st["scope"], "partial", "a budget cut is a gap even though the state said full")
        self.assertFalse(st["may_apply"])
        self.assertIn("error_max_budget_usd", out)
        time.sleep(1.1)
        self.done(us[0] + "-third", us[0], 0, {"subtype": "success", "is_error": True})
        self.ok("runner.py", "gaps", "--run", self.run_dir)
        self.assertEqual(self.state()["scope"], "partial", "is_error in the result is a failure even with exit 0")

    def test_apply_recomputes_gaps(self):
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        self.ok("inventory.py", "units", "--run", self.run_dir)
        st = self.state()
        st["gaps"], st["scope"], st["may_apply"] = [], "full", True   # a stale state that claims full
        json.dump(st, open(os.path.join(self.run_dir, "state.json"), "w"))
        code, out = run("backup.py", "apply", "--run", self.run_dir)
        self.assertEqual(code, 4, out)
        self.assertIn("never applies", out)

    def test_reaudit_gaps_do_not_block_apply(self):
        self.ok("inventory.py", "units", "--run", self.run_dir)
        for u in json.load(open(os.path.join(self.run_dir, "units.json"))):
            self.done(u["id"], u["id"], 0, {"subtype": "success", "is_error": False})
        after = os.path.join(self.d, "after")
        os.system(f"cp -R '{os.path.join(self.run_dir, 'snap')}' '{after}'")
        write(os.path.join(after, "config", MEM, "go.md"), "---\nname: go\ndescription: x\n---\n바뀜\n")
        self.ok("inventory.py", "reaudit", "--run", self.run_dir, "--after", after)
        st = self.state()
        self.assertEqual(st["scope"], "full", "a re-audit that has not run yet does not block the apply")
        self.assertTrue(st["reaudit_gaps"], "but it is still reported")

    def test_triage_inlines_only_flagged_memory_and_records_the_rest(self):
        write(os.path.join(self.run_dir, "snap", "config", MEM, "pr-77-state.md"),
              "---\nname: pr-77-state\ndescription: PR #77 머지됨 (2026-01-02)\n---\n현황: 끝\n" + "자세한 줄\n" * 30)
        write(os.path.join(self.run_dir, "snap", "config", MEM, "ask-rule.md"),
              "---\nname: ask-rule\ndescription: 묻기\nmetadata:\n  type: feedback\n---\n계획된 일은 묻지 말고 진행한다.\n")
        man = json.load(open(os.path.join(self.run_dir, "snap.json")))
        for n in ("pr-77-state.md", "ask-rule.md"):
            man["config/" + MEM + "/" + n] = {"sha256": "x", "live": "/nowhere", "editable": True, "owner": "user", "kind": "memory-topic"}
        json.dump(man, open(os.path.join(self.run_dir, "snap.json"), "w"))
        out = self.ok("inventory.py", "units", "--run", self.run_dir)
        us = json.load(open(os.path.join(self.run_dir, "units.json")))
        self.assertEqual([u["id"] for u in us], ["U1", "U2"], out)
        tri = json.load(open(os.path.join(self.run_dir, "triage.json")))
        self.assertEqual(tri["config/" + MEM + "/ask-rule.md"]["read"], "full", "a feedback rule on an always-read topic is a conflict candidate")
        self.assertEqual(tri["config/" + MEM + "/pr-77-state.md"]["read"], "head")
        self.assertEqual(tri["config/" + MEM + "/go.md"]["read"], "none")
        p = open(os.path.join(self.run_dir, "audit", "U2.prompt")).read()
        self.assertIn("계획된 일은 묻지 말고", p)
        self.assertNotIn("자세한 줄\n자세한 줄", p, "a head-only file is not inlined whole")
        self.assertIn("M1/go.md", p, "files left out are named in the prompt")
        st = self.state()
        self.assertIn("config/" + MEM + "/go.md", st["unread"]["none"])
        self.assertEqual(st["scope"], "partial", "units not run yet are gaps; unread files are not")

    def test_reaudit_only_changed_files(self):
        self.ok("inventory.py", "units", "--run", self.run_dir)
        after = os.path.join(self.d, "after")
        os.system(f"cp -R '{os.path.join(self.run_dir, 'snap')}' '{after}'")
        write(os.path.join(after, "config", MEM, "go.md"), "---\nname: go\ndescription: x\n---\n바뀜\n")
        out = self.ok("inventory.py", "reaudit", "--run", self.run_dir, "--after", after)
        rs = [u for u in json.load(open(os.path.join(self.run_dir, "units.json"))) if u.get("reaudit_of")]
        self.assertEqual(len(rs), 1, out)
        self.assertEqual(rs[0]["files"], ["config/" + MEM + "/go.md"])

if __name__ == "__main__":
    unittest.main()
