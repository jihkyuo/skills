#!/usr/bin/env python3
"""One command per stretch of work, so the conversation pays one round trip instead of ten.

  start   --harness H [--copy ROOT] [--parent DIR ...] [--run RUN]   run folder, prompt bytes, own messages, repo candidates
  prepare --run RUN [--exclude PATH ...]                            decide, scan, hooks, contexts, frozen copy, docs and
                                                                    limits, machine checks, triage, units, cost estimate
  audit   --run RUN --budget USD [--model M] [--max S]              launch the units, wait, findings -> RUN/findings.md
  wait    --run RUN [--max S]                                       keep waiting after exit 3 (then the same tail)
  check   --run RUN [--items I] [--not-proposed F]                  fill, draft lint, item check, coverage, account, render
  draft   --run RUN                                                 skeleton (once) + your edits + rebuilt draft + index repair + check
  index   --run RUN [--model M]                                     index lines over 80%: one rewrite runner + checked apply (+1 retry)
  apply   --run RUN [--model M] [--reaudit-usd N] [--max S]         backup, apply, lint after, then reaudit
  reaudit --run RUN [--model M] [--reaudit-usd N] [--max S]         one official runner over what changed (budget permitting)
  mirror-plan --run RUN [--max-lines N]                             mirror reading list and its cost estimate (no spend)
  mirror  --run RUN [--model M] [--max S]                           run both mirror prompts byte-for-byte, save, confirm
  cost    --run RUN                                                 cost per runner: cache writes (5m / 1h), reads, output
  clean   --run RUN [--keep-backup] [--yes]                         what deleting the run folder removes; --yes deletes it

Exit 0 = done, 3 = runners still running (run `wait`), anything else = stopped; the printed lines say why.
Harness specifics (runner command, prices, run folder) come from the harness file's locations block.
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import common  # noqa: E402


def py(script, *args, quiet=False, tail=12):
    p = subprocess.run([sys.executable, os.path.join(HERE, script), *map(str, args)], capture_output=True, text=True)
    out = (p.stdout + p.stderr).strip()
    if not quiet and out:
        lines = out.splitlines()
        print(f"[{script} {args[0]}] " + ("\n".join(lines[-tail:]) if len(lines) > tail else out))
    return p.returncode, out


def cfg(run):
    return json.load(open(os.path.join(run, "steps.json"), encoding="utf-8"))


def save_cfg(run, c):
    json.dump(c, open(os.path.join(run, "steps.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def loc_of(run):
    return common.harness(cfg(run)["harness"])


# ---------------------------------------------------------------------------- runner commands and money
def runner_cmd(loc, usd, tools, dirs=(), model=None, system_file=None, persist=False):
    r = loc["runner"]
    sub = lambda parts, **kw: [p.format(**kw) for p in parts]
    cmd = list(r["cmd"]) + sub(r["budget"], usd=f"{usd:.2f}") + sub(r["tools"], tools=tools)
    for d in dirs:
        cmd += sub(r["add_dir"], dir=d)
    if model:
        cmd += sub(r["model"], model=model)
    if system_file:
        cmd += sub(r["system_file"], file=system_file)
    if not persist:
        cmd += list(r.get("no_persist", []))
    return cmd


def estimate(loc, kind, nbytes):
    e, p = loc["estimate"], loc["prices_per_mtok"]
    tok = nbytes / e["bytes_per_token"]
    if kind == "official":
        tok += e["official_base_tokens"]
        usd = tok * p["write_5m"] + e["official_turns"] * tok * 0.6 * p["read"] + e["official_out"] * p["output"]
    else:
        usd = (tok + 2000) * p["write_5m"] + e["rubric_out"] * p["output"]
    return round(usd / 1e6, 2)


def cap_of(est):
    """A runner's cap: a little over its estimate (estimates now match the measured runs), at least $0.5."""
    return max(0.5, round(est * 1.3, 1))


def usage_rows(paths):
    rows = []
    for out in paths:
        try:
            raw = open(out, encoding="utf-8", errors="replace").read()
            d = json.loads(raw[raw.find("{"):])
        except (OSError, ValueError):
            continue
        u = d.get("usage") or {}
        cc = u.get("cache_creation") or {}
        rows.append({"name": os.path.basename(out)[:-4], "usd": round(d.get("total_cost_usd") or 0, 3), "turns": d.get("num_turns"),
                     "write_5m": cc.get("ephemeral_5m_input_tokens", 0), "write_1h": cc.get("ephemeral_1h_input_tokens", 0),
                     "read": u.get("cache_read_input_tokens", 0), "input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0),
                     "subtype": d.get("subtype")})
    return rows


def wait_units(run, max_s):
    code, _ = py("runner.py", "wait", "--dir", os.path.join(run, "audit"), "--run", run, "--max", max_s)
    return code


