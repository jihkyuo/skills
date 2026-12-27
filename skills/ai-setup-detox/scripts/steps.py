#!/usr/bin/env python3
"""One command per stretch of work, so the conversation pays one round trip instead of ten.

  start   --harness H [--copy ROOT] [--parent DIR ...] [--run RUN]   run folder, prompt bytes, own messages, repo candidates
  prepare --run RUN [--exclude PATH ...]                            decide, scan, hooks, contexts, frozen copy, docs and
                                                                    limits, machine checks, triage, units, cost estimate
  audit   --run RUN --budget USD [--model M] [--bodies] [--max S]   launch the units, wait, findings -> RUN/findings.md
  wait    --run RUN [--max S]                                       keep waiting after exit 3 (then the same tail)
  bodies  --run RUN [--model M]                                     (optional) re-read the «본문 필요» memory whole, capped
  propose --run RUN                                                 items.json -> draft, machine check, RUN/proposal.md
  apply   --run RUN --approve 전부|1,3|안함                          backup, write the approved items only, changed files + restore
  reaudit --run RUN [--model M] [--reaudit-usd N] [--max S]         (optional) one official runner over what changed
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
    json.dump(plan, open(os.path.join(run, "plan.json"), "w"), indent=1)
    st = common.load_state(run)
    print(f"limits {'verified against the official doc' if verified else 'NOT verified (fallback = gap)'}; "
          f"machine checks: errors {lint['errors']}, broken links {lint['broken_links']}, unloaded index lines {lint['unloaded_index_lines']}, "
          f"conflict candidates {lint['conflict_candidates']}")
    print("| unit | kind | files | estimate | cap |\n|---|---|---|---|---|")
    for p in plan:
        print(f"| {p['unit']} | {p['kind']} | {p['files']} | ${p['estimate']} | ${p['cap']} |")
    est_audit = sum(p["estimate"] for p in plan)
    est_re = plan[0]["estimate"] if plan else 0
    est_m = c.get("mirror_estimate")
    rubric_b = os.path.getsize(os.path.join(SK, "references", "audit-rubric.md"))
    est_b = estimate(loc, "rubric", rubric_b + loc.get("estimate", {}).get("body_pass_max_bytes", 60000))
    c["bodies_cap"] = cap_of(est_b)
    save_cfg(run, c)
    print(f"ask once (usage at API prices — on a subscription it only uses the plan's limit): base audit ~${est_audit:.2f} "
          f"(caps ${sum(p['cap'] for p in plan):.1f}). Optional — turn on? re-audit after the fix ~${est_re:.2f} (cap ${cap_of(est_re):.1f})"
          + f" · body re-read of memory the gap check could not judge (at most ~${est_b}, cap ${cap_of(est_b)})"
          + (f" · mirror (awards + gallery post) ~${est_m}" if est_m is not None else ""))
    print(f"scope now {st['scope']} (units not run yet count as gaps); gaps besides units: "
          + str(sum(1 for g in st["gaps"] if g.get("source") != "runner")))
    print("next: steps.py audit --budget <base caps + the optional ones turned on>; mirror only after a yes")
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
    """What the runners said, as text, plus the machine check errors: the material for items.json."""
    us = {u["id"]: u for u in json.load(open(os.path.join(run, "units.json")))}
    out = ["# 찾은 것 (항목을 만들 재료)"]
    for done in sorted(glob.glob(os.path.join(run, "audit", "*.done"))):
        d = json.load(open(done))
        if (bool(us.get(d.get("unit"), {}).get("reaudit_of")) != (scope == "reaudit")) or not common.runner_ok(done)[0]:
            continue
        kind = "공식 점검" if d.get("producer") == "official-tool" else "빈 곳 점검"
        out += ["", f"## {os.path.basename(done)[:-5]} — {kind}", "", common.out_text(done[:-5] + ".out").strip()]
    al_p = os.path.join(run, "aliases.json")
    if os.path.exists(al_p):
        out += ["", "별칭: " + ", ".join(f"`{k}` = `{v}`" for k, v in json.load(open(al_p)).items())]
    if scope != "reaudit":
        lint = json.load(open(os.path.join(run, "lint-before.json")))
        out += ["", "## 기계 검사 오류", ""] + [f"- {e[:240]}" for e in lint["errors"]]
    name = "findings-reaudit.md" if scope == "reaudit" else "findings.md"
    open(os.path.join(run, name), "w", encoding="utf-8").write("\n".join(out) + "\n")
    return os.path.join(run, name)


def tail(run, phase):
    p = findings_md(run, phase)
    st = common.refresh_unit_gaps(run)
    for r in usage_rows(sorted(glob.glob(os.path.join(run, "audit", "*.out")))):
        print(f"  {r['name']}: ${r['usd']} · {r['turns']} turns · write 5m {r['write_5m']} / 1h {r['write_1h']} · read {r['read']} · out {r['output']}")
    if phase == "reaudit":
        print(f"re-audit gaps {len(st.get('reaudit_gaps') or [])} — report new findings on the changed lines")
    else:
        unread = st.get("unread") or {}
        print(f"scope={st['scope']}; memory not inlined {len(unread.get('none', []))}, partly {len(unread.get('partly', []))} (RUN/triage.json)")
        print(f"next: write {os.path.join(run, 'items.json')} (references/items-format.md), then steps.py propose")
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
    c.update(phase="audit", model=a.model, bodies=bool(a.bodies or c.get("bodies")))
    save_cfg(run, c)
    return wait(a)


BODY_PASS = "## 본문 전체로 다시 보는 두 번째 점검"


def body_needed(run):
    """Memory files a gap runner could not judge without their body («본문 필요»)."""
    snap = json.load(open(os.path.join(run, "snap.json")))
    by_name = {}
    for rel, m in snap.items():
        if m.get("kind") == "memory-topic":
            by_name.setdefault(os.path.basename(rel), []).append(rel)
    need = []
    for d in sorted(glob.glob(os.path.join(run, "audit", "*.done"))):
        if json.load(open(d)).get("producer") != "rubric-model" or not common.runner_ok(d)[0]:
            continue
        for ln in common.out_text(d[:-5] + ".out").splitlines():
            if re.search(r"본문\s*(이\s*)?(필요|확인)", ln):
                for name in set(re.findall(r"[\w.-]+\.md", ln)):
                    need += by_name.get(name, [])[:1] if len(by_name.get(name, [])) == 1 else []
    return sorted(set(need))


def body_pass(run, model):
    """Optional second gap pass, once: the «본문 필요» files, whole this time. Files with a finished-work signal first,
    then the rest, up to the harness byte cap; those left over stay «unread»."""
    us = json.load(open(os.path.join(run, "units.json")))
    if any(u["id"] == "U2b" for u in us):
        return False
    need = body_needed(run)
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
                           "첫 점검이 앞부분만 보고 «본문 필요»라고 한 파일들이다. 이번에는 본문 전체가 붙어 있다. 문제 있는 파일만 행으로 쓴다.",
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
    c = cfg(run)
    if c.get("phase", "audit") == "audit" and c.get("bodies") and body_pass(run, getattr(a, "model", None) or c.get("model")):
        if wait_units(run, a.max) == 3:
            print(f"runners still running — run: python3 {os.path.abspath(__file__)} wait --run {run}")
            return 3
    if c.get("phase", "audit") == "audit" and not c.get("bodies"):
        need = body_needed(run)
        if need:
            print(f"{len(need)} files said «본문 필요» — not re-read (optional, at most ${c.get('bodies_cap', '?')}): "
                  f"python3 {os.path.abspath(__file__)} bodies --run {run}")
    return tail(run, c.get("phase", "audit"))


def bodies(a):
    """Turn the optional body re-read on (after the audit, or before it) and run it."""
    c = cfg(a.run)
    c["bodies"] = True
    save_cfg(a.run, c)
    if c.get("phase") != "audit":
        print("body re-read is on — it runs at the end of steps.py audit")
        return 0
    if any(u["id"] == "U2b" for u in json.load(open(os.path.join(a.run, "units.json")))):
        print("body re-read already ran — its result is in findings.md")
    elif not body_pass(a.run, a.model or c.get("model")):
        print("nothing to re-read")
    return wait(a)


# ---------------------------------------------------------------------------- propose / apply
def propose(a):
    return py("propose.py", "build", "--run", a.run, tail=40)[0]


def written_tree(run):
    """What apply wrote: the approved items only, rebuilt from the frozen copy (RUN/draft-approved)."""
    return os.path.join(run, "draft-approved")


def approved_numbers(answer, n):
    t = answer.strip()
    if re.fullmatch(r"(전부|모두|all)(\s*승인)?", t, re.I):
        return list(range(1, n + 1))
    if re.fullmatch(r"(안\s*함|안\s*해|none|없음)", t, re.I):
        return []
    nums = set()
    for x, y in re.findall(r"(\d+)(?:\s*-\s*(\d+))?", t):
        nums.update(range(int(x), int(y or x) + 1))
    if not nums or re.sub(r"[\d\s,\-번]", "", t) or max(nums) > n or min(nums) < 1:
        raise ValueError(f"«{answer}» is not 전부 / numbers 1-{n} / 안 함")
    return sorted(nums)


def apply(a):
    import propose as P
    run = a.run
    pr_p = os.path.join(run, "proposal.json")
    if not os.path.exists(pr_p) or json.load(open(pr_p))["items_sha256"] != common.sha256_file(os.path.join(run, "items.json")):
        print("STOP: the items changed since the proposal was built — run propose, show it, ask again")
        return 2
    pr = json.load(open(pr_p))
    try:
        nums = approved_numbers(a.approve, len(pr["order"]))
    except ValueError as e:
        print(f"STOP: {e} — ask again")
        return 2
    idx = [pr["order"][k - 1] for k in nums]
    json.dump({"answer": a.approve, "items_sha256": pr["items_sha256"], "numbers": nums, "indexes": idx},
              open(os.path.join(run, "approved.json"), "w"), ensure_ascii=False, indent=1)
    if not idx:
        print("nothing approved — nothing applied")
        return 0
    man_p = os.path.join(run, "backup", "manifest.json")
    live_after = lambda m: (common.sha256_file(m["live"]) if os.path.exists(m["live"]) else None) == m["after"]
    if os.path.exists(man_p) and any(live_after(m) for m in (json.load(open(man_p)).get("applied") or {}).values()):
        print("STOP: this run was applied already — nothing written. To apply other items, undo first (backup.py restore)")
        return 2
    if not os.path.exists(man_p):
        if py("backup.py", "snapshot", "--run", run)[0] or py("backup.py", "verify", "--run", run)[0]:
            print("STOP: backup failed")
            return 2
    code, out = py("backup.py", "apply", "--run", run, tail=20)
    if code:
        print("STOP: apply refused (see above) — show it and ask again")
        return code
    res = P.build(run, set(idx))
    broken = json.load(open(os.path.join(run, "lint-after.json")))["stats"]["broken_links"]
    snap = json.load(open(os.path.join(run, "snap.json")))
    print(f"changed files ({len(res['texts'])}):")
    for rel, t in sorted(res["texts"].items()):
        print(f"  {'deleted' if t is None else 'new' if rel not in snap else 'edited'}  {rel}")
    py("lint.py", "compare", os.path.join(run, "lint-before.json"), os.path.join(run, "lint-after.json"), tail=14)
    print(f"broken links left {broken}")
    print(f"undo (preview, then add --apply): python3 {os.path.join(HERE, 'backup.py')} restore --run {run}")
    print("next (only if turned on at the start): steps.py reaudit")
    return 0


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
        own = [enc] + [enc + "-" + re.sub(r"[/.]", "-", sub) for sub in ("mirror",)] + \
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
    x.add_argument("--bodies", action="store_true", help="also the optional body re-read («본문 필요» files)")
    x = s.add_parser("wait"); x.add_argument("--run", required=True); x.add_argument("--max", type=int, default=540)
    x = s.add_parser("bodies"); x.add_argument("--run", required=True); x.add_argument("--model"); x.add_argument("--max", type=int, default=540)
    x = s.add_parser("propose"); x.add_argument("--run", required=True)
    x = s.add_parser("apply"); x.add_argument("--run", required=True); x.add_argument("--approve", required=True)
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
    return {"start": start, "prepare": prepare, "confirm-links": confirm_links, "audit": audit, "wait": wait, "bodies": bodies, "propose": propose, "apply": apply, "reaudit": reaudit,
            "mirror-plan": mirror_plan, "mirror": mirror, "cost": cost, "clean": clean}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
