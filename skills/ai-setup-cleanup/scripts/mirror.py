#!/usr/bin/env python3
"""Mirror prompts: keep them byte-for-byte.

  check                                   expected sha256 / byte length / no trailing newline (exit 1 on mismatch)
  save    --out-json N.out --text T.md [--html H.html]   save a runner's answer (HTML separately)
  confirm --session-id SID --prompt FILE --glob G        first human message of that session == prompt bytes
  brief   --messages M.jsonl --out B.md [--config-root ROOT] [--max-lines 400]
          the mirror's reading list, so the mirror runner does not read every month: a few hundred of the person's own
          messages picked by tone (anger, hurry, laughter, obsession, praise, sharp questions) and spread over every
          month, each cut to 220 characters, plus the global instructions and memory descriptions («what you remember»)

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


TONES = {
    "분노·짜증": r"ㅅㅂ|씨발|시발|존나|ㅈㄴ|개같|미친|빡치|짜증|아오|어휴|에휴|답답|왜\s*(자꾸|또|이렇게|맨날)|말했잖|몇\s*번|그만|제발|하지\s*말",
    "다급": r"급해|급함|빨리|당장|ㅠ|살려|큰일|망했|어떡|어쩌지",
    "웃음·황당": r"ㅋㅋ|ㅎㅎ|헐|뭐야|뭔데|ㄷㄷ|어이없|웃기|대박",
    "집착": r"끝까지|하나도\s*빠짐없이|전부\s*다|100%|무조건|완벽하게|다시\s*점검|또\s*점검",
    "칭찬": r"좋아|굿|최고|고마워|완벽해|훌륭|잘했",
    "날카로움": r"근본|본질|왜\s*그런|맞아\?|아닌데|틀렸|모순|그게\s*아니라",
    "물음·외침": r"\?{2,}|!{2,}|\.\.\.+",
}
BRIEF_CHARS = 220


def brief(a):
    rows = [json.loads(l) for l in open(a.messages, encoding="utf-8") if l.strip()]
    said = [r for r in rows if r.get("kind") == "human" and r.get("sub") == "said" and r.get("text", "").strip()]
    if not said:
        print("no human messages")
        return 1
    tones = {k: re.compile(v) for k, v in TONES.items()}
    pick, why = {}, {}
    per_tone = max(10, a.max_lines // (2 * len(tones)))
    for name, rx in tones.items():
        hits = [r for r in said if rx.search(r["text"])]
        hits.sort(key=lambda r: (-len(rx.findall(r["text"])) / (len(r["text"]) ** 0.5 + 1), r["ts"]))
        for r in hits[:per_tone]:
            pick.setdefault(r["id"], r)
            why.setdefault(r["id"], name)
    months = {}
    for r in said:
        months.setdefault(r["ts"][:7], []).append(r)
    room = max(0, a.max_lines - len(pick))
    per_month = room // max(1, len(months))
    for m, rs in sorted(months.items()):
        short = [r for r in rs if len(r["text"]) <= 400 and r["id"] not in pick] or [r for r in rs if r["id"] not in pick]
        step = max(1, len(short) // max(1, per_month))
        for r in short[::step][:per_month]:
            pick[r["id"]] = r
    chosen = sorted(pick.values(), key=lambda r: r["ts"])
    out = [f"## 대화 후보 — 사람이 직접 친 메시지 {len(said)}건 중 {len(chosen)}건 ({said[0]['ts'][:10]} ~ {said[-1]['ts'][:10]})", ""]
    for r in chosen:
        t = re.sub(r"\s+", " ", r["text"]).strip()
        t = t if len(t) <= BRIEF_CHARS else t[:BRIEF_CHARS] + "…"
        where = os.path.basename((r.get("cwd") or "").rstrip("/")) or "?"
        out.append(f"- [{r['ts'][:10]}] ({where}){' <' + why[r['id']] + '>' if r['id'] in why else ''} {t}")
    if a.config_root:
        root = os.path.expanduser(a.config_root)
        out += ["", "## 설정 요약 — 네가 기억하는 내 성향", ""]
        g = os.path.join(root, "CLAUDE.md")
        if os.path.exists(g):
            out += ["### 전역 지시문", open(g, encoding="utf-8", errors="replace").read()[:8000]]
        descs = []
        for idx in sorted(glob.glob(os.path.join(root, "projects", "*", "memory", "MEMORY.md"))):
            descs += [ln.strip() for ln in open(idx, encoding="utf-8", errors="replace") if ln.strip().startswith(("-", "*"))]
        if descs:
            out += ["### 메모리 목차 (설명 줄)", "\n".join(d[:200] for d in descs[:120])]
    open(a.out, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print(json.dumps({"human": len(said), "picked": len(chosen), "first": said[0]["ts"][:10], "last": said[-1]["ts"][:10],
                      "bytes": os.path.getsize(a.out)}, ensure_ascii=False))
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("check")
    v = s.add_parser("save"); v.add_argument("--out-json", required=True); v.add_argument("--text", required=True); v.add_argument("--html")
    c = s.add_parser("confirm"); c.add_argument("--session-id", required=True); c.add_argument("--prompt", required=True)
    c.add_argument("--glob", required=True, help="transcript path pattern with SID placeholder (from the harness file)")
    b = s.add_parser("brief"); b.add_argument("--messages", required=True); b.add_argument("--out", required=True)
    b.add_argument("--config-root"); b.add_argument("--max-lines", type=int, default=400)
    a = p.parse_args()
    return {"check": check, "save": save, "confirm": confirm, "brief": brief}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