# ---------------------------------------------------------------------------- start / prepare
def start(a):
    loc = common.harness(a.harness)
    run = os.path.abspath(os.path.expanduser(a.run or os.path.join(loc["run_root"], datetime.datetime.now().strftime("%Y%m%d-%H%M"))))
    for d in ("mirror/runs", "audit"):
        os.makedirs(os.path.join(run, d), exist_ok=True)
    base = os.path.dirname(os.path.abspath(os.path.expanduser(loc["run_root"])))
    if run.startswith(base + os.sep):
        os.chmod(base, 0o700)  # run folders hold message extracts and backups
    save_cfg(run, {"harness": os.path.abspath(a.harness), "copy": os.path.abspath(os.path.expanduser(a.copy)) if a.copy else None,
                   "started": datetime.datetime.now().isoformat(timespec="seconds")})
    code, _ = py("mirror.py", "check")
    if code:
        print("STOP: the mirror prompts are not the originals")
        return 2
    code, out = py("messages.py", "extract", "--harness", a.harness, "--out", os.path.join(run, "mirror"), "--run", run, quiet=True)
    stats = json.load(open(os.path.join(run, "mirror", "stats.json"))) if os.path.exists(os.path.join(run, "mirror", "stats.json")) else {}
    if code:
        print("STOP: " + out.splitlines()[-1])
        return 2
    args = ["roots", "--harness", a.harness, "--run", run, "--messages", os.path.join(run, "mirror", "messages.jsonl")]
    args += ["--copy-mode"] if a.copy else sum((["--parent", p] for p in a.parent or []), [])
    py("inventory.py", *args, tail=25)
    if os.path.exists(os.path.join(run, "mirror", "messages.jsonl")) and "prices_per_mtok" in loc:
        mirror_plan(argparse.Namespace(run=run, max_lines=300), quiet=True)
        est = cfg(run).get("mirror_estimate")
        print(f"ask once: 거울(어워즈·뒷담화 글)도 볼까요? 대화 {stats.get('human')}건, 예상 ${est} — "
              "yes: steps.py mirror (nothing runs before that)")
    print(f"RUN={run}")
    print(f"own messages {stats.get('human')} ({(stats.get('first') or '')[:10]} ~ {(stats.get('last') or '')[:10]}); "
          f"unread transcript lines {stats.get('unread_lines')}")
    print("next: gate 1 (repos to include, budget) -> steps.py prepare")
    return 0


def confirm_links(a):
    return py("inventory.py", "confirm-links", "--run", a.run, *sum((["--link", x] for x in a.link), []))[0]


def limits_auto(run, loc):
    """Find the doc sentence that states the index limit and record it; fall back (a gap) when it is not there."""
    lim = loc["default_limits"]
    lines, kb = str(lim["memory_index_max_lines"]), f"{lim['memory_index_max_bytes'] // 1000}KB"
    p = os.path.join(run, "docs", "memory.txt")
    if os.path.exists(p):
        text = common.norm(open(p, encoding="utf-8").read())
        for s in re.split(r"(?<=[.!?。])\s+", text):
            if re.search(rf"\b{lines}\b", s) and kb in s:
                code, _ = py("docs.py", "limits", "--harness", cfg(run)["harness"], "--run", run, "--doc", "memory", "--quote", s,
                             "--set", f"memory_index_max_lines={lines}", f"memory_index_max_bytes={kb}",
                             "--unit", "KB read as 1000 bytes (the smaller reading)")
                if code == 0:
                    return True
    py("docs.py", "limits", "--harness", cfg(run)["harness"], "--run", run, "--fallback")
    return False


def prepare(a):
    run, c = a.run, cfg(a.run)
    h, loc = c["harness"], common.harness(c["harness"])
    steps = [("inventory.py", "decide", "--run", run, *sum((["--exclude", x] for x in a.exclude or []), [])),
             ("inventory.py", "scan", "--harness", h, "--run", run, *(["--root", c["copy"]] if c["copy"] else [])),
             "links?",
             ("messages.py", "hooks", "--harness", h, "--out", os.path.join(run, "hooks-observed.json")),
             ("inventory.py", "hooks", "--harness", h, "--run", run, "--observed", os.path.join(run, "hooks-observed.json")),
             ("inventory.py", "contexts", "--harness", h, "--run", run),
             ("inventory.py", "snap", "--run", run)]
    for s in steps:
        if s == "links?":  # a top-level link into the home AI folder waits for the person's yes before anything is copied
            inv = json.load(open(os.path.join(run, "inventory.json")))
            ask = [x for x in inv.get("linked_roots", []) if x["status"] == "needs_confirm"]
            for x in inv.get("linked_roots", []):
                if x["status"] == "refused":
                    print(f"not followed: {x['link']} → {x['real']} (outside the home AI settings folders) — its files are a gap")
            if ask:
                print("STOP — ask once: 실제 위치는 여기입니다, 맞나요?\n" + "\n".join(f"  {x['link']} → {x['real']}" for x in ask)
                      + f"\nyes: python3 {os.path.abspath(__file__)} confirm-links --run {run} " + " ".join(f"--link {x['link']}" for x in ask)
                      + " — then prepare again")
                return 2
            continue
        code, out = py(*s, quiet=True)
        if code:
            print(f"STOP at {s[0]} {s[1]}:\n{out[-1500:]}")
            return 2
    py("docs.py", "fetch", "--harness", h, "--run", run, quiet=True)
    verified = limits_auto(run, loc)
    lint_args = ["check", "--root", os.path.join(run, "snap"), "--limits", os.path.join(run, "limits.json"),
                 "--contexts", os.path.join(run, "contexts.json"), "--json", os.path.join(run, "lint-before.json"), "--max-warnings", "0"]
    py("lint.py", *lint_args, quiet=True)
    py("ledger.py", "units", "--root", os.path.join(run, "snap"), "--out", os.path.join(run, "units-src.jsonl"), quiet=True)
    code, out = py("inventory.py", "units", "--run", run, tail=4)
    if code:
        return 2
    lint = json.load(open(os.path.join(run, "lint-before.json")))["stats"]
    plan = []
    for u in json.load(open(os.path.join(run, "units.json"))):
        official = u["producer_hint"] == "official-tool"
        nbytes = sum(os.path.getsize(os.path.join(run, "snap", f)) for f in u["files"]) if official else \
            os.path.getsize(os.path.join(run, "audit", u["id"] + ".prompt"))
        est = estimate(loc, "official" if official else "rubric", nbytes)
        plan.append({"unit": u["id"], "kind": "official" if official else "rubric", "files": len(u["files"]), "estimate": est, "cap": cap_of(est)})
    lim_v = json.load(open(os.path.join(run, "limits.json")))["values"]
    for rel in __import__("ledger").index_files(os.path.join(run, "snap")):
        b = os.path.getsize(os.path.join(run, "snap", rel))
        if b > 0.8 * int(lim_v["memory_index_max_bytes"]):  # likely needs the rewrite runner after the deletions
            n = sum(1 for ln in open(os.path.join(run, "snap", rel), encoding="utf-8") if ln.lstrip().startswith(("- [", "* [")))
            e, pr = loc["estimate"], loc["prices_per_mtok"]
            est = round(((b / e["bytes_per_token"] + e["runner_base_tokens"]) * pr["write_5m"] + n * e.get("rewrite_out_per_line", 70) * pr["output"]) / 1e6, 2)
            plan.append({"unit": "index", "kind": "rewrite", "files": 1, "estimate": est, "cap": max(0.5, round(est * 1.6, 1))})
    json.dump(plan, open(os.path.join(run, "plan.json"), "w"), indent=1)
    st = common.load_state(run)
    print(f"limits {'verified against the official doc' if verified else 'NOT verified (fallback = gap)'}; "
          f"machine checks: errors {lint['errors']}, broken links {lint['broken_links']}, unloaded index lines {lint['unloaded_index_lines']}, "
          f"conflict candidates {lint['conflict_candidates']}")
    print("| unit | kind | files | estimate | cap |\n|---|---|---|---|---|")
    for p in plan:
        print(f"| {p['unit']} | {p['kind']} | {p['files']} | ${p['estimate']} | ${p['cap']} |")
    est_audit = sum(p["estimate"] for p in plan if p["kind"] != "rewrite")
    est_re = plan[0]["estimate"] if plan else 0
    rw = [p for p in plan if p["kind"] == "rewrite"]
    print(f"first audit ~${est_audit:.2f} (caps ${sum(p['cap'] for p in plan if p['kind'] != 'rewrite'):.1f}) · re-audit ~${est_re:.2f} "
          f"(cap ${cap_of(est_re):.1f})" + (f" · index rewrite ~${rw[0]['estimate']} (cap ${rw[0]['cap']})" if rw else ""))
    print(f"scope now {st['scope']} (units not run yet count as gaps); gaps besides units: "
          + str(sum(1 for g in st["gaps"] if g.get("source") != "runner")))
    print("next: gate 1 budget -> steps.py audit --budget <USD>")
    return 0


