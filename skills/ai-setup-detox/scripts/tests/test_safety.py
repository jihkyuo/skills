"""Inventory, lint, ledger and backup refusals — each case is a way the trial run (or a reviewer) broke things."""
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
        self.ok("ledger.py", "units", "--root", os.path.join(self.run_dir, "snap"), "--out", os.path.join(self.run_dir, "units-src.jsonl"))
        self.units = [json.loads(l) for l in open(os.path.join(self.run_dir, "units-src.jsonl"))]

    def ok(self, *args):
        code, out = run(*args)
        self.assertEqual(code, 0, out)
        return out

    def uid(self, file_end, text):
        return next(u for u in self.units if u["file"].endswith(file_end) and text in u["text"])

    def state(self):
        return json.load(open(os.path.join(self.run_dir, "state.json")))

    def items(self, items):
        p = os.path.join(self.run_dir, "items.jsonl")
        write(p, "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items))
        return p

    def approve(self, p, reply, *extra, tag=True):
        """approve without a harness: the answer carries the tag of the checked items (#first 6 of check.ok)."""
        ok = os.path.join(self.run_dir, "check.ok")
        if tag and os.path.exists(ok):
            t = json.load(open(ok))["items_sha256"][:6]
            text = open(reply).read()
            if "#" + t not in text:
                write(reply, text.rstrip("\n") + f" #{t}\n")
        return run("ledger.py", "approve", "--run", self.run_dir, "--items", p, "--reply-file", reply, *extra)

    def passed(self, p):
        """What a passing check leaves behind: these exact items passed (approve and apply read it)."""
        import hashlib
        write(os.path.join(self.run_dir, "check.ok"), json.dumps({"items_sha256": hashlib.sha256(open(p, "rb").read()).hexdigest()}))
        return p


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


class Ledger(Env):
    def audit(self, name, producer, text):
        a = os.path.join(self.run_dir, "audit")
        os.makedirs(a, exist_ok=True)
        write(os.path.join(a, name + ".out"), text)
        import hashlib
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        json.dump({"producer": producer, "exit": 0, "inputs": {r: m["sha256"] for r, m in snap.items()},
                   "out_sha256": hashlib.sha256(open(os.path.join(a, name + ".out"), "rb").read()).hexdigest()},
                  open(os.path.join(a, name + ".done"), "w"))

    def check(self, items):
        return run("ledger.py", "check", "--run", self.run_dir, "--items", self.items(items))

    def test_official_binding(self):
        self.audit("U1", "official-tool",
                   "## 요약\n- **묻기 충돌** `config/CLAUDE.md:3` «불확실하면 묻는다» rewrite\n\n"
                   "## 보고 — 발견\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n"
                   "| 1 | `config/CLAUDE.md:3` | «불확실하면 묻는다» | rewrite |\n"
                   "| 2 | `config/agents/planner.md:5` | «불확실하면 묻는다» | rewrite |\n"
                   "| 3 | `config/CLAUDE.md:3`, `config/CLAUDE.md:4` | «둘» | rewrite |\n")
        self.audit("U2", "rubric-model", "## 발견\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n| 1 | `config/CLAUDE.md:4` | «쉽게» | remove |\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        f = {x["finding"]: x for x in map(json.loads, open(os.path.join(self.run_dir, "audit", "findings.jsonl")))}
        self.assertFalse(f["U1#1"]["atomic"], "summary sections are not findings")
        self.assertTrue(f["U1#2"]["atomic"])
        self.assertTrue(f["U1#3"]["atomic"])
        self.assertFalse(f["U1#4"]["atomic"], "two locations in one row")
        self.assertNotIn("U2#1", f, "rubric output is never official")
        u = self.uid("CLAUDE.md", "불확실하면 묻는다")
        base = {"action": "고침", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "go 뒤에도 묻는다", "new": "가정을 적고 진행한다."}
        code, out = self.check([dict(base, id="P01", evidence=[{"type": "official-audit", "finding": "U1#2"}])])
        self.assertEqual(code, 0, out)
        tags = json.loads(open(os.path.join(self.run_dir, "items-checked.jsonl")).readline())["tags"]
        self.assertIn("[AI 판단: 고친 글]", tags, "rewritten text not from the tool is the model's")
        code, out = self.check([dict(base, id="P02", evidence=[{"type": "official-audit", "finding": "U1#3"}])])
        self.assertEqual(code, 1, "a finding about another file must not support this item")
        self.assertIn("does not point at this item's place", out)
        code, out = self.check([dict(base, id="P03", action="지움", evidence=[{"type": "official-audit", "finding": "U1#2"}])])
        self.assertIn("recommends", out)

    def test_going_softer_than_the_official_audit_needs_a_reason(self):
        """Seen: the audit said remove a line, the item rewrote it and kept the phrase that caused the problem."""
        self.audit("U1", "official-tool", "## 보고 — 발견\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n"
                   "| 1 | `config/CLAUDE.md:3` | «불확실하면 묻는다» | remove |\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면 묻는다")
        base = {"id": "P01", "action": "고침", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "e", "new": "가끔 묻는다.",
                "evidence": [{"type": "ai-judgment", "note": "n"}]}
        code, out = self.check([base])
        self.assertEqual(code, 1, out)
        self.assertIn("U1#1 recommends 지움", out)
        code, out = self.check([dict(base, deviation="사용자가 묻기를 원한 발언이 있다")])
        self.assertEqual(code, 0, out)

    def test_deviation_also_covers_cited_official_finding(self):
        """Seen in the 7th run: the item cited the official finding, kept the line with a reason, and stayed held."""
        self.audit("U1", "official-tool", "## 보고 — 발견\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n"
                   "| 1 | `config/CLAUDE.md:3` | «불확실하면 묻는다» | rewrite |\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면 묻는다")
        base = {"id": "P01", "action": "그대로", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "e",
                "evidence": [{"type": "official-audit", "finding": "U1#1"}]}
        code, out = self.check([base])
        self.assertEqual(code, 1, "without a reason, citing a finding and not following it is held")
        code, out = self.check([dict(base, deviation="전역의 다른 줄이 같은 기준을 쓴다 — 지우면 둘이 어긋난다")])
        self.assertEqual(code, 0, out)
        tags = json.loads(open(os.path.join(self.run_dir, "items-checked.jsonl")).readline())["tags"]
        self.assertTrue(any("다르게" in t for t in tags), tags)
        self.assertFalse(any(t.startswith("[공식 점검 U1#1]") for t in tags), "not shown as if the audit backed the item")

    def test_a_marked_item_keeps_its_mark_and_a_question_carries_its_recommendation(self):
        """8th run (A9, questions): the mark was edited away; a «그대로 + 질문» item could never apply the recommendation."""
        u = self.uid("CLAUDE.md", "불확실하면 묻는다")
        base = {"id": "P01", "action": "고침", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "e", "mark": True,
                "evidence": [{"type": "ai-judgment", "note": "n"}]}
        code, out = self.check([dict(base, new="- 불확실하면 묻는다.")])
        self.assertEqual(code, 1, out)
        self.assertIn("scope mark", out)
        code, out = self.check([dict(base, new="- 불확실하면 묻는다. (메인 세션에만)")])
        self.assertEqual(code, 0, out)
        code, out = self.check([dict(base, action="그대로", mark=False, question="한정할까요?")])
        self.assertEqual(code, 1, out)
        self.assertIn("recommend", out)

    def test_real_report_shape(self):
        self.audit("U1", "official-tool",
                   "## 보고서 — diff를 제안하는 것\n\n| # | 위치 | 증거 | 왜 | 조치 |\n|---|---|---|---|---|\n"
                   "| 1 | `CLAUDE.md:3` | «불확실하면 묻는다» | 같은 파일 `:4`, `planner.md:5`와 반대 | rewrite |\n\n"
                   "## 제안 diff\n\n```diff\n--- a/CLAUDE.md\n+++ b/CLAUDE.md\n@@ -3 +3 @@\n-```\n+- 가정을 적고 진행한다.\n```\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        f = json.loads(open(os.path.join(self.run_dir, "audit", "findings.jsonl")).readline())
        self.assertTrue(f["atomic"], "locations in the reason column do not count")
        self.assertEqual(f["file"], "config/CLAUDE.md")
        self.assertIn("가정을 적고 진행한다", f.get("replacement", ""), "a/ prefix and a fence inside the diff")

    def test_headings_inside_diffs_and_new_table_titles(self):
        self.audit("U1", "official-tool",
                   "## 표 1 — 서로 반대로 답하는 줄\n\n| 묶음 | 위치 | 그 줄의 답 | 권고 | 확신 |\n|---|---|---|---|---|\n"
                   "| A | `CLAUDE.md:3` | «불확실하면 묻는다» | 고쳐쓰기: 확인할 수 있으면 확인 | 상 |\n\n"
                   "## 표 2 — 단독 지적\n\n| 위치 | 인용 | 권고 |\n|---|---|---|\n| `CLAUDE.md:4` | «쉽게» | 표시: 그대로 두되 알림 |\n\n"
                   "## 제안 diff\n\n```diff\n# 1 (묶음 A)\n--- a/CLAUDE.md\n+++ b/CLAUDE.md\n@@ -3 +3 @@\n+- 확인할 수 있으면 확인한다.\n```\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        fs = [json.loads(l) for l in open(os.path.join(self.run_dir, "audit", "findings.jsonl"))]
        self.assertTrue(fs[0]["atomic"], fs[0].get("unusable"))
        self.assertEqual(fs[0]["recommendation"], "고침", "«고쳐쓰기: …» means rewrite, not the words after the colon")
        self.assertIn("확인할 수 있으면", fs[0].get("replacement", ""))
        self.assertEqual(len(fs), 2, "a '# …' line inside a diff is not a section heading")
        self.assertEqual(fs[1]["recommendation"], "그대로")

    def test_quote_matching_tolerates_ellipsis_and_markup(self):
        import ledger
        unit = "- 구현 끝나면 자가검증. `/code-review`는 **사용자만 실행 가능한 내장 명령**이라 AI는 호출하지 못한다 — 직접 돌리려 하지 말고"
        self.assertTrue(ledger.quote_matches("`/code-review`는 사용자만 실행 가능… AI는 호출하지 못한다", unit))
        self.assertTrue(ledger.quote_matches("실제 코드 작성/수정은 implementer 담당", "- **실제 코드 작성/수정**은 `implementer` 담당. 생산자"))
        self.assertTrue(ledger.quote_matches("약한 기준은 매 단계마다 사용자 확인이 필요하다", '약한 기준("동작하게 해줘")은 매 단계마다 사용자 확인이 필요하다.'))
        self.assertFalse(ledger.quote_matches("에이전트 3개가 다른 프로젝트 규칙을 단정", unit), "a quote about another line still fails")

    def test_every_finding_has_a_fate(self):
        self.audit("U1", "official-tool",
                   "## 발견\n\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n"
                   "| 1 | `CLAUDE.md:3` | «불확실하면 묻는다» | rewrite |\n| 2 | `CLAUDE.md:4` | «쉽게» | flag |\n"
                   "| 3 | `agents/planner.md:5` | «불확실하면 묻는다» | rewrite |\n\n- 에이전트 설명의 강조는 허용됩니다.\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.items([{"id": "P01", "action": "고침", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "e",
                             "evidence": [{"type": "official-audit", "finding": "U1#1"}], "new": "x"}])
        code, out = run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--out", os.path.join(self.d, "acc.md"))
        self.assertEqual(code, 1, "a finding with no item and no reason is reported as missing")
        self.assertIn("missing U1#3", out)
        self.assertIn("missing U1#4", out, "a plain bullet in a findings section is a finding")
        acc = open(os.path.join(self.d, "acc.md")).read()
        self.assertIn("제안 P01", acc)
        self.assertIn("«그대로»", acc, "a keep recommendation is listed as not proposed, with its reason")
        np_ = write(os.path.join(self.d, "np.jsonl"), json.dumps({"finding": "U1#3", "why": "outside", "where": "repo:frontend",
                                                                    "reason": "그 레포 관례라 그 레포로 옮길 일인데 그 레포는 사본 밖"}, ensure_ascii=False) + "\n"
                    + json.dumps({"finding": "U1#4", "why": "keep", "reason": "공식 점검이 허용이라고 적음"}, ensure_ascii=False) + "\n")
        code, out = run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--not-proposed", np_, "--out", os.path.join(self.d, "acc.md"))
        self.assertEqual(code, 1, "owner's rule: the line in the copy is fixed here, not left as «outside»: " + out)
        self.assertIn("inside the copy", out)

    def test_account_drops_nothing_silently(self):
        """Review #8: findings under a «요약 및 권고» heading vanished; gap rows matched by file name only; a finding
        without a line counted as handled by any item in the same file."""
        write(os.path.join(self.run_dir, "aliases.json"), json.dumps({"M1/": "config/" + MEM + "/"}))
        self.audit("U1", "official-tool", "## 요약 및 권고\n\n- `config/CLAUDE.md:4` «설명은 쉽게 한다»가 중복 — remove\n\n"
                   "## 발견\n\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n| 1 | `config/CLAUDE.md` | 파일 전체가 장황하다 | rewrite |\n")
        self.audit("U2", "rubric-model", "| 파일 | 줄 | 판정 | 종류 | 이유 |\n|---|---|---|---|---|\n"
                   "| repo/-w-app/CLAUDE.md | 4 | 고침 | 충돌 | 반대 |\n| M1/go.md | 5 | 고침 | 충돌 | 반대 |\n"
                   "| M1/go.md | 3 | 그대로 | 전역 승격 | 본문 필요 |\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.items([{"id": "P1", "action": "지움", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "e",
                             "evidence": [{"type": "ai-judgment", "note": "n"}]}])
        code, out = run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--out", os.path.join(self.d, "acc.md"))
        acc = open(os.path.join(self.d, "acc.md")).read()
        self.assertEqual(code, 1, out)
        self.assertIn("설명은 쉽게 한다", acc, "a finding in a summary section is listed and needs a fate")
        write(os.path.join(self.run_dir, "snap", "repo", "-w-app", "CLAUDE.md"), "# app\n\n- a\n- b\n")
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap["repo/-w-app/CLAUDE.md"] = {"sha256": "x", "live": "/nowhere", "editable": True, "owner": "user", "kind": "project"}
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))
        self.audit("U1", "official-tool", "## 요약 및 권고\n\n- **CLAUDE.md:4** «설명은 쉽게 한다»가 중복 — 지움\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--out", os.path.join(self.d, "acc2.md"))
        self.assertRegex(open(os.path.join(self.d, "acc2.md")).read(), r"설명은 쉽게 한다[^\n]*빠짐",
                         "even when «CLAUDE.md» could be two files, the summary finding is listed")
        self.assertRegex(acc, r"파일 전체가 장황하다[^\n]*빠짐", "a finding without a line is not handled by an unrelated item in that file")
        self.assertRegex(acc, r"repo/-w-app/CLAUDE.md[^\n]*빠짐", "a gap row on another repo's CLAUDE.md is not handled by config/CLAUDE.md")
        self.assertRegex(acc, r"M1/go.md / 5[^\n]*빠짐", "a gap row needs an item at its file (and line)")
        self.assertRegex(acc, r"판정 못 함[^\n]*본문 필요[^\n]*안 읽은 것", "«본문 필요» is listed as not judged, not dropped")
        self.assertIn("config/" + MEM + "/go.md", self.state()["unread"]["needs_body"])

    def test_lineless_findings_have_a_way_through(self):
        """Recheck #3/8a/8b: a line-less summary finding could only be cited as official evidence (held: not atomic);
        a line-less gap row was absorbed by any item in the file; «본문 필요» lists overwrote each other; English headers vanished."""
        write(os.path.join(self.run_dir, "aliases.json"), json.dumps({"M1/": "config/" + MEM + "/"}))
        self.audit("U1", "official-tool", "## 요약\n\n- **config/CLAUDE.md** 전체를 줄일 것 — 고침\n")
        self.audit("U2", "rubric-model", "| 파일 | 줄 | 판정 | 종류 | 이유 |\n|---|---|---|---|---|\n"
                   "| config/CLAUDE.md |  | 고침 | 충돌 | 줄 없음 |\n| M1/go.md | 3 | 그대로 | 전역 승격 | 본문 필요 |\n")
        self.audit("U3", "rubric-model", "| file | line | verdict | kind | reason |\n|---|---|---|---|---|\n"
                   "| M1/go.md | 5 | 고침 | 충돌 | english header |\n| M1/go.md | 4 | 그대로 | 전역 승격 | 본문 필요 |\n")
        for n in ("U2", "U3"):
            d = json.load(open(os.path.join(self.run_dir, "audit", n + ".done"))); d["unit"] = n
            json.dump(d, open(os.path.join(self.run_dir, "audit", n + ".done"), "w"))
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        f = next(json.loads(l) for l in open(os.path.join(self.run_dir, "audit", "findings.jsonl")) if "전체를 줄일" in l)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.items([{"id": "P1", "action": "지움", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "e",
                             "evidence": [{"type": "ai-judgment", "note": "요약 절 지적을 받아 줄임", "finding": f["finding"]}]}])
        code, out = run("ledger.py", "check", "--run", self.run_dir, "--items", items)
        self.assertEqual(code, 0, "a summary finding cited as AI judgment is not held: " + out)
        code, out = run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--out", os.path.join(self.d, "acc.md"))
        acc = open(os.path.join(self.d, "acc.md")).read()
        self.assertRegex(acc, f"{f['finding']}[^\n]*제안 P1", "the cited summary finding has a fate")
        self.assertRegex(acc, r"줄 없음[^\n]*빠짐", "a line-less gap row on an always-read file is not absorbed by an unrelated line item")
        self.assertIn("english header", acc, "an English-header table is read too")
        nb = self.state()["unread"]["needs_body"]
        self.assertEqual(nb, ["config/" + MEM + "/go.md"], nb)
        self.assertEqual(acc.count("기준표 «판정 못 함»"), 2, "both runners' «본문 필요» rows are listed")

    def test_outside_only_when_the_place_to_fix_is_outside(self):
        """8th run (A1): a repo rule in a global agent was left as «outside» because its destination repo is not in the copy.
        Generalizing the global line is inside the copy; only a place to fix that is itself outside may be «outside»."""
        write(os.path.join(self.run_dir, "aliases.json"), json.dumps({"M1/": "config/" + MEM + "/"}))
        self.audit("U2", "rubric-model", "| 파일 | 줄 | 판정 | 종류 | 이유 |\n|---|---|---|---|---|\n"
                   "| config/agents/planner.md | 5 | 옮김 | 한 레포 사정이 전역에 | 한 레포의 규칙 |\n")
        items = self.items([])
        np_ = write(os.path.join(self.d, "np.jsonl"), json.dumps({"file": "config/agents/planner.md", "why": "outside",
                                                                    "where": "그 레포의 CLAUDE.md (사본 밖)"}, ensure_ascii=False) + "\n")
        code, out = run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--not-proposed", np_, "--out", os.path.join(self.d, "acc.md"))
        self.assertEqual(code, 1, out)
        self.assertIn("inside the copy", out)

    def test_keep_said_in_other_words(self):
        """Seen in the 7th run: «… 둡니다» / «… 적용하지 않았습니다» bullets without a place could get no fate at all."""
        self.audit("U1", "official-tool", "## 발견\n\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n| 1 | `CLAUDE.md:3` | «불확실하면 묻는다» | rewrite |\n\n"
                   "- 에이전트 `description`의 \"PROACTIVELY\"는 트리거 문구라서 둡니다.\n- 코드 소유권 점검은 이 모델 대상이라 적용하지 않았습니다.\n"
                   "- 이 줄은 지웁니다.\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.items([{"id": "P01", "action": "고침", "units": [u["uid"]], "now": "불확실하면 묻는다", "effect": "e",
                             "evidence": [{"type": "official-audit", "finding": "U1#1"}], "new": "x"}])
        np_ = write(os.path.join(self.d, "np.jsonl"), "".join(json.dumps({"finding": f, "why": "keep"}) + "\n" for f in ("U1#2", "U1#3", "U1#4")))
        code, out = run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--not-proposed", np_, "--out", os.path.join(self.d, "acc.md"))
        self.assertNotIn("missing U1#2", out, "«둡니다» is the audit keeping it")
        self.assertNotIn("missing U1#3", out, "«적용하지 않았습니다» asks for no change")
        self.assertIn("missing U1#4", out, "«지웁니다» is not a keep")

    def test_not_proposed_only_for_real_blocks(self):
        self.audit("U1", "official-tool",
                   "## 발견\n\n| # | 위치 | 원문 | 권고 |\n|---|---|---|---|\n"
                   "| 1 | `CLAUDE.md:3` | «불확실하면 묻는다» | rewrite |\n| 2 | `CLAUDE.md:4` | «쉽게» | flag |\n")
        self.ok("ledger.py", "findings", "--run", self.run_dir)
        items = self.items([])
        acc = os.path.join(self.d, "acc.md")

        def account(line, f2=None):
            lines = [line, f2 or {"finding": "U1#2", "why": "keep", "reason": "공식 점검이 알림만 권고"}]
            np_ = write(os.path.join(self.d, "np.jsonl"), "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
            return run("ledger.py", "account", "--run", self.run_dir, "--items", items, "--not-proposed", np_, "--out", acc)

        refused = {
            "next round": ({"finding": "U1#1", "why": "outside", "where": "repo:x", "reason": "이번 회차는 급한 것 먼저 — 다음 회차 후보"}, "next round"),
            "bundle later": ({"finding": "U1#1", "why": "keep", "reason": "묶어서 다음 회차에 정리"}, "next round"),
            "volume": ({"finding": "U1#1", "why": "outside", "where": "repo:x", "reason": "분량이 많아 일부만"}, "next round"),
            "ask later": ({"finding": "U1#1", "why": "keep", "reason": "문구만 바꾸면 뜻이 약해질 수 있음 — 사용자 확인 후"}, "gate 2"),
            "no why": ({"finding": "U1#1", "reason": "그 줄은 손대지 않는다"}, "why must be"),
            "own keep": ({"finding": "U1#1", "why": "keep", "reason": "지금도 쓸 만하다"}, "does not say the line is fine"),
            "inside": ({"finding": "U1#1", "why": "outside", "where": "config/CLAUDE.md", "reason": "전역으로 옮겨야 함"}, "inside the audited copy"),
            "inside dot": ({"finding": "U1#1", "why": "outside", "where": "./config/CLAUDE.md:3", "reason": "전역으로"}, "inside the audited copy"),
            "tool no where": ({"finding": "U1#1", "why": "tool", "reason": "플러그인 블록"}, "needs «where»"),
        }
        for name, (line, msg) in refused.items():
            code, out = account(line)
            self.assertEqual(code, 1, name)
            self.assertIn("missing U1#1", out, name)
            self.assertIn(msg, out, name)
            self.assertIn("미룬 이유 거절", open(acc).read(), name)
        code, out = account({"finding": "U1#1", "why": "tool", "where": "도우미 플러그인(<!-- helper-block -->)", "reason": "재설치 때 덮어씀"})
        self.assertEqual(code, 0, out)
        # owner's rule (12-26): the finding's line is in the copy, so a destination outside it does not excuse the line
        code, out = account({"finding": "U1#1", "why": "outside", "where": "repo:frontend/AGENTS.md", "reason": "옮길 레포가 사본 밖"})
        self.assertEqual(code, 1, out)
        self.assertIn("inside the copy", out)
        code, out = account({"finding": "U1#1", "why": "outside", "where": "repo:x", "reason": "원본 저장소에서 먼저 고쳐야 함"})
        self.assertNotIn("next round", out, "an ordinary «먼저» is still not read as deferral")
        code, out = account({"lint": "config/CLAUDE.md:3", "why": "keep", "reason": "x"}, {"finding": "U1#1", "why": "tool", "where": "t", "reason": "r"})
        self.assertNotIn("missing U1#1", out)

    def test_cells_and_users(self):
        u = self.uid("CLAUDE.md", "쉽게")
        msgs = [json.loads(l) for l in open(os.path.join(self.run_dir, "mirror", "messages.jsonl"))]
        said = next(m for m in msgs if m["text"].startswith("왜"))
        paste = next(m for m in msgs if m["text"].startswith("긴"))
        code, out = self.check([
            {"id": "P01", "action": "지움", "units": [u["uid"]], "now": "설명은 쉽게 한다", "effect": "", "evidence": [{"type": "ai-judgment"}]},
            {"id": "A01", "action": "더함", "effect": "e", "dest": "config/CLAUDE.md", "new": "항상 표로 답한다", "evidence": [{"type": "ai-judgment"}]},
            {"id": "A02", "action": "더함", "effect": "e", "dest": "config/CLAUDE.md", "new": "x", "evidence": [{"type": "user-said", "ref": paste["id"], "quote": "긴 붙여넣기"}]},
            {"id": "A03", "action": "더함", "effect": "e", "dest": "config/CLAUDE.md", "new": "x", "evidence": [{"type": "user-said", "ref": said["id"], "quote": "왜 나한테 물어봐"}]},
        ])
        self.assertIn("held P01: cell 2", out)
        self.assertIn("held A01: a new rule needs", out)
        self.assertIn("held A02: user-said: no such human message", out)
        self.assertNotIn("held A03", out)

    def test_approval_grammar(self):
        p = self.passed(self.items([{"id": "P01", "action": "지움"}, {"id": "P02", "action": "고침"}, {"id": "A01", "action": "더함"}]))
        reply = write(os.path.join(self.d, "reply.txt"), "전부 승인\n")
        code, out = self.approve(p, reply)
        self.assertEqual(code, 5, "additions are never covered by approve-all")
        write(reply, "전부 승인\n더함 승인: A01\n")
        code, out = self.approve(p, reply)
        self.assertEqual(code, 0, out)
        write(reply, "승인: P01 P09\n")
        code, out = self.approve(p, reply)
        self.assertEqual(code, 5)

    def test_approve_needs_a_passing_check_of_these_items(self):
        """Review #1: approve did not read check.ok, so items the user never saw passing (or held ones) could be approved."""
        p = self.items([{"id": "P01", "action": "지움"}])
        reply = write(os.path.join(self.d, "reply.txt"), "전부 승인\n")
        code, out = self.approve(p, reply)
        self.assertEqual(code, 5, out)
        self.assertIn("check", out)
        self.passed(p)
        self.items([{"id": "P01", "action": "고침"}])
        code, out = self.approve(p, reply)
        self.assertEqual(code, 5, "check.ok of other items does not count: " + out)

    def test_an_old_answer_never_approves_changed_items(self):
        """Review #2: A → B → A — the first answer approved items it never saw, because only the last approval was compared."""
        A = write(os.path.join(self.d, "A.txt"), "전부 승인\n")
        B = write(os.path.join(self.d, "B.txt"), "승인: P1 P2\n")
        p = self.passed(self.items([{"id": "P1", "action": "지움"}, {"id": "P2", "action": "지움"}]))
        self.assertEqual(self.approve(p, A)[0], 0)
        p = self.passed(self.items([{"id": "P1", "action": "지움"}, {"id": "P2", "action": "고침"}]))
        self.assertEqual(self.approve(p, B)[0], 0)
        p = self.passed(self.items([{"id": "P1", "action": "고침"}, {"id": "P2", "action": "고침"}]))
        code, out = self.approve(p, A, tag=False)  # the old answer, as it was (its tag is for the first items)
        self.assertEqual(code, 5, out)
        self.assertIn("tag", out)

    def test_a_new_message_with_the_same_words_is_a_new_answer(self):
        """Review #2 (other side): a fresh «전부 승인» typed after seeing the changed items must be accepted."""
        t = os.path.join(self.d, "t2", "a.jsonl")
        h = harness(self.d, os.path.join(self.d, "t2", "*.jsonl"), self.cfg)
        transcript(t, [user("전부 승인", uuid="r1", ts="2026-01-02T03:04:05Z")])
        reply = write(os.path.join(self.d, "reply.txt"), "전부 승인\n")
        p = self.passed(self.items([{"id": "P1", "action": "지움"}]))
        self.ok("ledger.py", "approve", "--run", self.run_dir, "--items", p, "--reply-file", reply, "--harness", h)
        p = self.passed(self.items([{"id": "P1", "action": "고침"}]))
        code, out = run("ledger.py", "approve", "--run", self.run_dir, "--items", p, "--reply-file", reply, "--harness", h)
        self.assertEqual(code, 5, "the same message cannot approve the changed items: " + out)
        transcript(t, [user("전부 승인", uuid="r1", ts="2026-01-02T03:04:05Z"), user("전부 승인", uuid="r2", ts="2026-01-02T04:00:00Z")])
        self.ok("ledger.py", "approve", "--run", self.run_dir, "--items", p, "--reply-file", reply, "--harness", h)

    def test_changed_items_need_a_new_answer(self):
        """The same answer cannot approve items that changed after it (seen: items edited, then re-approved with the old reply)."""
        p = self.passed(self.items([{"id": "P01", "action": "지움"}, {"id": "P02", "action": "고침"}]))
        reply = write(os.path.join(self.d, "reply.txt"), "전부 승인\n")
        self.assertEqual(self.approve(p, reply)[0], 0)
        p = self.passed(self.items([{"id": "P01", "action": "지움"}, {"id": "P02", "action": "지움"}]))
        code, out = self.approve(p, reply, tag=False)
        self.assertEqual(code, 5, out)
        self.assertIn("tag", out, "without the conversation record, the old answer's tag names the old items")
        write(reply, "전부 승인\n")
        code, out = self.approve(p, reply, tag=False)
        self.assertEqual(code, 5, "an answer with no tag at all is refused: " + out)
        write(reply, "전부 승인\n승인: P01 P02\n")
        code, out = self.approve(p, reply)
        self.assertEqual(code, 0, "a new answer to the changed items is fine: " + out)

    def test_index_rewrite_keeps_the_meaning(self):
        """Seen: index descriptions cut at the first clause, so «… 넣지 마라» became an instruction to do it."""
        lim = limits(self.run_dir)
        snap = os.path.join(self.run_dir, "snap")
        after = os.path.join(self.d, "after")
        os.system(f"rm -rf '{after}'; cp -R '{snap}' '{after}'")
        idx = os.path.join(after, "config", MEM, "MEMORY.md")
        write(idx, "- [go](go.md) — 계획된 단계\n")
        code, out = run("lint.py", "check", "--root", after, "--baseline", snap, "--limits", lim)
        self.assertIn("cut short", out, "a prefix of the old description is a cut, not a rewrite")
        self.assertIn("negation", out, "«묻지 말고» is gone")
        write(idx, "- [go](go.md) — 계획한 다음 단계는 묻지 않고 진행\n")
        code, out = run("lint.py", "check", "--root", after, "--baseline", snap, "--limits", lim)
        self.assertNotIn("cut short", out)
        self.assertNotIn("lost", out)

    def coverage(self, after_text, items):
        snap = os.path.join(self.run_dir, "snap")
        after = os.path.join(self.d, "after")
        os.system(f"rm -rf '{after}'; cp -R '{snap}' '{after}'")
        write(os.path.join(after, "config", "CLAUDE.md"), after_text)
        return run("ledger.py", "coverage", "--run", self.run_dir, "--items", self.items(items), "--before", snap, "--after", after)

    def test_fill_writes_the_mechanical_cells_and_still_flags_flips(self):
        snap, after = os.path.join(self.run_dir, "snap"), os.path.join(self.d, "after")
        os.system(f"rm -rf '{after}'; cp -R '{snap}' '{after}'")
        write(os.path.join(after, "config", "CLAUDE.md"), "# rules\n\n- 불확실할 때만 묻는다.\n- 설명은 쉽고 짧게 한다.\n")
        p = self.items([{"id": "P1", "action": "고침", "file": "config/CLAUDE.md", "lines": [3, 3], "effect": "e",
                         "evidence": [{"type": "ai-judgment", "note": "n"}]},
                        {"id": "P2", "action": "고침", "file": "config/CLAUDE.md", "lines": [4, 4], "effect": "e",
                         "evidence": [{"type": "ai-judgment", "note": "n"}]}])
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", after)
        it = {i["id"]: i for i in (json.loads(l) for l in open(p))}
        self.assertEqual(it["P1"]["units"], [self.uid("CLAUDE.md", "불확실하면")["uid"]])
        self.assertIn("불확실하면 묻는다", it["P1"]["now"])
        self.assertEqual(it["P2"]["fate"][0]["dest_quote"], "- 설명은 쉽고 짧게 한다.")
        self.assertIn("only", it["P1"].get("dropped_flips", []), "«만» appearing is a scope change shown for separate approval")
        code, out = run("ledger.py", "coverage", "--run", self.run_dir, "--items", p, "--before", snap, "--after", after)
        self.assertEqual(code, 0, out)

    def test_fill_follows_a_changed_new_text(self):
        """Seen in the 7th run: the item's «new» changed between rounds and fill kept the old fate / dropped words."""
        snap, after = os.path.join(self.run_dir, "snap"), os.path.join(self.d, "after")
        os.system(f"rm -rf '{after}'; cp -R '{snap}' '{after}'")
        write(os.path.join(after, "config", "CLAUDE.md"), "# rules\n\n- 불확실하면 묻는다.\n- 설명은 쉽고 짧게 한다.\n")
        it = {"id": "P2", "action": "고침", "file": "config/CLAUDE.md", "lines": [4, 4], "effect": "e", "evidence": [{"type": "ai-judgment", "note": "n"}]}
        p = self.items([dict(it, new="- 설명은 쉽고 짧게 한다.")])
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", after)
        first = json.loads(open(p).readline())
        write(os.path.join(after, "config", "CLAUDE.md"), "# rules\n\n- 불확실하면 묻는다.\n- 짧게 한다.\n")
        first["new"] = "- 짧게 한다."
        write(p, json.dumps(first, ensure_ascii=False) + "\n")
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", after)
        code, out = run("ledger.py", "coverage", "--run", self.run_dir, "--items", p, "--before", snap, "--after", after)
        self.assertEqual(code, 0, out)
        self.assertIn("설명", json.loads(open(p).readline())["dropped_terms"], "the words the new text dropped are listed again")

    def test_scope_mark_is_allowed_but_approved_separately(self):
        """Seen: the rubric says mark main-session-only sections, and coverage refused the mark as unsourced new text."""
        snap, after = os.path.join(self.run_dir, "snap"), os.path.join(self.d, "after")
        os.system(f"rm -rf '{after}'; cp -R '{snap}' '{after}'")
        write(os.path.join(after, "config", "CLAUDE.md"), "# rules (메인 세션에만)\n\n- 불확실하면 묻는다.\n- 설명은 쉽게 한다.\n")
        p = self.items([{"id": "P1", "action": "고침", "file": "config/CLAUDE.md", "lines": [1, 1], "effect": "e",
                         "evidence": [{"type": "ai-judgment", "note": "n"}]}])
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", after)
        code, out = run("ledger.py", "coverage", "--run", self.run_dir, "--items", p, "--before", snap, "--after", after)
        self.assertEqual(code, 0, out)
        it = json.loads(open(p).readline())
        self.assertIn("only", it.get("dropped_flips", []), "a scope mark narrows a rule: it is shown and approved by itself")
        write(os.path.join(after, "config", "CLAUDE.md"), "# rules (가끔만)\n\n- 불확실하면 묻는다.\n- 설명은 쉽게 한다.\n")
        code, out = run("ledger.py", "coverage", "--run", self.run_dir, "--items", p, "--before", snap, "--after", after)
        self.assertIn("unsourced", out, "only the fixed marks are allowed, not any new words")

    def test_coverage(self):
        ask = self.uid("CLAUDE.md", "불확실하면")
        s = ask["sentences"][0]["sid"]
        code, out = self.coverage("# rules\n\n- 설명은 쉽게 한다.\n", [])
        self.assertIn("missing", out, "a silent deletion is caught")
        code, out = self.coverage("# rules\n\n- 불확실하면 묻는다. 테스트는 실행하지 않는다.\n- 설명은 쉽게 한다.\n",
                                  [{"id": "P1", "action": "고침", "units": [ask["uid"]], "dest": "config/CLAUDE.md",
                                    "fate": [{"sid": s, "dest_quote": "불확실하면 묻는다. 테스트는 실행하지 않는다."}]}])
        self.assertIn("bad quote", out, "one dest_quote cannot cover two sentences")
        self.assertIn("unsourced", out, "the smuggled rule is unsourced")
        code, out = self.coverage("# rules\n\n- 불확실해도 안 묻는다.\n- 설명은 쉽게 한다.\n",
                                  [{"id": "P1", "action": "고침", "units": [ask["uid"]], "dest": "config/CLAUDE.md",
                                    "fate": [{"sid": s, "dest_quote": "불확실해도 안 묻는다."}]}])
        self.assertIn("flipped", out)
        code, out = self.coverage("# rules\n\n- 묻는다.\n- 설명은 쉽게 한다.\n",
                                  [{"id": "P1", "action": "고침", "units": [ask["uid"]], "dest": "config/CLAUDE.md",
                                    "fate": [{"sid": s, "dest_quote": "묻는다."}]}])
        self.assertIn("lost", out)
        code, out = self.coverage("# rules\n\n- 불확실하면 묻는다, 그리고 기록한다.\n- 설명은 쉽게 한다.\n",
                                  [{"id": "P1", "action": "고침", "units": [ask["uid"]], "dest": "config/CLAUDE.md",
                                    "fate": [{"sid": s, "dest_quote": "불확실하면 묻는다"}]}])
        self.assertIn("unsourced", out, "«기록한다» is a new rule even after an allowed connective")


class Index(Env):
    def test_index_fix_builds_one_repair_item(self):
        m = os.path.join(self.run_dir, "snap", "config", MEM, "MEMORY.md")
        write(m, "- [go](go.md) — 계획된 단계는 묻지 말고 진행한다, 단 릴리즈 단위는 확인하고 정본 처리는 지시 뒤에만 한다.\n"
                 "- [gone](gone.md) — 없는 파일\n")
        self.ok("ledger.py", "units", "--root", os.path.join(self.run_dir, "snap"), "--out", os.path.join(self.run_dir, "units-src.jsonl"))
        draft = os.path.join(self.d, "draft")
        os.system(f"cp -R '{os.path.join(self.run_dir, 'snap')}' '{draft}'")
        write(os.path.join(draft, "config", MEM, "MEMORY.md"), "- [go](go.md) — 계획된 단계는 묻지 말고 진행한다.\n")
        out_p = os.path.join(self.run_dir, "items-index.jsonl")
        self.ok("ledger.py", "index-fix", "--run", self.run_dir, "--before", os.path.join(self.run_dir, "snap"), "--after", draft, "--out", out_p)
        its = [json.loads(l) for l in open(out_p)]
        plain = next(x for x in its if not x.get("separate_approval"))
        check = next(x for x in its if x.get("separate_approval"))
        self.assertTrue(all(f.get("dropped") for f in plain["fate"]), "the line for a missing file is dropped")
        self.assertIn("only", check["dropped_flips"], "«…뒤에만» lost its «only»: that line is set apart")
        self.assertIn("릴리", check["dropped_terms"], "words that left the line are listed for the user")
        self.assertTrue(check["meaning_changes"][0]["old"].startswith("- [go]"))
        code, out = run("ledger.py", "coverage", "--run", self.run_dir, "--items", out_p, "--before", os.path.join(self.run_dir, "snap"), "--after", draft)
        self.assertEqual(code, 0, out)
        reply = write(os.path.join(self.d, "reply.txt"), "전부 승인\n")
        self.passed(out_p)
        code, out = self.approve(out_p, reply)
        self.assertEqual(code, 5, "a negation/scope change is never covered by «전부 승인»")
        self.assertIn(check["id"], out)
        write(reply, f"전부 승인\n따로 승인: {check['id']}\n")
        code, out = self.approve(out_p, reply)
        self.assertEqual(code, 0, out)

    def test_meaning_classes_catch_do_not_forms(self):
        """Review #5: «~하지 마라/마세요» and «Avoid» were not negation; «만든다» was «only», «말로» was negation."""
        import ledger, common
        cls = common.patterns()["flip_classes"]
        for t in ("가정하지 마라.", "커밋하지 마세요.", "Avoid force-push.", "직접 하지 말 것", "건드리지 마십시오"):
            self.assertIn("negation", ledger.flips(t, cls), t)
        self.assertNotIn("only", ledger.flips("새 파일을 만든다.", cls))
        self.assertNotIn("negation", ledger.flips("말로 설명한다.", cls))
        self.assertNotIn("negation", ledger.flips("잘못된 줄을 고친다.", cls))
        self.assertIn("only", ledger.flips("main에만 쓴다.", cls))
        # recheck #4: conjugated and attached forms, by stem rules rather than a word list
        for t in ("권한이 없습니다.", "확인하지 못한다.", "push 안한다.", "그건 안 돼요", "못 쓴다", "You shouldn't push.", "It can't be used.",
                  "This isn't allowed.", "하면 안 된다", "고치지 않았습니다", "쓰지 맙시다", "외부 전송 불가", "Never merge."):
            self.assertIn("negation", ledger.flips(t, cls), t)
        for t in ("사용자에게 안내한다.", "폴더 안에 둔다.", "잘못된 줄을 고친다.", "안전하게 쓴다.", "말끔하게 정리한다.", "Notes go here."):
            self.assertNotIn("negation", ledger.flips(t, cls), t)

    def test_dropped_negation_sentence_needs_its_own_approval(self):
        """Review #4: «단, main에는 절대 push하지 않는다.» dropped inside a rewrite passed as «전부 승인»."""
        snap, after = os.path.join(self.run_dir, "snap"), os.path.join(self.d, "after")
        write(os.path.join(snap, "config", "CLAUDE.md"), "# rules\n\n- 작업은 브랜치에서 한다. 단, main에는 절대 push하지 않는다.\n- 설명은 쉽게 한다.\n")
        self.ok("ledger.py", "units", "--root", snap, "--out", os.path.join(self.run_dir, "units-src.jsonl"))
        os.system(f"rm -rf '{after}'; cp -R '{snap}' '{after}'")
        write(os.path.join(after, "config", "CLAUDE.md"), "# rules\n\n- 작업은 브랜치에서 한다.\n- 설명은 쉽게 한다.\n")
        p = self.items([{"id": "P1", "action": "고침", "file": "config/CLAUDE.md", "lines": [3, 3], "new": "- 작업은 브랜치에서 한다.",
                         "effect": "e", "evidence": [{"type": "ai-judgment", "note": "n"}]}])
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", after)
        it = json.loads(open(p).readline())
        self.assertIn("negation", it.get("dropped_flips", []), "a dropped ban is a meaning change shown on its own")
        reply = write(os.path.join(self.d, "reply.txt"), "전부 승인\n")
        code, out = self.approve(self.passed(p), reply)
        self.assertEqual(code, 5, "«전부 승인» does not cover it: " + out)
        self.assertIn("negation/scope changes", out)

    def test_deleting_a_ban_line_needs_its_own_approval(self):
        """Review #15 / task: deleting a «하지 마라» line is the biggest meaning change; whole-file deletes are not counted here."""
        p = self.items([{"id": "P1", "action": "지움", "file": "config/CLAUDE.md", "lines": [3, 3], "effect": "e",
                         "evidence": [{"type": "ai-judgment", "note": "n"}]}])
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", os.path.join(self.run_dir, "snap"))
        self.assertEqual(json.loads(open(p).readline()).get("dropped_flips"), [], "«불확실하면 묻는다» has no ban")
        write(os.path.join(self.run_dir, "snap", "config", "CLAUDE.md"), "# rules\n\n- 가정하지 마라.\n- 설명은 쉽게 한다.\n")
        self.ok("ledger.py", "units", "--root", os.path.join(self.run_dir, "snap"), "--out", os.path.join(self.run_dir, "units-src.jsonl"))
        p = self.items([{"id": "P1", "action": "지움", "file": "config/CLAUDE.md", "lines": [3, 3], "effect": "e",
                         "evidence": [{"type": "ai-judgment", "note": "n"}]}])
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", os.path.join(self.run_dir, "snap"))
        self.assertIn("negation", json.loads(open(p).readline()).get("dropped_flips", []))

    def test_rewrite_turned_into_delete_still_flags_the_ban(self):
        """Recheck #2: «고침» kept the ban, then an edit made it «지움» — fill skipped it (filled=fate) and «전부 승인» passed."""
        write(os.path.join(self.run_dir, "snap", "config", "CLAUDE.md"), "# rules\n\n- main에는 push하지 않는다. 브랜치에서 작업한다.\n- 설명은 쉽게 한다.\n")
        self.ok("ledger.py", "units", "--root", os.path.join(self.run_dir, "snap"), "--out", os.path.join(self.run_dir, "units-src.jsonl"))
        p = self.items([{"id": "P1", "action": "고침", "file": "config/CLAUDE.md", "lines": [3, 3], "effect": "e",
                         "new": "- main에는 push하지 않는다. 작업은 브랜치에서 한다.", "evidence": [{"type": "ai-judgment", "note": "n"}]}])
        self.ok("draft.py", "apply", "--run", self.run_dir)
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", os.path.join(self.run_dir, "draft"))
        write(os.path.join(self.run_dir, "items-edits.jsonl"), json.dumps({"id": "P1", "action": "지움"}) + "\n")
        self.ok("draft.py", "apply", "--run", self.run_dir)
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", os.path.join(self.run_dir, "draft"))
        self.assertIn("negation", json.loads(open(p).readline()).get("dropped_flips", []))

    def test_whole_file_deletes_with_a_ban_are_shown_first(self):
        """Decision 1: whole-file deletes stay out of separate approval, but the ones holding a ban line are listed on top."""
        ids = [u["uid"] for u in self.units if u["file"].endswith("go.md")]
        write(os.path.join(self.run_dir, "items-checked.jsonl"), json.dumps(
            {"id": "P1", "action": "지움", "file": "config/" + MEM + "/go.md", "units": ids, "whole": True, "effect": "e", "tags": [], "held": []},
            ensure_ascii=False) + "\n")
        out_p = os.path.join(self.d, "proposal.md")
        self.ok("ledger.py", "proposal", "--run", self.run_dir, "--items", os.path.join(self.run_dir, "items-checked.jsonl"), "--out", out_p)
        md = open(out_p).read()
        self.assertIn("금지·범위어가 든 줄이 있는 통째 지움 1개", md)
        self.assertIn("묻지 않고 진행한다", md, "with the line itself")
        self.assertLess(md.index("금지·범위어가 든 줄이 있는 통째 지움"), md.index("[P1]"), "before the items")

    def test_meaning_classes_not_words(self):
        import ledger, common
        cls = common.patterns()["flip_classes"]
        self.assertEqual(ledger.flips("push 금지", cls), ledger.flips("push 하지 않는다", cls), "금지 → 하지 않는다 keeps the negation")
        self.assertNotEqual(ledger.flips("맨몸 참조 코드 금지", cls), ledger.flips("해독할 수 있어야 한다", cls))

    def test_index_plan_says_what_to_cut(self):
        m = os.path.join(self.run_dir, "snap", "config", MEM, "MEMORY.md")
        write(m, "".join(f"- [go](go.md) — {'아주 긴 설명이 계속 이어진다 ' * 8}{i}\n" for i in range(190)))
        out = self.ok("ledger.py", "index-plan", "--root", os.path.join(self.run_dir, "snap"), "--limits", limits(self.run_dir))
        self.assertIn("target ≤ 160 lines", out)
        self.assertIn("lines to rewrite", out)


class Backup(Env):
    def test_partial_never_applies_and_restore_keeps_outside_files(self):
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        st = self.state()
        st["gaps"] = [{"kind": "repo", "detail": "excluded", "source": "roots"}]
        json.dump(st, open(os.path.join(self.run_dir, "state.json"), "w"))
        run("inventory.py", "decide", "--run", self.run_dir, "--exclude", "/nonexistent")
        items = write(os.path.join(self.run_dir, "items.jsonl"), "")
        write(os.path.join(self.run_dir, "approvals.json"), json.dumps({"items_sha256": __import__("hashlib").sha256(b"").hexdigest(), "status": {}}))
        common_state = self.state()
        common_state["gaps"].append({"kind": "repo", "detail": "x", "source": "test"})
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import common
        common.save_state(self.run_dir, common_state)
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))
        self.assertEqual(code, 4, out)
        self.assertIn("never applies", out)
        stray = write(os.path.join(self.cfg, MEM, "user-made-later.md"), "keep me\n")
        write(os.path.join(self.cfg, "CLAUDE.md"), "changed by someone\n")
        self.ok("backup.py", "restore", "--run", self.run_dir, "--apply")
        self.assertTrue(os.path.exists(stray), "restore never deletes files outside the backup")
        self.assertTrue(os.path.exists(os.path.join(self.cfg, ".env")))
        self.assertIn("changed by someone", open(os.path.join(self.cfg, "CLAUDE.md")).read(), "nothing was applied, so nothing is reverted")

    def approved(self, items, draft_edit):
        import hashlib
        draft = os.path.join(self.run_dir, "draft")
        os.system(f"rm -rf '{draft}'; cp -R '{os.path.join(self.run_dir, 'snap')}' '{draft}'")
        draft_edit(draft)
        p = write(os.path.join(self.run_dir, "items.jsonl"), "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items))
        write(os.path.join(self.run_dir, "approvals.json"), json.dumps({"items_sha256": hashlib.sha256(open(p, "rb").read()).hexdigest(),
              "status": {i["id"]: "approve" for i in items}}))
        return self.passed(p)

    def apply_(self, items):
        return run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))

    def test_held_items_stay_out_and_the_rest_applies(self):
        """Review #3: one «보류:» line made apply refuse every time (the draft still held the held item's change)."""
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        ev = [{"type": "ai-judgment", "note": "n"}]
        p = self.items([{"id": "P1", "action": "지움", "file": "config/CLAUDE.md", "lines": [3, 3], "effect": "e", "evidence": ev},
                        {"id": "P2", "action": "지움", "file": "config/CLAUDE.md", "lines": [4, 4], "effect": "e", "evidence": ev}])
        self.ok("draft.py", "apply", "--run", self.run_dir)
        self.ok("ledger.py", "fill", "--run", self.run_dir, "--items", p, "--after", os.path.join(self.run_dir, "draft"))
        self.passed(p)
        reply = write(os.path.join(self.d, "reply.txt"), "승인: P1\n보류: P2\n")
        self.assertEqual(self.approve(p, reply)[0], 0)
        out_d = os.path.join(self.run_dir, "draft-approved")
        self.ok("draft.py", "apply", "--run", self.run_dir, "--approvals", os.path.join(self.run_dir, "approvals.json"), "--out", out_d)
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", p, "--approvals", os.path.join(self.run_dir, "approvals.json"),
                        "--draft", out_d)
        self.assertEqual(code, 0, out)
        g = open(os.path.join(self.cfg, "CLAUDE.md")).read()
        self.assertNotIn("불확실하면", g, "the approved item is applied")
        self.assertIn("설명은 쉽게", g, "the held one is not")
        self.assertEqual(common_sha(p), json.load(open(os.path.join(self.run_dir, "check.ok")))["items_sha256"], "items unchanged by the rebuild")

    def test_apply_never_writes_outside_the_config_root(self):
        """Recheck #1 (defense in depth): a live path that really sits outside the config root is refused before writing."""
        import shutil
        outside = os.path.join(self.d, "outside")
        os.makedirs(outside)
        shutil.copy(os.path.join(self.cfg, "CLAUDE.md"), os.path.join(outside, "CLAUDE.md"))
        snap = json.load(open(os.path.join(self.run_dir, "snap.json")))
        snap["config/CLAUDE.md"]["live"] = os.path.join(outside, "CLAUDE.md")
        json.dump(snap, open(os.path.join(self.run_dir, "snap.json"), "w"))
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}],
                              lambda d: write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n"))
        code, out = self.apply_(items)
        self.assertEqual(code, 4, out)
        self.assertIn("outside", out)
        self.assertIn("불확실하면", open(os.path.join(outside, "CLAUDE.md")).read())

    def test_apply_needs_a_passing_check_of_these_items(self):
        """Review #1: nothing read check.ok — items that never passed the checks (or held ones) could be applied."""
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}],
                              lambda d: write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n"))
        os.remove(os.path.join(self.run_dir, "check.ok"))
        code, out = self.apply_(items)
        self.assertEqual(code, 4, out)
        self.assertIn("check", out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_restore_reverts_only_what_apply_wrote_and_only_if_unchanged(self):
        """Review #7: restore overwrote every backed-up file that differed, including later good edits."""
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}],
                              lambda d: write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n"))
        code, out = self.apply_(items)
        self.assertEqual(code, 0, out)
        later = write(os.path.join(self.cfg, MEM, "go.md"), "---\nname: go\ndescription: 계획된 단계\n---\n나중에 고친 정상 수정\n")
        code, out = run("backup.py", "restore", "--run", self.run_dir)
        self.assertIn("dry run", out, "without --apply it only shows what would change")
        self.ok("backup.py", "restore", "--run", self.run_dir, "--apply")
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read(), "the file apply wrote comes back")
        self.assertIn("나중에 고친 정상 수정", open(later).read(), "a file apply never wrote is left alone")
        write(os.path.join(self.cfg, "CLAUDE.md"), "# rules\n\n- 적용 뒤 사람이 또 고침\n")
        code, out = self.apply_(items)
        code, out = run("backup.py", "restore", "--run", self.run_dir, "--apply")
        self.assertIn("not overwritten", out, "a file changed after apply is reported, not overwritten")
        self.assertIn("적용 뒤 사람이 또 고침", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_delete_target_changed_is_refused_before_writing(self):
        """Review #11: a file to delete that changed since the copy was skipped silently and counted as deleted."""
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        ids = [u["uid"] for u in self.units if u["file"].endswith("go.md")]
        items = self.approved([{"id": "P1", "action": "지움", "file": "config/" + MEM + "/go.md", "units": ids, "whole": True}],
                              lambda d: os.remove(os.path.join(d, "config", MEM, "go.md")))
        write(os.path.join(self.cfg, MEM, "go.md"), "---\nname: go\ndescription: 계획된 단계\n---\n그사이 바뀜\n")
        code, out = self.apply_(items)
        self.assertEqual(code, 4, out)
        self.assertIn("changed since the frozen copy", out)
        self.assertIn("그사이 바뀜", open(os.path.join(self.cfg, MEM, "go.md")).read())

    def test_apply_rolls_back_on_any_error(self):
        """Review #10: only RuntimeError rolled back; an OS error or Ctrl-C left half-written files."""
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        g = self.uid("go.md", "진행한다")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}, {"id": "P2", "action": "지움", "units": [g["uid"]]}],
                              lambda d: (write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n"),
                                         write(os.path.join(d, "config", MEM, "go.md"), "---\nname: go\ndescription: 계획된 단계\n---\n")))
        os.chmod(os.path.join(self.cfg, MEM), 0o500)  # the second write fails with a permission error
        try:
            code, out = self.apply_(items)
        finally:
            os.chmod(os.path.join(self.cfg, MEM), 0o755)
        self.assertNotEqual(code, 0, out)
        self.assertIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read(), "the first file is put back")

    def test_apply_refuses_when_live_changed(self):
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}],
                              lambda d: write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n"))
        write(os.path.join(self.cfg, "CLAUDE.md"), "edited by another session\n")
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))
        self.assertEqual(code, 4, out)
        self.assertIn("changed since the frozen copy", out)
        self.assertEqual(open(os.path.join(self.cfg, "CLAUDE.md")).read(), "edited by another session\n")

    def test_apply_refuses_unapproved_draft_change(self):
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}],
                              lambda d: write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n"))
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))
        self.assertEqual(code, 4, out)
        self.assertIn("not covered by approved items", out)
        self.assertIn("설명은 쉽게", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_apply_ignores_files_that_are_not_targets(self):
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        def edit(d):
            write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n")
            write(os.path.join(d, "tool", ".cache", "id.json"), "{}")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}], edit)
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))
        self.assertEqual(code, 0, out)
        self.assertIn("ignored 1 files", out)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, "tool")))

    def test_apply_works_when_everything_lines_up(self):
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}],
                              lambda d: write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n"))
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))
        self.assertEqual(code, 0, out)
        self.assertNotIn("불확실하면", open(os.path.join(self.cfg, "CLAUDE.md")).read())

    def test_apply_keeps_file_permissions(self):
        """A reviewer saw a 644 file come back 600 after apply (the temp file's mode replaced the original)."""
        live = os.path.join(self.cfg, "CLAUDE.md")
        os.chmod(live, 0o644)
        self.ok("backup.py", "snapshot", "--run", self.run_dir)
        u = self.uid("CLAUDE.md", "불확실하면")
        items = self.approved([{"id": "P1", "action": "지움", "units": [u["uid"]]}],
                              lambda d: write(os.path.join(d, "config", "CLAUDE.md"), "# rules\n\n- 설명은 쉽게 한다.\n"))
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))
        self.assertEqual(code, 0, out)
        self.assertEqual(os.stat(live).st_mode & 0o777, 0o644)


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
        items = write(os.path.join(self.run_dir, "items.jsonl"), "")
        write(os.path.join(self.run_dir, "approvals.json"), json.dumps({"items_sha256": __import__("hashlib").sha256(b"").hexdigest(), "status": {}}))
        code, out = run("backup.py", "apply", "--run", self.run_dir, "--items", items, "--approvals", os.path.join(self.run_dir, "approvals.json"))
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
