#!/usr/bin/env python3
"""Pick what the model reads, so it does not read every memory file. Builds the audit units and their prompts.

  units --run RUN [--max-bytes N] [--rubric FILE]

  U1  = files every session reads (global, imports, agents, project files, memory index) -> official audit tool.
        Its prompt names the files; the tool reads them itself.
  U2… = the gaps the official tool does not cover, one prompt with everything inlined (no tool calls needed):
        the rubric, machine-check facts, the always-read files (to compare against), and only the memory files
        that show a signal — full body when the file states a rule on a topic the always-read files also rule on
        (conflict candidate), otherwise the head of the file (finished-work signal, feedback = promotion candidate,
        broken link, missing from the index). A second gap unit only when one would pass --max-bytes.
  Every memory file that was not inlined in full is written to RUN/triage.json and RUN/state.json «unread»
  (with the reason), so the report can say what the model did not read. This is not a gap: machine checks still
  covered those files.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

ALWAYS = ("global", "import", "agent", "memory-index", "project")
HEAD_LINES, HEAD_CHARS, DESC_CHARS = 2, 100, 220
U1_PROMPT = ("/doctor prompt-audit 보고서와 제안 diff를 한국어로(diff는 rewrite 행만, 짧게). 파일은 고치지 말 것. 점검 대상은 이 세션에 로드된 지시문이 아니라 "
             "아래 사본 파일들이다: {files}. 지적은 표로, 한 행에 위치 하나(파일:줄)와 권고 하나(rewrite·remove·flag 등)만 적어라. "
             "이 파일들끼리 같은 상황에 반대로 답하는 줄도 찾아라.")


def split_front(text):
    m = re.match(r"---\n(.*?)\n---\n?", text, re.S)
    return (m.group(1), text[m.end():], m.group(0).count("\n")) if m else ("", text, 0)


def numbered(text, start=1, only=None):
    """Lines as «N| text». With only={line: max chars}, just those lines, cut to that length."""
    out = []
    for i, ln in enumerate(text.splitlines(), start):
        if only is None:
            out.append(f"{i}| {ln}")
        elif i in only:
            out.append(f"{i}| {ln[:only[i]]}")
    return "\n".join(out)


def head(text, body_lines=HEAD_LINES):
    """The description line and the first body lines: enough to tell a status snapshot or a repo-wide rule."""
    fm, body, off = split_front(text)
    keep = {i + 1: DESC_CHARS for i, ln in enumerate(fm.splitlines(), 1) if re.match(r"\s*description:", ln)}
    n = 0
    for i, ln in enumerate(body.splitlines(), off + 1):
        if n >= body_lines:
            break
        if ln.strip():
            keep[i] = HEAD_CHARS
            n += 1
    return numbered(text, only=keep)


def lint_facts(run):
    p = os.path.join(run, "lint-before.json")
    if not os.path.exists(p):
        return {}, []
    lint = json.load(open(p, encoding="utf-8"))
    per = {}
    for e in lint.get("errors", []) + lint.get("warnings", []):
        m = re.match(r"^([^:]+):", e)
        if m:
            per.setdefault(m.group(1), []).append(e)
    facts = [e for e in lint.get("errors", []) if "broken link" in e or "index" in e or "import" in e]
    facts += [w for w in lint.get("warnings", []) if "pressure word" in w and "/memory/" not in w]
    seen = set()  # the same pair shows up once per entry point; every line of each side is listed (A-side lines get rows)
    for c in lint.get("candidates", []):
        key = (c["label"], tuple(c["a"][:8]), tuple(c["b"][:8]))
        if key in seen:
            continue
        seen.add(key)
        facts.append(f"candidate {c['label']} — 이쪽: " + " / ".join(x[:140] for x in c["a"][:8]) + " ↔ 저쪽: " + " / ".join(x[:140] for x in c["b"][:8]))
    return per, facts


CLAIM = re.compile(r"`?/([\w:-]+)`?[^\n]{0,80}?(사용자만 실행|AI는 호출하지|호출하지 못|직접 (부를|호출할) 수 없|cannot (run|call|invoke))")


def tool_facts(run, files):
    """Lines that say a command cannot be called by the model, checked against the fetched commands doc."""
    p = os.path.join(run, "docs", "commands.txt")
    if not os.path.exists(p):
        return []
    doc = open(p, encoding="utf-8", errors="replace").read().splitlines()
    out = []
    for rel in files:
        for i, ln in enumerate(open(os.path.join(run, "snap", rel), encoding="utf-8", errors="replace"), 1):
            for m in CLAIM.finditer(ln):
                row = next((r for r in doc if r.startswith(f"| `/{m.group(1)}")), None)
                if row and "[Skill]" in row:
                    out.append(f"{rel}:{i} 는 `/{m.group(1)}`을 모델이 못 부른다고 한다. 공식 문서(commands)의 그 행: "
                               f"«{row[:220]}» — **[Skill]**은 번들 스킬이고 모델이 스킬 도구로 부를 수 있다. 종류 «틀린 사실»로 판정하라.")
    return out


def pick(run, man, per):
    pat = common.patterns()["triage"]
    fin_n, fin_b = re.compile(pat["finished_name"]), re.compile(pat["finished_body"])
    topic = re.compile(pat["rule_topic"])
    out = {}
    for rel, m in sorted(man.items()):
        if m["kind"] != "memory-topic":
            continue
        text = open(os.path.join(run, "snap", rel), encoding="utf-8", errors="replace").read()
        fm, body, _ = split_front(text)
        feedback = bool(re.search(r"(?m)^\s*type:\s*feedback\b", fm))
        reasons, full = [], False
        name = os.path.basename(rel)[:-3]
        if fin_n.search(name):
            reasons.append("끝난 작업 신호(파일 이름)")
        mb = fin_b.search(body)
        if mb:
            reasons.append(f"끝난 작업 신호(본문 «{mb.group(0)}»)")
        if feedback:
            reasons.append("피드백 — 전역 승격 후보")
        mt = topic.search(body)
        if mt and feedback:
            reasons.append(f"항상 읽히는 규칙과 같은 주제(«{mt.group(0)}») — 충돌 후보")
            full = True
        lints = per.get(rel, [])
        if any("broken link" in e for e in lints):
            reasons.append(f"끊긴 링크 {sum('broken link' in e for e in lints)}개")
        if any("not in MEMORY.md" in e for e in lints):
            reasons.append("목차에 없음")
        finished = any(r.startswith("끝난 작업") for r in reasons)
        out[rel] = {"read": "full" if full else ("head" if finished else ("desc" if reasons else "none")), "reasons": reasons or ["신호 없음"],
                    "bytes": len(text.encode("utf-8")), "text": text}
    return out


def units(a):
    man = json.load(open(os.path.join(a.run, "snap.json"), encoding="utf-8"))
    always = [r for r, m in man.items() if m["kind"] in ALWAYS]
    per, facts = lint_facts(a.run)
    facts = tool_facts(a.run, [r for r in always if man[r]["kind"] != "memory-index"]) + facts
    tri = pick(a.run, man, per)
    rubric = open(a.rubric or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references", "audit-rubric.md"),
                  encoding="utf-8").read()
    ctx_files = [r for r in always if man[r]["kind"] != "memory-index"]
    ctx = "\n\n".join(f"=== {r} ===\n" + numbered(open(os.path.join(a.run, "snap", r), encoding="utf-8", errors="replace").read())
                      for r in ctx_files)
    blocks = []
    for rel, t in tri.items():
        if t["read"] == "none":
            continue
        body = numbered(t["text"]) if t["read"] == "full" else head(t["text"], HEAD_LINES if t["read"] == "head" else 0)
        label = {"full": "본문 전체", "head": "설명과 앞 두 줄", "desc": "설명 줄만"}[t["read"]]
        blocks.append((rel, f"=== {rel} [{label}] (고른 이유: {'; '.join(t['reasons'])}) ===\n{body}"))
    fixed = len(rubric) + len(ctx) + sum(len(f) for f in facts)
    groups, cur, size = [], [], fixed
    for rel, b in blocks:
        if cur and size + len(b.encode("utf-8")) > a.max_bytes:
            groups.append(cur)
            cur, size = [], fixed
        cur.append((rel, b))
        size += len(b.encode("utf-8"))
    if cur:
        groups.append(cur)
    # long memory folder names repeat on every line: write them once as M1/, M2/ …
    dirs = sorted({os.path.dirname(r) + "/" for r, m in man.items() if m["kind"] in ("memory-topic", "memory-index")})
    alias = {d: f"M{i}/" for i, d in enumerate(dirs, 1)}
    short = lambda t: [t := t.replace(d, k) for d, k in alias.items()][-1] if alias else t
    legend = "\n".join(f"- `{k}` = `{d}`" for d, k in alias.items())
    json.dump({k: d for d, k in alias.items()}, open(os.path.join(a.run, "aliases.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    audit = os.path.join(a.run, "audit")
    os.makedirs(audit, exist_ok=True)
    out = [{"id": "U1", "files": always, "producer_hint": "official-tool"}]
    open(os.path.join(audit, "U1.prompt"), "w", encoding="utf-8").write(
        U1_PROMPT.format(files=", ".join(os.path.join(os.path.abspath(a.run), "snap", r) for r in always)) + "\n")
    skipped = [f"- {r} — {'; '.join(t['reasons'])}" for r, t in tri.items() if t["read"] == "none"]
    for g in groups:
        uid = f"U{len(out) + 1}"
        files = ctx_files + [r for r, _ in g]
        prompt = [rubric, "## 경로 줄임말", legend or "- 없음",
                  "## 기계 검사가 이미 찾은 것 (다시 세지 말고 판정과 고칠 곳만)", short("\n".join(f"- {f}" for f in facts)) or "- 없음",
                  "## 항상 읽히는 파일 (대조용. 일반 지적은 공식 점검이 따로 하지만 «형식·절차 강제»·«넓은 발동 낱말»은 여기서도 본다)", ctx,
                  f"## 메모리 — 스크립트가 고른 파일 {len(g)}개", short("\n\n".join(b for _, b in g)),
                  f"## 본문을 넘기지 않은 메모리 {len(skipped)}개 (신호 없음 — 기계 검사만 거쳤다)", short("\n".join(skipped)) or "- 없음"]
        open(os.path.join(audit, f"{uid}.prompt"), "w", encoding="utf-8").write("\n\n".join(prompt) + "\n")
        out.append({"id": uid, "files": files, "producer_hint": "rubric-model"})
    json.dump(out, open(os.path.join(a.run, "units.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    summary = {r: {k: v for k, v in t.items() if k != "text"} for r, t in tri.items()}
    json.dump(summary, open(os.path.join(a.run, "triage.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    st = common.load_state(a.run)
    st["unread"] = {"none": sorted(r for r, t in tri.items() if t["read"] == "none"),
                    "partly": sorted(r for r, t in tri.items() if t["read"] in ("head", "desc"))}
    common.save_state(a.run, st)
    common.refresh_unit_gaps(a.run)  # every unit is a gap until it has run successfully
    n = {k: sum(t["read"] == k for t in tri.values()) for k in ("full", "head", "desc", "none")}
    sizes = {u["id"]: os.path.getsize(os.path.join(audit, u["id"] + ".prompt")) for u in out}
    print(f"{len(out)} units: " + ", ".join(f"{u['id']}({len(u['files'])} files, prompt {sizes[u['id']] // 1000}KB)" for u in out))
    print(f"memory {len(tri)}: full {n['full']} · head {n['head']} · description only {n['desc']} · not inlined {n['none']} (triage.json)")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    u = s.add_parser("units"); u.add_argument("--run", required=True); u.add_argument("--max-bytes", type=int, default=300000)
    u.add_argument("--rubric")
    a = p.parse_args()
    return units(a)


if __name__ == "__main__":
    sys.exit(main())