# ---------------------------------------------------------------------------- audit
def launch_units(run, units, snapdir, model):
    loc = loc_of(run)
    if "runner" not in loc:
        print("STOP: this harness file has no runner block — launch runners one by one as the harness file says")
        return 2
    plan = {p["unit"]: p for p in json.load(open(os.path.join(run, "plan.json")))} if os.path.exists(os.path.join(run, "plan.json")) else {}
    for u in units:
        official = u["producer_hint"] == "official-tool"
        if official:
            nbytes = sum(os.path.getsize(os.path.join(snapdir, f)) for f in u["files"] if os.path.exists(os.path.join(snapdir, f)))
            cap = plan.get(u["id"], {}).get("cap") or cap_of(estimate(loc, "official", nbytes))
            cmd = runner_cmd(loc, cap, loc["runner"]["read_tools"], [snapdir], model)
            extra = ["--producer", "official-tool", "--tool", loc["runner"]["official_tool"]]
        else:
            cap = plan.get(u["id"], {}).get("cap") or 1.5
            cmd = runner_cmd(loc, cap, "", [], model)
            extra = ["--producer", "rubric-model"]
        code, out = py("runner.py", "launch", "--run", run, "--dir", os.path.join(run, "audit"), "--name", u["id"], *extra,
                       "--unit", u["id"], "--stdin", os.path.join(run, "audit", u["id"] + ".prompt"), "--budget", cap, "--", *cmd)
        if code:
            print(f"STOP: {u['id']} not launched")
            return code
    return 0


