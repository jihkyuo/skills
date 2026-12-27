#!/usr/bin/env python3
"""Launch audit / mirror runners detached, wait, and record who produced what and what it cost.

  launch --run RUN --dir D --name N --producer official-tool|rubric-model|mirror|rewrite [--tool NAME] [--unit U]
         [--cwd C] [--stdin FILE] [--timeout S] [--budget USD] -- CMD...
         default cwd is RUN/work/N (never the frozen copy — give the runner the copy with --add-dir)
         refuses to start if spent + this runner's --budget would pass the run budget (RUN/state.json budget_usd)
  wait   --dir D [--names a,b] [--max S] [--run RUN]   exit 0 when all done, 3 while any is running (call again);
                                                 with --run, failed / budget-cut / never-run units become gaps
  gaps   --run RUN                               recompute unit gaps (every unit in units.json needs a successful run)
  status --dir D
  budget --run RUN --usd N                       record the run budget approved at gate 1 (launch refuses to pass it)

Writes D/N.out (stdout, standard input is always closed or a file), D/N.err, and D/N.done:
  {exit, seconds, producer, tool, unit, inputs: {rel: sha256}, out_sha256, cost_usd}
cost_usd comes from the runner's JSON result (total_cost_usd) when the command prints one.
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def spent(run):
    total = 0.0
    for d, _, fs in os.walk(run):
        for f in fs:
            p = os.path.join(d, f)
            try:
                if f.endswith(".done"):
                    total += json.load(open(p)).get("cost_usd") or 0
                elif f.endswith(".meta.json") and not os.path.exists(p[:-10] + ".done"):
                    total += json.load(open(p)).get("budget") or 0  # still running: count its cap
            except ValueError:
                pass
    return total


def launch(a):
    os.makedirs(a.dir, exist_ok=True)
    if not a.cwd:  # run outside the frozen copy: tools that write caches into the cwd must not touch snap/ or draft/
        a.cwd = os.path.join(os.path.abspath(a.run), "work", a.name)
        os.makedirs(a.cwd, exist_ok=True)
    st = common.load_state(a.run)
    budget = st.get("budget_usd")
    if budget is not None and a.budget is not None and spent(a.run) + a.budget > budget:
        print(f"refused: spent {spent(a.run):.2f} + {a.budget:.2f} would pass the run budget {budget:.2f}")
        return 4
    inputs = {}
    units = os.path.join(a.run, "units.json")
    if a.unit and os.path.exists(units):
        u = next((x for x in json.load(open(units)) if x["id"] == a.unit), None)
        for rel in (u or {}).get("files", []):
            p = os.path.join(a.run, "snap", rel)
            inputs[rel] = common.sha256_file(p) if os.path.exists(p) else None
    meta = {"name": a.name, "cwd": a.cwd, "stdin": a.stdin, "timeout": a.timeout, "cmd": a.cmd, "start": time.time(),
            "producer": a.producer, "tool": a.tool, "unit": a.unit, "inputs": inputs, "budget": a.budget,
            "run": os.path.abspath(a.run)}
    json.dump(meta, open(os.path.join(a.dir, a.name + ".meta.json"), "w"), ensure_ascii=False)
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "_exec", a.dir, a.name], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    print(f"launched {a.name}")
    return 0


def _cost(path):
    try:
        raw = open(path, encoding="utf-8", errors="replace").read()
        d = json.loads(raw[raw.find("{"):])
        return d.get("total_cost_usd")
    except (ValueError, OSError):
        return None


def _exec(d, name):
    meta = json.load(open(os.path.join(d, name + ".meta.json")))
    t0 = time.time()
    stdin = open(meta["stdin"], "rb") if meta.get("stdin") else subprocess.DEVNULL
    out_p = os.path.join(d, name + ".out")
    with open(out_p, "wb") as out, open(os.path.join(d, name + ".err"), "wb") as err:
        try:
            code = subprocess.run(meta["cmd"], cwd=meta.get("cwd") or None, stdin=stdin, stdout=out, stderr=err,
                                  timeout=meta.get("timeout") or None).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    done = {k: meta.get(k) for k in ("producer", "tool", "unit", "inputs")}
    done.update(exit=code, seconds=round(time.time() - t0), out_sha256=common.sha256_file(out_p), cost_usd=_cost(out_p))
    json.dump(done, open(os.path.join(d, name + ".done"), "w"), ensure_ascii=False)
    if meta.get("run"):
        common.refresh_unit_gaps(meta["run"])  # a failed or budget-cut unit becomes a gap at once


def names_in(d, names):
    return names.split(",") if names else sorted(f[:-10] for f in os.listdir(d) if f.endswith(".meta.json"))


def status(a, quiet=False):
    pending = []
    for n in names_in(a.dir, a.names):
        done = os.path.join(a.dir, n + ".done")
        if os.path.exists(done):
            r = json.load(open(done))
            if not quiet:
                print(f"done    {n} exit={r['exit']} {r['seconds']}s cost={r.get('cost_usd')}")
        else:
            pending.append(n)
            if not quiet:
                m = json.load(open(os.path.join(a.dir, n + ".meta.json")))
                print(f"running {n} {round(time.time() - m['start'])}s")
    return pending


def wait(a):
    t0 = time.time()
    while status(a, quiet=True) and time.time() - t0 < a.max:
        time.sleep(10)
    left = status(a)
    if a.run:
        st = common.refresh_unit_gaps(a.run)
        print(f"scope={st['scope']}" + "".join(f"\n  gap: {g['detail']}" for g in st["gaps"]))
    return 3 if left else 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "_exec":
        return _exec(sys.argv[2], sys.argv[3])
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="sub", required=True)
    l = s.add_parser("launch")
    for k in ("--run", "--dir", "--name", "--producer"):
        l.add_argument(k, required=True)
    l.add_argument("--tool"); l.add_argument("--unit"); l.add_argument("--cwd"); l.add_argument("--stdin")
    l.add_argument("--timeout", type=int, default=2400); l.add_argument("--budget", type=float)
    l.add_argument("cmd", nargs=argparse.REMAINDER)
    w = s.add_parser("wait"); w.add_argument("--dir", required=True); w.add_argument("--names"); w.add_argument("--max", type=int, default=540)
    w.add_argument("--run", help="recompute unit gaps in RUN/state.json when done")
    g = s.add_parser("gaps"); g.add_argument("--run", required=True)
    t = s.add_parser("status"); t.add_argument("--dir", required=True); t.add_argument("--names")
    b = s.add_parser("budget"); b.add_argument("--run", required=True); b.add_argument("--usd", type=float, required=True)
    a = p.parse_args()
    if a.sub == "gaps":
        st = common.refresh_unit_gaps(a.run)
        print(f"scope={st['scope']}")
        for x in st["gaps"]:
            print(f"  gap: {x['detail']}")
        return 0
    if a.sub == "budget":
        st = common.load_state(a.run)
        st["budget_usd"] = a.usd
        common.save_state(a.run, st)
        print(f"budget {a.usd:.2f} USD; spent so far {spent(a.run):.2f}")
        return 0
    if a.sub == "launch":
        a.cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
        if a.producer not in ("official-tool", "rubric-model", "mirror", "rewrite"):
            print("producer must be official-tool, rubric-model, mirror or rewrite")
            return 2
        return launch(a)
    if a.sub == "wait":
        return wait(a)
    status(a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
