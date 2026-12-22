#!/usr/bin/env python3
"""Mirror prompts: keep them byte-for-byte.

  check                                   expected sha256 / byte length / no trailing newline (exit 1 on mismatch)
  save    --out-json N.out --text T.md [--html H.html]   save a runner's answer (HTML separately)
  confirm --session-id SID --prompt FILE --glob G        first human message of that session == prompt bytes

The expected values live in this file and, independently, in tests/test_prompts.py.
Editing a prompt therefore needs two deliberate code edits, not just a file edit.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REF = os.path.join(os.path.dirname(HERE), "references")
EXPECTED = {
    "prompt-awards.txt": ("21744f984690857f74b49a5bfaf361a3b831d26b17784d4611b17252a114f33d", 2338),
    "prompt-gallery.txt": ("6f603e56ddef959729b502449188ae93b5a95e396d384495903f5add60a1b30c", 3346),
}


def verify(ref_dir=REF):
    problems = []
    for name, (digest, size) in EXPECTED.items():
        path = os.path.join(ref_dir, name)
        if not os.path.exists(path):
            problems.append(f"{name}: missing")
            continue
        data = open(path, "rb").read()
        if len(data) != size:
            problems.append(f"{name}: {len(data)} bytes, expected {size}")
        if hashlib.sha256(data).hexdigest() != digest:
            problems.append(f"{name}: sha256 mismatch")
        if data.endswith(b"\n"):
            problems.append(f"{name}: trailing newline (the original has none)")
    return problems


def check(_):
    problems = verify()
    for name in EXPECTED:
        print(("FAIL " if any(p.startswith(name) for p in problems) else "ok   ") + name)
    for p in problems:
        print("  " + p)
    return 1 if problems else 0


def save(a):
    raw = open(a.out_json, encoding="utf-8", errors="replace").read()
    try:
        d = json.loads(raw[raw.find("{"):])
        text = d.get("result", "")
        meta = {k: d.get(k) for k in ("session_id", "total_cost_usd", "duration_ms", "num_turns")}
    except ValueError:
        text, meta = raw, {}
    open(a.text, "w", encoding="utf-8").write(text)
    if a.html:
        m = re.search(r"```html\s*(.*?)```", text, re.S) or re.search(r"(<!DOCTYPE html.*?</html>)", text, re.S | re.I)
        if m:
            open(a.html, "w", encoding="utf-8").write(m.group(1).strip())
            print(f"html saved {a.html}")
        else:
            print("no HTML in the answer")
    print(json.dumps(meta, ensure_ascii=False))
    return 0


def first_human_text(path):
    for ln in open(path, encoding="utf-8"):
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if d.get("type") != "user":
            continue
        c = (d.get("message") or {}).get("content")
        if isinstance(c, str):
            return c
        return "".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
    return None


def confirm(a):
    prompt = open(a.prompt, "rb").read().decode("utf-8")
    files = glob.glob(os.path.expanduser(a.glob.replace("SID", a.session_id)))
    if not files:
        print(f"FAIL no transcript for {a.session_id}")
        return 1
    t = first_human_text(files[0])
    if t is None:
        print("FAIL no human message")
        return 1
    same = t == prompt
    print(("ok   first message == prompt" if same else "FAIL first message differs from prompt") + f" ({len(t)} / {len(prompt)} chars)")
    return 0 if same else 1


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("check")
    v = s.add_parser("save"); v.add_argument("--out-json", required=True); v.add_argument("--text", required=True); v.add_argument("--html")
    c = s.add_parser("confirm"); c.add_argument("--session-id", required=True); c.add_argument("--prompt", required=True)
    c.add_argument("--glob", required=True, help="transcript path pattern with SID placeholder (from the harness file)")
    a = p.parse_args()
    return {"check": check, "save": save, "confirm": confirm}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