def findings_md(run, scope):
    rows = [json.loads(l) for l in open(os.path.join(run, "audit", "findings.jsonl"), encoding="utf-8")] \
        if os.path.exists(os.path.join(run, "audit", "findings.jsonl")) else []
    us = {u["id"]: u for u in json.load(open(os.path.join(run, "units.json")))}
    re_ids = {k for k, u in us.items() if u.get("reaudit_of")}
    keep = lambda unit: (unit in re_ids) == (scope == "reaudit")
    out = ["# 찾은 것 (항목을 만들 재료)", "", "## 공식 점검 — 지적 id | 위치 | 권고 | 지적", ""]
    for f in rows:
        if f.get("section_kind") == "finding" and keep(f["unit"]):
            loc = f"{f.get('file')}:{(f.get('span') or [''])[0]}" if f.get("atomic") else "(위치 여럿)"
            out.append(f"- {f['finding']} | {loc} | {f.get('recommendation')} | {re.sub(chr(10), ' ', f['claim'])[:240]}")
    import ledger
    for done in sorted(glob.glob(os.path.join(run, "audit", "*.done"))):
        d = json.load(open(done))
        name = os.path.basename(done)[:-5]
        if d.get("producer") == "rubric-model" and keep(d.get("unit")) and common.runner_ok(done)[0]:
            out += ["", f"## 빈 곳 점검 {name} — 파일 | 판정 | 행", ""]
            out += [f"- {r['file']} | {r['verdict']} | {r['row'][:240]}" for r in ledger.rubric_rows(done[:-5] + ".out")]
    if scope != "reaudit":
        lint = json.load(open(os.path.join(run, "lint-before.json")))
        out += ["", "## 기계 검사 오류", ""] + [f"- {e[:240]}" for e in lint["errors"]]
    open(os.path.join(run, "findings.md"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    return os.path.join(run, "findings.md")


def tail(run, phase):
    py("ledger.py", "findings", "--run", run)
    p = findings_md(run, phase)
    st = common.refresh_unit_gaps(run)
    for r in usage_rows(sorted(glob.glob(os.path.join(run, "audit", "*.out")))):
        print(f"  {r['name']}: ${r['usd']} · {r['turns']} turns · write 5m {r['write_5m']} / 1h {r['write_1h']} · read {r['read']} · out {r['output']}")
    if phase == "reaudit":
        py("ledger.py", "account", "--run", run, "--items", os.path.join(run, "items.jsonl"), "--not-proposed",
           os.path.join(run, "not-proposed.jsonl"), "--scope", "reaudit", "--out", os.path.join(run, "accounting-reaudit.md"))
        print(f"re-audit gaps {len(st.get('reaudit_gaps') or [])} -> new findings on changed lines go back to step 3")
    else:
        unread = st.get("unread") or {}
        print(f"scope={st['scope']}; memory not inlined {len(unread.get('none', []))}, partly {len(unread.get('partly', []))} (RUN/triage.json)")
    print(f"read: {p}")
    return 0


def audit(a):
    run = a.run
    py("runner.py", "budget", "--run", run, "--usd", a.budget)
    us = [u for u in json.load(open(os.path.join(run, "units.json"))) if not u.get("reaudit_of")]
    done_ok = {u["id"] for u in us if any(common.runner_ok(d)[0] for d in glob.glob(os.path.join(run, "audit", "*.done"))
                                          if json.load(open(d)).get("unit") == u["id"])}
    code = launch_units(run, [u for u in us if u["id"] not in done_ok], os.path.join(run, "snap"), a.model)
    if code:
        return code
    c = cfg(run)
    c.update(phase="audit", model=a.model)
    save_cfg(run, c)
    return wait(a)


BODY_PASS = "## 본문 전체로 다시 보는 두 번째 점검"


def body_pass(run, model):
    """Second gap pass, once: the files the first pass could judge only with their body («본문 필요»), whole this time.
    Files with a finished-work signal first, then the rest, up to the harness byte cap; those left over stay «unread»."""
    us = json.load(open(os.path.join(run, "units.json")))
    if any(u["id"] == "U2b" for u in us):
        return False
    import draft as _draft
    al_p = os.path.join(run, "aliases.json")
    aliases = json.load(open(al_p)) if os.path.exists(al_p) else {}
    snap = json.load(open(os.path.join(run, "snap.json")))
    need = []
    for d in sorted(glob.glob(os.path.join(run, "audit", "*.done"))):
        if json.load(open(d)).get("producer") != "rubric-model" or not common.runner_ok(d)[0]:
            continue
        for r in _draft.gap_rows(d[:-5] + ".out", aliases):
            if r["verdict"] == "그대로" and re.search(r"본문\s*(이\s*)?(필요|확인)", r.get("raw", "")) and r["file"] in snap:
                need.append(r["file"])
    need = sorted(set(need))
    if not need:
        return False
    tri_p = os.path.join(run, "triage.json")
    tri = json.load(open(tri_p)) if os.path.exists(tri_p) else {}
    need.sort(key=lambda f: (not any("끝난 작업" in x for x in tri.get(f, {}).get("reasons", [])), f))
    cap = loc_of(run).get("estimate", {}).get("body_pass_max_bytes", 60000)
    rubric = open(os.path.join(SK, "references", "audit-rubric.md"), encoding="utf-8").read()
    blocks, size, picked = [], 0, []
    for f in need:
        text = open(os.path.join(run, "snap", f), encoding="utf-8", errors="replace").read()
        b = f"=== {f} [본문 전체] ===\n" + "\n".join(f"{i}| {ln}" for i, ln in enumerate(text.splitlines(), 1))
        if size + len(b.encode()) > cap and picked:
            break
        blocks.append(b)
        size += len(b.encode())
        picked.append(f)
    prompt = "\n\n".join([rubric, BODY_PASS,
                           "첫 점검이 앞부분만 보고 «본문 필요»라고 한 파일들이다. 이번에는 본문 전체가 붙어 있다. 파일마다 행 하나로 판정한다.",
                           "\n\n".join(blocks)]) + "\n"
    open(os.path.join(run, "audit", "U2b.prompt"), "w", encoding="utf-8").write(prompt)
    us.append({"id": "U2b", "files": picked, "producer_hint": "rubric-model"})
    json.dump(us, open(os.path.join(run, "units.json"), "w"), ensure_ascii=False, indent=1)
    est = estimate(loc_of(run), "rubric", len(prompt.encode()))
    plan_p = os.path.join(run, "plan.json")
    plan = json.load(open(plan_p)) if os.path.exists(plan_p) else []
    plan.append({"unit": "U2b", "kind": "rubric", "files": len(picked), "estimate": est, "cap": cap_of(est)})
    json.dump(plan, open(plan_p, "w"), indent=1)
    left = len(need) - len(picked)
    print(f"second gap pass U2b: {len(picked)} files with their whole body (estimate ${est})" + (f"; {left} left unread (cap)" if left else ""))
    if launch_units(run, [{"id": "U2b", "files": picked, "producer_hint": "rubric-model"}], os.path.join(run, "snap"), model) != 0:
        # not launched (e.g. budget): an optional pass must not turn the whole run partial — its files stay «unread»
        json.dump([u for u in us if u["id"] != "U2b"], open(os.path.join(run, "units.json"), "w"), ensure_ascii=False, indent=1)
        common.refresh_unit_gaps(run)
        print("second gap pass not launched — those files stay listed as not judged (unread)")
        return False
    return True


def wait(a):
    run = a.run
    if wait_units(run, a.max) == 3:
        print(f"runners still running — run: python3 {os.path.abspath(__file__)} wait --run {run}")
        return 3
    if cfg(run).get("phase", "audit") == "audit" and body_pass(run, getattr(a, "model", None) or cfg(run).get("model")):
        if wait_units(run, a.max) == 3:
            print(f"runners still running — run: python3 {os.path.abspath(__file__)} wait --run {run}")
            return 3
    return tail(run, cfg(run).get("phase", "audit"))


# ---------------------------------------------------------------------------- check / apply
def lint_waiting(run, errors):
    """(waiting, rest): index-size errors of an index whose rewrite sheet asked for a merge wait on that gate-2 question;
    every other error still blocks the proposal."""
    p = os.path.join(run, "index-sheet.json")
    files = {k for k, v in (json.load(open(p, encoding="utf-8")).get("files", {}) if os.path.exists(p) else {}).items() if v.get("merge_needed")}
    size = re.compile(r"index over the limit|keep it under 80%")
    waiting = [e for e in errors if size.search(e) and e.split(":", 1)[0] in files]
    return waiting, [e for e in errors if e not in waiting]


def check(a):
    run = a.run
    items = a.items or os.path.join(run, "items.jsonl")
    notp = a.not_proposed or os.path.join(run, "not-proposed.jsonl")
    draft, snap = os.path.join(run, "draft"), os.path.join(run, "snap")
    results = []
    results.append(py("ledger.py", "fill", "--run", run, "--items", items, "--after", draft, tail=8)[0])
    code, _ = py("lint.py", "check", "--root", draft, "--baseline", snap, "--limits", os.path.join(run, "limits.json"),
                 "--contexts", os.path.join(run, "contexts.json"), "--json", os.path.join(run, "lint-draft.json"), "--max-warnings", "0", quiet=True)
    ld = json.load(open(os.path.join(run, "lint-draft.json")))
    waiting, rest = lint_waiting(run, ld["errors"])
    print(f"[lint.py check] errors {len(rest)} · conflict candidates {len(ld['candidates'])} (all in lint-draft.json)"
          + "".join(f"\n  {e[:200]}" for e in rest[:6])
          + (f"\n  waiting on the merge question (gate 2): {len(waiting)} index-size error(s) — the proposal asks it" if waiting else ""))
    results.append(1 if rest else 0)
    if not waiting and os.path.exists(os.path.join(run, "questions.md")):
        os.remove(os.path.join(run, "questions.md"))
    if waiting:
        open(os.path.join(run, "questions.md"), "w", encoding="utf-8").write(
            "- 메모리 목차가 줄마다 90바이트 아래로 깎아야만 한도에 든다. 뜻을 잃지 않게 비슷한 주제 파일을 하나로 합칠까요? "
            "(합칠 후보는 진행자가 제안한다. 합치지 않으면 목차 뒤쪽 줄이 세션 시작에 읽히지 않는다.)\n")
    results.append(py("ledger.py", "check", "--run", run, "--items", items, tail=15)[0])
    results.append(py("ledger.py", "coverage", "--run", run, "--items", items, "--before", snap, "--after", draft, tail=15)[0])
    results.append(py("ledger.py", "account", "--run", run, "--items", items, "--not-proposed", notp, tail=15)[0])
    code, out = py("ledger.py", "render", "--run", run, "--items", os.path.join(run, "items-checked.jsonl"), quiet=True)
    open(os.path.join(run, "render.md"), "w", encoding="utf-8").write(out + "\n")
    py("ledger.py", "proposal", "--run", run, "--items", os.path.join(run, "items-checked.jsonl"), "--out", os.path.join(run, "proposal.md"))
    bad = sum(1 for r in results if r)
    ok_p = os.path.join(run, "check.ok")
    if bad:
        if os.path.exists(ok_p):
            os.remove(ok_p)
    else:  # what gate 2 may show: these exact items passed every check
        json.dump({"items_sha256": common.sha256_file(items)}, open(ok_p, "w"))
        print(f"answer tag for these items: #{common.sha256_file(items)[:6]} (needed in the answer when the harness cannot read the conversation)")
    print(f"draft checks: {len(results) - bad}/{len(results)} pass" + ("" if not bad else " — fix and run check again")
          + f"; files: {os.path.join(run, 'proposal.md')} (four cells), {os.path.join(run, 'accounting.md')}, {os.path.join(run, 'render.md')}")
    return 1 if bad else 0


def draft(a):
    """Skeleton (first time) → your edits merged → draft rebuilt → index repair item → every check. Prints only what needs you."""
    run = a.run
    items = os.path.join(run, "items.jsonl")
    if not os.path.exists(items):
        if py("draft.py", "skeleton", "--run", run)[0]:
            return 2
    lim = os.path.join(run, "limits.json")
    idx = os.path.join(run, "items-index.jsonl")
    for attempt in (1, 2):
        if py("draft.py", "apply", "--run", run)[0]:
            return 2
        py("ledger.py", "index-fix", "--run", run, "--before", os.path.join(run, "snap"), "--after", os.path.join(run, "draft"), "--out", idx, quiet=True)
        rows = [json.loads(l) for l in open(items, encoding="utf-8") if l.strip()]
        rows = [r for r in rows if r.get("kind") != "index-repair"] + [json.loads(l) for l in open(idx, encoding="utf-8") if l.strip()] \
            if os.path.exists(idx) else rows
        with open(items, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        if attempt == 2:
            break
        # an index that only fits by cutting every line under 90 bytes: propose merges as question items, once, then rebuild
        py("draft.py", "index-sheet", "--run", run, "--limits", lim, quiet=True)
        sheet_p = os.path.join(run, "index-sheet.json")
        if not (os.path.exists(sheet_p) and json.load(open(sheet_p)).get("merge_needed")):
            break
        code_, out_ = py("draft.py", "merge-plan", "--run", run, "--limits", lim, tail=3)
        if not os.path.exists(os.path.join(run, "items-edits.jsonl")):
            break
    if os.path.exists(os.path.join(run, "index-sheet.json")):  # the merges may have made room: judge the index afresh
        py("draft.py", "index-sheet", "--run", run, "--limits", lim, quiet=True)
    plan = py("ledger.py", "index-plan", "--root", os.path.join(run, "draft"), "--limits", lim, "--run", run, quiet=True)[1]
    code = check(a)
    need = [r for r in rows if r.get("needs") or r.get("question")]
    print(f"needs you ({len(need)}): write lines to {os.path.join(run, 'items-edits.jsonl')} like "
          '{"id": "S012", "new": "…"} · {"id": "S013", "drop": true} · {"id": "S014", "action": "그대로"}, then run draft again')
    for r in need:
        place = r.get("file", "") + (f":{r['lines'][0]}" if r.get("lines") else "")
        print(f"  {r['id']} {r.get('action')} {place} — {r.get('needs') and 'needs ' + r['needs'] or 'question'}: "
              f"{(r.get('question') or r.get('effect') or '')[:160]}")
    if "target" in plan and "already inside" not in plan:  # still over 80%: one rewrite runner, not many turns of yours
        print("index: " + plan.splitlines()[0] + f" — run: python3 {os.path.abspath(__file__)} index --run {run}, then draft again")
    return code


INDEX_PROMPT = """메모리 목차 줄의 설명을 다시 쓴다. 파일은 읽지도 고치지도 않는다. 아래 JSON만 본다.
규칙: {rules}
줄마다 `now`(지금 설명)를 `max_bytes` 안의 한 문장으로 다시 쓴다. `topic_description`은 그 주제 파일의 설명(참고용)이다.
{retry}출력은 JSON 객체 하나뿐이다: {{"<target>": "<새 설명>", ...}} — 설명 앞에 «—»나 링크를 붙이지 않는다.

{sheet}
"""


def index(a):
    """Rewrite the index lines that must shrink in one runner call (and one retry for refused lines), then check them."""
    run = a.run
    loc = loc_of(run)
    if "runner" not in loc:
        print("STOP: this harness file has no runner block — rewrite the lines in RUN/index-sheet.json yourself, then draft.py index-apply")
        return 2
    import runner
    d = os.path.join(run, "index")
    os.makedirs(d, exist_ok=True)
    for attempt in (1, 2):
        if attempt == 1:
            py("draft.py", "index-sheet", "--run", run, tail=4)
        sheet = json.load(open(os.path.join(run, "index-sheet.json"), encoding="utf-8"))
        if sheet.get("merge_needed") and not sheet["lines"]:
            print("index: the description cap would be under 90 bytes — no rewrite. Put «merge similar topic files» to the user "
                  "at gate 2 (with the candidates), apply that, then run draft and index again")
            return 0
        lines = sheet["lines"]
        retry = ""
        if attempt == 2:
            refused = json.load(open(os.path.join(run, "index-refused.json"), encoding="utf-8"))
            if not refused:
                break
            keep = {r["target"] for r in refused}
            lines = [x for x in lines if x["target"] in keep]
            why = {r["target"]: r["why"] for r in refused}
            for x in lines:
                x["refused_because"] = why[x["target"]]
            retry = "지난 답이 거절된 줄만 다시 준다(`refused_because`가 이유). 이유를 고쳐 다시 쓴다.\n"
        if not lines:
            print("index: nothing to rewrite")
            return 0
        prompt = INDEX_PROMPT.format(rules=sheet["rules"], retry=retry, sheet=json.dumps(lines, ensure_ascii=False, indent=0))
        pp = os.path.join(d, f"rewrite{attempt}.prompt")
        open(pp, "w", encoding="utf-8").write(prompt)
        e, pr = loc["estimate"], loc["prices_per_mtok"]
        est = round(((len(prompt.encode()) / e["bytes_per_token"] + e["runner_base_tokens"]) * pr["write_5m"]
                     + len(lines) * e.get("rewrite_out_per_line", 70) * pr["output"]) / 1e6, 2)
        cap = max(0.5, round(est * 1.6, 1))
        st = common.load_state(run)
        room = (st.get("budget_usd") or 0) - runner.spent(run)
        print(f"index rewrite {attempt}: {len(lines)} lines, estimate ${est}, cap ${cap}, budget left ${room:.2f}")
        if cap > room:
            print(f"STOP: the budget left does not cover it. Ask for ${cap - room:.2f} more (runner.py budget), then run index again")
            return 2
        name = f"rewrite{attempt}"
        if not os.path.exists(os.path.join(d, name + ".meta.json")):
            py("runner.py", "launch", "--run", run, "--dir", d, "--name", name, "--producer", "rewrite", "--stdin", pp, "--budget", cap,
               "--", *runner_cmd(loc, cap, "", [], a.model))
        if py("runner.py", "wait", "--dir", d, "--names", name, "--max", a.max)[0] == 3:
            print(f"still running — run again: python3 {os.path.abspath(__file__)} index --run {run}")
            return 3
        import ledger
        ans = os.path.join(d, name + ".answer.json")
        open(ans, "w", encoding="utf-8").write(ledger.out_text(os.path.join(d, name + ".out")))
        code, _ = py("draft.py", "index-apply", "--run", run, "--answers", ans, tail=8)
        if code == 0:
            break
    left = json.load(open(os.path.join(run, "index-refused.json"), encoding="utf-8"))
    print(f"index: {len(left)} lines still refused" + (" — write their new text to an answers file ({\"<target>\": \"…\"}) and run draft.py index-apply --answers it "
                                                   "(hand edits in RUN/draft are dropped by the next rebuild), then draft" if left else " — now run draft"))
    return 0


def written_tree(run):
    """What apply writes: the approved items only, rebuilt from the frozen copy (RUN/draft-approved)."""
    return os.path.join(run, "draft-approved")


def apply(a):
    run = a.run
    if not os.path.exists(os.path.join(run, "backup")):
        if py("backup.py", "snapshot", "--run", run)[0] or py("backup.py", "verify", "--run", run)[0]:
            print("STOP: backup failed")
            return 2
    tree = written_tree(run)
    if py("draft.py", "apply", "--run", run, "--approvals", os.path.join(run, "approvals.json"), "--out", tree)[0]:
        print("STOP: could not build the approved-only tree")
        return 2
    code, out = py("backup.py", "apply", "--run", run, "--items", os.path.join(run, "items.jsonl"),
                   "--approvals", os.path.join(run, "approvals.json"), "--draft", tree, tail=20)
    if code:
        print("STOP: apply refused (see above)")
        return code
    lim = os.path.join(run, "limits.json")
    py("lint.py", "check", "--root", tree, "--baseline", os.path.join(run, "snap"), "--limits", lim,
       "--json", os.path.join(run, "lint-after.json"), "--max-warnings", "0", tail=6)
    py("lint.py", "compare", os.path.join(run, "lint-before.json"), os.path.join(run, "lint-after.json"), tail=14)
    return reaudit(a)


def reaudit(a):
    """Re-audit only what changed, in one official-tool runner. Needs room in the run budget (asked at gate 1)."""
    run = a.run
    before = {u["id"] for u in json.load(open(os.path.join(run, "units.json")))}
    pending = [u for u in json.load(open(os.path.join(run, "units.json"))) if u.get("reaudit_of")
               and not glob.glob(os.path.join(run, "audit", u["id"] + ".meta.json"))]
    if not pending:
        py("inventory.py", "reaudit", "--run", run, "--after", written_tree(run))
        pending = [u for u in json.load(open(os.path.join(run, "units.json"))) if u["id"] not in before]
    if not pending:
        print("nothing changed — no re-audit")
        return 0
    loc = loc_of(run)
    st = common.load_state(run)
    import runner
    for u in pending:
        nbytes = sum(os.path.getsize(os.path.join(written_tree(run), f)) for f in u["files"])
        est = estimate(loc, "official", nbytes)
        usd = a.reaudit_usd or cap_of(est)
        room = (st.get("budget_usd") or 0) - runner.spent(run)
        print(f"re-audit {u['id']}: {len(u['files'])} files, estimate ${est}, cap ${usd}, budget left ${room:.2f}")
        if usd > room:
            print(f"STOP: the budget left does not cover the re-audit cap. Ask for ${usd - room:.2f} more, record it with "
                  f"runner.py budget, then: python3 {os.path.abspath(__file__)} reaudit --run {run}")
            return 2
        u["cap"] = usd
    plan_p = os.path.join(run, "plan.json")
    plan = json.load(open(plan_p)) if os.path.exists(plan_p) else []
    json.dump(plan + [{"unit": u["id"], "kind": "official", "files": len(u["files"]), "cap": u["cap"]} for u in pending], open(plan_p, "w"), indent=1)
    code = launch_units(run, [dict(u, producer_hint="official-tool") for u in pending], written_tree(run), a.model)
    if code:
        return code
    c = cfg(run)
    c.update(phase="reaudit")
    save_cfg(run, c)
    return wait(a)


# ---------------------------------------------------------------------------- mirror
def mirror_plan(a, quiet=False):
    run, c = a.run, cfg(a.run)
    loc = common.harness(c["harness"])
    root = c.get("copy") or os.path.expanduser(os.environ.get(loc["config_root_env"]) or loc["config_root_default"])
    m = os.path.join(run, "mirror")
    code, out = py("mirror.py", "brief", "--messages", os.path.join(m, "messages.jsonl"), "--out", os.path.join(m, "brief.md"),
                   "--config-root", root, "--max-lines", a.max_lines, quiet=True)
    if code:
        print("STOP: " + out)
        return 2
    info = json.loads(out.splitlines()[-1])
    guide = loc["mirror_guide"].format(human=info["human"], first=info["first"], last=info["last"], picked=info["picked"])
    ctx = os.path.join(m, "context.txt")
    open(ctx, "w", encoding="utf-8").write(guide + "\n\n" + open(os.path.join(m, "brief.md"), encoding="utf-8").read())
    e, p = loc["estimate"], loc["prices_per_mtok"]
    tok = os.path.getsize(ctx) / e["bytes_per_token"] + e["runner_base_tokens"]
    usd, each = 0.0, {}
    for i, name in enumerate(("awards", "gallery")):
        tok_in = tok + os.path.getsize(os.path.join(SK, "references", f"prompt-{name}.txt")) / e["bytes_per_token"]
        write = tok_in * (p["read"] if i else p["write_5m"])  # the second one starts later and reads the first one's cache
        each[name] = round((write + e["mirror_out"][name] * p["output"]) / 1e6, 2)
        usd += each[name]
    usd = round(usd, 2)
    c["mirror_estimate"], c["mirror_estimates"] = usd, each
    save_cfg(run, c)
    if quiet:
        return 0
    print(f"mirror: own messages {info['human']} ({info['first']} ~ {info['last']}), reading list {info['picked']} lines "
          f"({os.path.getsize(ctx) // 1000}KB) — estimate ${usd} for both. Ask before running: steps.py mirror")
    return 0


def mirror(a):
    run, c = a.run, cfg(a.run)
    loc = common.harness(c["harness"])
    m = os.path.join(run, "mirror")
    if "runner" not in loc:
        print("STOP: this harness file has no runner block — run the mirror as the harness file says")
        return 2
    if not os.path.exists(os.path.join(m, "context.txt")):
        print("STOP: run mirror-plan first (and ask)")
        return 2
    caps = {n: cap_of(v) for n, v in (c.get("mirror_estimates") or {"awards": 0.5, "gallery": 0.4}).items()}
    cap = max(caps.values())
    if not glob.glob(os.path.join(m, "runs", "*.meta.json")):  # the person approved the mirror estimate: make room for its caps
        import runner
        st = common.load_state(run)
        need = round(runner.spent(run) + sum(caps.values()), 2)
        if (st.get("budget_usd") or 0) < need:
            st["budget_usd"] = need
            common.save_state(run, st)
            print(f"run budget raised to ${need:.2f} for the two mirror runners (cap ${cap} each)")
    for i, name in enumerate(("awards", "gallery")):
        if os.path.exists(os.path.join(m, "runs", name + ".meta.json")):
            continue  # launched before: only wait
        if i:
            time.sleep(15)  # the shared prefix (system prompt + reading list) is cached by the first one by now
        cmd = runner_cmd(loc, caps.get(name, cap), "", [], a.model, system_file=os.path.join(m, "context.txt"), persist=True)
        py("runner.py", "launch", "--run", run, "--dir", os.path.join(m, "runs"), "--name", name, "--producer", "mirror", "--cwd", m,
           "--stdin", os.path.join(SK, "references", f"prompt-{name}.txt"), "--budget", caps.get(name, cap), "--", *cmd)
    code, _ = py("runner.py", "wait", "--dir", os.path.join(m, "runs"), "--max", a.max)
    if code == 3:
        print(f"still running — run again: python3 {os.path.abspath(__file__)} mirror --run {run} (it will not relaunch)")
        return 3
    for name in ("awards", "gallery"):
        o = os.path.join(m, "runs", name + ".out")
        _, out = py("mirror.py", "save", "--out-json", o, "--text", os.path.join(m, name + ".md"), "--html", os.path.join(m, name + ".html"), quiet=True)
        sid = (json.loads(out.splitlines()[-1]) if out else {}).get("session_id")
        if sid:
            py("mirror.py", "confirm", "--session-id", sid, "--prompt", os.path.join(SK, "references", f"prompt-{name}.txt"),
               "--glob", loc["runner"]["transcript_glob"])
    for r in usage_rows([os.path.join(m, "runs", n + ".out") for n in ("awards", "gallery")]):
        print(f"  {r['name']}: ${r['usd']} · write 5m {r['write_5m']} / 1h {r['write_1h']} · read {r['read']} · out {r['output']}")
    print(f"saved: {m}/awards.md, {m}/gallery.html")
    return 0


# ---------------------------------------------------------------------------- cost / clean
def cost(a):
    run = a.run
    rows = usage_rows(sorted(glob.glob(os.path.join(run, "audit", "*.out")) + glob.glob(os.path.join(run, "mirror", "runs", "*.out"))))
    print("| runner | $ | turns | cache write 5m | cache write 1h | cache read | output |\n|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['name']} | {r['usd']} | {r['turns']} | {r['write_5m']} | {r['write_1h']} | {r['read']} | {r['output']} |")
    print(f"| total | {round(sum(r['usd'] for r in rows), 2)} | | {sum(r['write_5m'] for r in rows)} | {sum(r['write_1h'] for r in rows)} | "
          f"{sum(r['read'] for r in rows)} | {sum(r['output'] for r in rows)} |")
    return 0


def clean(a):
    run = os.path.abspath(a.run)
    loc = loc_of(run)
    gone = [run if not a.keep_backup else os.path.join(run, x) for x in ([""] if not a.keep_backup else sorted(os.listdir(run)))]
    gone = [g.rstrip("/") for g in gone if not (a.keep_backup and os.path.basename(g) == "backup")]
    tdir = loc.get("runner", {}).get("transcript_dir")
    if tdir:  # the runners' own transcripts: every folder named after a working folder inside this run (mirror, work/…)
        enc = re.sub(r"[/.]", "-", run)
        own = [enc] + [enc + "-" + re.sub(r"[/.]", "-", sub) for sub in ("mirror", "index")] + \
              [enc + "-work-" + re.sub(r"[/.]", "-", n) for n in (os.listdir(os.path.join(run, "work")) if os.path.isdir(os.path.join(run, "work")) else [])]
        # exactly this run's working folders — not another folder whose name merely starts the same way
        gone += sorted(p for e in own for p in glob.glob(os.path.expanduser(tdir.format(encoded=glob.escape(e)))))
    print("deleting removes (message extracts, mirror results, frozen copy, draft, runner transcripts"
          + (", backup" if not a.keep_backup else "") + "):")
    for g in gone:
        print("  " + g)
    if not a.keep_backup:
        print("the backup goes too: after this, `backup.py restore` is no longer possible (use --keep-backup to keep it)")
    if not a.yes:
        print("dry run — add --yes to delete")
        return 0
    for g in gone:
        shutil.rmtree(g) if os.path.isdir(g) else os.remove(g)
    print("deleted")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("start"); x.add_argument("--harness", required=True); x.add_argument("--copy"); x.add_argument("--parent", action="append")
    x.add_argument("--run")
    x = s.add_parser("prepare"); x.add_argument("--run", required=True); x.add_argument("--exclude", action="append")
    x = s.add_parser("confirm-links"); x.add_argument("--run", required=True); x.add_argument("--link", action="append", required=True)
    x = s.add_parser("audit"); x.add_argument("--run", required=True); x.add_argument("--budget", type=float, required=True)
    x.add_argument("--model"); x.add_argument("--max", type=int, default=540)
    x = s.add_parser("wait"); x.add_argument("--run", required=True); x.add_argument("--max", type=int, default=540)
    x = s.add_parser("check"); x.add_argument("--run", required=True); x.add_argument("--items"); x.add_argument("--not-proposed")
    x = s.add_parser("draft"); x.add_argument("--run", required=True); x.add_argument("--items"); x.add_argument("--not-proposed")
    x = s.add_parser("index"); x.add_argument("--run", required=True); x.add_argument("--model"); x.add_argument("--max", type=int, default=540)
    x = s.add_parser("apply"); x.add_argument("--run", required=True); x.add_argument("--model"); x.add_argument("--reaudit-usd", type=float)
    x.add_argument("--max", type=int, default=540)
    x = s.add_parser("reaudit"); x.add_argument("--run", required=True); x.add_argument("--model"); x.add_argument("--reaudit-usd", type=float)
    x.add_argument("--max", type=int, default=540)
    x = s.add_parser("mirror-plan"); x.add_argument("--run", required=True); x.add_argument("--max-lines", type=int, default=300)
    x = s.add_parser("mirror"); x.add_argument("--run", required=True); x.add_argument("--model"); x.add_argument("--max", type=int, default=540)
    x = s.add_parser("cost"); x.add_argument("--run", required=True)
    x = s.add_parser("clean"); x.add_argument("--run", required=True); x.add_argument("--keep-backup", action="store_true")
    x.add_argument("--yes", action="store_true")
    a = p.parse_args()
    if a.cmd != "start":
        a.run = os.path.abspath(os.path.expanduser(a.run))
    return {"start": start, "prepare": prepare, "confirm-links": confirm_links, "audit": audit, "wait": wait, "check": check, "draft": draft, "index": index, "apply": apply, "reaudit": reaudit,
            "mirror-plan": mirror_plan, "mirror": mirror, "cost": cost, "clean": clean}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
