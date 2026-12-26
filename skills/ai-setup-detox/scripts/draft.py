#!/usr/bin/env python3
"""Item skeleton from the findings, and a draft rebuilt from the items — so the conductor writes judgment, not plumbing.

  skeleton --run RUN [--out RUN/items.jsonl]
           one item per fixable finding, merged by place:
             official audit row (remove / rewrite)          -> 지움 / 고침 at its lines, the tool's replacement as «new»
             gap check row on an always-read file            -> 지움 / 고침 at its line («상속» gets the fixed scope mark;
                                                                pressure words are taken out; anything else needs «new»)
             gap check «끝난 작업 상태» 지움 on a memory file  -> 지움 of the whole file
             gap check «전역 승격» 옮김 on a memory file      -> 합침 into the global instructions (its description line)
             machine check: broken link outside the index    -> 고침 that drops the sentence holding the link
           The memory index is left to index-fix. Items that need words from you carry "needs": "new".
           Writes RUN/skeleton.md (one line per item) next to the items.
  index-sheet --run RUN [--limits RUN/limits.json] [--target 0.8]
           the memory index lines that must shrink for the draft index to fit 80% of the limit (one byte cap for all,
           filled so short lines keep their room) -> RUN/index-sheet.json, for one rewrite call instead of many turns
  index-apply --run RUN --answers F.json     {"<target file>": "new description", …} into the draft index; an answer
           that is the start of the old text, loses a ban / limit / «all», or passes its cap is refused and the line
           stays as it was (listed in RUN/index-refused.json)
  apply    --run RUN [--items RUN/items.jsonl] [--edits RUN/items-edits.jsonl] [--approvals A.json --out DIR]
           merge your edits first (lines {"id": "S012", "new": "…"} · {"id": "S013", "drop": true} · a whole new item),
           then rebuild RUN/draft from RUN/snap: every item with what it needs is applied; the memory index is the frozen
           one plus the checked rewrites saved by index-apply, minus lines whose file is gone. With --approvals, only the
           approved items, into --out (what apply writes to the live files). Never writes outside the run folder.
"""
import argparse
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
import ledger  # noqa: E402

RANK = {"지움": 3, "고침": 2, "합침": 2, "옮김": 2, "그대로": 0, "더함": 1}
GLOBAL = "config/CLAUDE.md"
BUILTIN = re.compile(r"시키지 않아도|원래 (한다|세운다|하는)|기본으로 (한다|세운다)|이미 (그렇게|알아서)|already does|does this (anyway|by default)")


def jl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []


def gap_rows(path, aliases):
    """Rows of a gap-check table: | 파일 | 줄 | 판정 | 종류 | 이유 |."""
    rows, idx = [], None
    for ln in ledger.out_text(path).splitlines():
        if not ln.startswith("|"):
            idx = None
            continue
        cells = [c.strip(" `") for c in ln.strip().strip("|").split("|")]
        if idx is None:
            names = {"파일": ("파일", "file"), "줄": ("줄", "line"), "판정": ("판정", "verdict"), "종류": ("종류", "kind", "type"),
                     "이유": ("이유", "reason", "why")}  # the rubric asks for Korean headers; English ones are read too
            idx = {k: next((i for i, c in enumerate(cells) if c.lower() in v), None) for k, v in names.items()}
            if idx["파일"] is None or idx["판정"] is None:
                idx = {}
            continue
        if not idx or re.match(r"^[\s:-]+$", cells[0]) or len(cells) <= max(v for v in idx.values() if v is not None):
            continue
        f = cells[idx["파일"]]
        for k, d in aliases.items():
            if f.startswith(k):
                f = d + f[len(k):]
        line = cells[idx["줄"]] if idx.get("줄") is not None else ""
        m = re.match(r"(\d+)", line)
        verdict = re.match(r"(지움|고침|옮김|합침|그대로)", cells[idx["판정"]])
        rows.append({"file": f, "line": int(m.group(1)) if m else None, "verdict": verdict.group(1) if verdict else cells[idx["판정"]], "raw": ln.strip()[:240],
                     "kind": cells[idx["종류"]] if idx.get("종류") is not None else "", "reason": cells[idx["이유"]] if idx.get("이유") is not None else ""})
    return rows


def unpress(text, words):
    """Take pressure words out of one line (the rubric's default for «위임 압박»)."""
    t = text
    t = re.sub(r"\s*[—-]\s*적극적", "", t)
    t = re.sub(r"\s*\(\s*\)", "", t)
    t = re.sub(r"\s*\((MUST|NEVER|ALWAYS|CRITICAL)\)", "", t)
    for w in ("PROACTIVELY", "반드시 ", "절대 ", "무조건 ", "**MUST**", "MUST ", "CRITICAL "):
        t = t.replace(w, "")
    return re.sub(r"[ \t]{2,}", " ", t).rstrip()


def frag_at(units, file, line):
    return [u for u in units.get(file, []) if u["lines"][0] <= line <= u["lines"][1]]


def skeleton(a):
    run = a.run
    snap = json.load(open(os.path.join(run, "snap.json")))
    kinds = {r: m["kind"] for r, m in snap.items()}
    units = {}
    for u in jl(os.path.join(run, "units-src.jsonl")):
        units.setdefault(u["file"], []).append(u)
    aliases = json.load(open(os.path.join(run, "aliases.json"))) if os.path.exists(os.path.join(run, "aliases.json")) else {}
    us = json.load(open(os.path.join(run, "units.json")))
    base_units = {u["id"] for u in us if not u.get("reaudit_of")}
    pat = common.patterns()
    cand = []  # (file, a, b, item)

    def add(file, a1, b1, it):
        if kinds.get(file) == "memory-index" or file not in kinds:
            return
        cand.append((file, a1, b1, it))

    for f in jl(os.path.join(run, "audit", "findings.jsonl")):
        if f.get("unit") not in base_units or not f.get("atomic") or not f.get("span"):
            continue
        if f.get("recommendation") == "그대로" and BUILTIN.search(f["claim"]) and kinds.get(f["file"]) != "memory-index":
            # the audit only flagged it, but its own reason is the rubric's «모델이 원래 하는 일»: propose the default and ask
            a1, b1 = f["span"][0], f["span"][1] or f["span"][0]
            add(f["file"], a1, b1, {"action": "지움", "file": f["file"], "lines": [a1, b1], "effect": re.sub(r"\s+", " ", f["claim"])[:300],
                                    "evidence": [{"type": "ai-judgment", "note": f"공식 점검 {f['finding']}은 알림만 — 이유가 «모델이 원래 하는 일»이라 기준표 기본 처리(지움)", "finding": f["finding"]}],
                                    "question": "공식 점검은 알림만 했습니다. 모델이 원래 하는 일이라 지우기를 권합니다. 남길 줄이 있으면 말씀해 주세요."})
            continue
        if f.get("recommendation") not in ("지움", "고침"):
            continue
        a1, b1 = f["span"][0], f["span"][1] or f["span"][0]
        it = {"action": f["recommendation"], "file": f["file"], "lines": [a1, b1], "effect": re.sub(r"\s+", " ", f["claim"])[:300],
              "evidence": [{"type": "official-audit", "finding": f["finding"]}]}
        if f["recommendation"] == "고침":
            if f.get("replacement"):
                it["new"] = f["replacement"]
            else:
                it["needs"] = "new"
        add(f["file"], a1, b1, it)
    for done in sorted(os.listdir(os.path.join(run, "audit"))):
        if not done.endswith(".done"):
            continue
        d = json.load(open(os.path.join(run, "audit", done)))
        if d.get("producer") != "rubric-model" or d.get("unit") not in base_units or not common.runner_ok(os.path.join(run, "audit", done))[0]:
            continue
        for r in gap_rows(os.path.join(run, "audit", done[:-5] + ".out"), aliases):
            if r["verdict"] not in ("지움", "고침", "옮김", "합침") or r["file"] not in kinds:
                continue
            ev = [{"type": "ai-judgment", "note": f"빈 곳 점검 {done[:-5]} «{r['kind']}»: {r['reason'][:200]}"}]
            k = kinds[r["file"]]
            front = r["line"] and any(u["kind"] == "front" for u in frag_at(units, r["file"], r["line"]))
            if k == "memory-topic" and r["verdict"] == "지움" and ("끝난 작업" in r["kind"] or "검증 규모" in r["kind"] or not r["line"] or front):
                add(r["file"], 1, 10 ** 6, {"action": "지움", "file": r["file"], "effect": f"{r['kind']}: {r['reason'][:200]}", "evidence": ev})
            elif k == "memory-topic" and r["verdict"] == "옮김" and "전역" in r["kind"]:
                text = open(os.path.join(run, "snap", r["file"]), encoding="utf-8", errors="replace").read()
                m = re.search(r"(?m)^description:\s*(.+)$", text)
                desc = (m.group(1).strip().strip("\"'") if m else "").strip()
                it = {"action": "합침", "file": r["file"], "dest": GLOBAL, "effect": f"모든 레포에 해당: {r['reason'][:200]}", "evidence": ev}
                if any(u["kind"] == "code" for u in units.get(r["file"], [])):
                    it["needs"] = "new"  # a code block cannot be merged into a line; say what to carry over
                elif desc:
                    it["new"] = "- " + desc
                else:
                    it["needs"] = "new"
                add(r["file"], 1, 10 ** 6, it)
            elif r["line"] and k != "memory-topic" or (r["line"] and r["verdict"] in ("지움", "고침")):
                fr = frag_at(units, r["file"], r["line"])
                if not fr:
                    continue
                it = {"action": r["verdict"] if r["verdict"] in ("지움", "고침") else "고침", "file": r["file"],
                      "lines": [fr[0]["lines"][0], fr[-1]["lines"][1]], "effect": f"{r['kind']}: {r['reason'][:250]}", "evidence": ev}
                if "한 레포" in r["kind"]:
                    it["move_note"] = r["reason"][:200]
                if r["verdict"] in ("옮김", "합침"):
                    # the line in this file is fixed here (generalized); where its repo-specific part belongs is a note —
                    # a destination outside the copy is not a reason to leave the global line as it is
                    it["move_note"] = r["reason"][:200]
                    it["needs"] = "new"
                if it["action"] == "고침" and "상속" in r["kind"]:
                    hs = [u for u in units.get(r["file"], []) if u["kind"] == "heading"]
                    heads = [u for u in hs if u["lines"][0] <= r["line"]][-1:] or [u for u in hs if 0 < u["lines"][0] - r["line"] <= 3][:1]
                    if heads:  # the mark belongs on the section's heading (the one above, or one just below a comment line)
                        fr = heads
                        it["lines"] = fr[0]["lines"]
                    it["mark"] = True
                    mark = pat["scope_marks"][0]
                    spelled = [q for q in re.findall(r"`([^`]+)`|«([^»]+)»", r["reason"]) for q in q if q]
                    head = next((q for q in spelled if q.startswith("#") and mark in q), None)
                    # the heading the check spelled out (with the mark), else the old heading without pressure words + the mark
                    it["new"] = head or (unpress(fr[0]["text"], pat["pressure"]).rstrip() + " " + mark)
                elif it["action"] == "고침":
                    old = "\n".join(u["text"] for u in fr)
                    more = re.search(r"(도|또한|까지|함께)\s*(같은 이유로\s*)?(지운|지워|지우|바꾼|바꿔|바꾸|뺀|빼|고친|고쳐)", r["reason"])
                    if "압박" in r["kind"] and unpress(old, pat["pressure"]) != old and not more:
                        # only the pressure words were asked for: take them out; a row asking for more needs your words
                        it["new"] = unpress(old, pat["pressure"])
                    else:
                        it["needs"] = "new"
                add(r["file"], it["lines"][0], it["lines"][1], it)
    lint = json.load(open(os.path.join(run, "lint-before.json")))
    for e in lint.get("errors", []):
        m = re.match(r"^([^:]+):(\d+): broken link (\[\[([^\]]+)\]\]|\(([^)]+)\))", e)
        if not m:
            continue
        file, line, target = m.group(1), int(m.group(2)), m.group(4) or m.group(5)
        fr = frag_at(units, file, line)
        if not fr:
            continue
        u = fr[0]
        keep = [s["text"] for s in u["sentences"] if target not in s["text"]]
        ev = [{"type": "ai-judgment", "note": f"기계 검사: 끊긴 링크 {target}"}]
        if u["kind"] in ("item", "para") and keep and len(keep) < len(u["sentences"]):
            prefix = re.match(r"^(\s*(?:[-*+]|\d+\.)\s+)", u["text"])
            new = " ".join(keep)
            if prefix and not new.lstrip().startswith(prefix.group(1).strip()):
                new = prefix.group(1) + new.lstrip()
            add(file, u["lines"][0], u["lines"][1], {"action": "고침", "file": file, "lines": u["lines"], "new": new,
                                                     "effect": f"없는 파일 «{target}»을 가리킨다", "evidence": ev})
        else:
            add(file, u["lines"][0], u["lines"][1], {"action": "지움", "file": file, "lines": u["lines"],
                                                     "effect": f"없는 파일 «{target}»을 가리킨다", "evidence": ev})
    # merge by place: a whole-file item swallows line items in that file; overlapping line items become one
    items = []
    for file, a1, b1, it in sorted(cand, key=lambda x: (x[0], x[1], -RANK.get(x[3]["action"], 0))):
        hit = next((x for x in items if x["file"] == file and x["_a"] <= b1 and x["_b"] >= a1), None)
        if not hit:
            items.append(dict(it, _a=a1, _b=b1))
            continue
        strong, weak = (hit, it) if RANK.get(hit["action"], 0) >= RANK.get(it["action"], 0) else (it, hit)
        merged = dict(strong, _a=min(hit["_a"], a1), _b=max(hit["_b"], b1))
        if "lines" in hit and "lines" in it and "lines" in strong:
            merged["lines"] = [merged["_a"], merged["_b"]]
        evs = []
        for ev in strong.get("evidence", []) + weak.get("evidence", []):
            if ev.get("type") == "official-audit" and ev is not None and ev in weak.get("evidence", []) and weak["action"] != strong["action"]:
                ev = {"type": "ai-judgment", "note": f"공식 점검 {ev['finding']}은 «{weak['action']}» 권고 — 같은 자리에서 «{strong['action']}»",
                      "finding": ev["finding"]}
            if ev not in evs:
                evs.append(ev)
        merged["evidence"] = evs
        if merged.get("action") == "고침" and weak["action"] == "고침":
            mark = pat["scope_marks"][0]
            if strong.get("mark") and weak.get("new"):  # the other rewrite of the heading, plus the mark
                merged["new"] = weak["new"].rstrip() + " " + mark
                merged.pop("needs", None)
            elif weak.get("mark") and merged.get("new"):
                merged["new"] = merged["new"].rstrip() + " " + mark
            elif not merged.get("new") and weak.get("new"):
                merged["new"] = weak["new"]
                merged.pop("needs", None)
            if strong.get("mark") or weak.get("mark"):
                merged["mark"] = True
        items[items.index(hit)] = merged
    gone = {os.path.basename(x["file"])[:-3] for x in items if x["action"] in ("지움", "합침", "옮김") and "lines" not in x}
    if gone:
        rx = re.compile("|".join(re.escape(g) for g in sorted(gone, key=len, reverse=True)))
        for file, us_ in units.items():
            if kinds.get(file) == "memory-index" or os.path.basename(file)[:-3] in gone:
                continue
            for u in us_:
                hit = [x for x in u["sentences"] if rx.search(x["text"])]
                if not hit or u["kind"] not in ("item", "para", "row"):
                    continue
                cur = next((x for x in items if x["file"] == file and x["_a"] <= u["lines"][1] and x["_b"] >= u["lines"][0]), None)
                keep = [x["text"] for x in u["sentences"] if not rx.search(x["text"])]
                ev = {"type": "ai-judgment", "note": "이번에 지우는 파일을 가리키는 문장"}
                if cur:
                    if cur["action"] == "고침" and not cur.get("new") and cur.get("needs") == "new":
                        if keep:  # the words to keep are the ones not pointing at a deleted file
                            cur["new"] = " ".join(keep)
                        else:
                            cur["action"] = "지움"
                        cur.pop("needs", None)
                    elif cur["action"] == "고침" and cur.get("new"):
                        kept = [x for x in re.split(r"(?<=[.!?。])\s+", cur["new"]) if not rx.search(x)]
                        if kept:
                            cur["new"] = " ".join(kept)
                        else:  # nothing left but the dead links: the line goes
                            cur["action"] = "지움"
                            cur.pop("new", None)
                    continue
                prefix = re.match(r"^(\s*(?:[-*+]|\d+\.)\s+)", u["text"])
                new = " ".join(keep)
                if prefix and keep and not new.lstrip().startswith(prefix.group(1).strip()):
                    new = prefix.group(1) + new.lstrip()
                items.append({"action": "고침" if keep else "지움", "file": file, "lines": u["lines"], "_a": u["lines"][0], "_b": u["lines"][1],
                              "effect": "지우는 파일을 가리켜 끊긴 링크가 된다", "evidence": [ev], **({"new": new} if keep else {})})
    out = []
    for n, it in enumerate(items, 1):
        it = {k: v for k, v in it.items() if not k.startswith("_")}
        if it.get("lines") and it["lines"][1] >= 10 ** 6:  # whole file: say so, so later filled ids do not turn it into lines
            it.pop("lines")
            it["whole"] = True
        out.append(dict({"id": f"S{n:03d}"}, **it))
    dest = a.out or os.path.join(run, "items.jsonl")
    with open(dest, "w", encoding="utf-8") as fh:
        for it in out:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    lines = ["| id | 처리 | 자리 | 필요 | 생기는 일 |", "|---|---|---|---|---|"]
    for it in out:
        place = it["file"] + (f":{it['lines'][0]}" if it.get("lines") else " (파일 전체)")
        lines.append(f"| {it['id']} | {it['action']}{' → ' + it['dest'] if it.get('dest') else ''} | {place} | {it.get('needs', '')} | "
                     f"{it['effect'][:120].replace('|', '/')} |")
    open(os.path.join(run, "skeleton.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    need = sum(1 for it in out if it.get("needs"))
    print(f"skeleton: {len(out)} items ({need} need your words) -> {dest}; list: {os.path.join(run, 'skeleton.md')}")
    return 0


DERIVED = ("units", "now", "fate", "dropped_terms", "dropped_flips", "filled", "whole")


def merge_edits(items, edits):
    """{"id", "drop": true} removes · {"id", fields…} updates that item · an id not there yet is a new item.
    An edit that moves the place («file» / «lines») clears the cells derived from the old place, so fill redoes them."""
    by = {it["id"]: it for it in items}
    order = [it["id"] for it in items]
    for e in edits:
        i = e.get("id")
        if e.get("drop"):
            by.pop(i, None)
        elif i in by:
            if "lines" in e or "file" in e or ("action" in e and e["action"] != by[i].get("action")):
                for k in DERIVED:  # another place or another kind of change: the derived cells are redone
                    if k not in e:
                        by[i].pop(k, None)
            if e.get("new") is not None and "fate" not in e and by[i].get("filled") != "fate":
                by[i].pop("fate", None)  # a new text needs a new fate (fill-owned ones are redone anyway)
            by[i].update({k: v for k, v in e.items() if k != "id"})
            if e.get("new") or e.get("dest") or e.get("action") in ("지움", "그대로"):
                by[i].pop("needs", None)
        else:
            by[i] = dict(e)
            order.append(i)
    return [by[i] for i in order if i in by]


def build(run, items, target, index_units=None):
    """Rebuild TARGET from RUN/snap with ITEMS. Built aside and swapped in, so a failure leaves the old tree whole.
    INDEX_UNITS (approved-only builds): the index lines allowed to change — the units of approved index-repair items;
    every other index line stays as frozen, even when its file goes (those are reported as dangling)."""
    snap = os.path.join(run, "snap")
    tmp = target.rstrip("/") + ".building"
    if os.path.exists(tmp):
        shutil.rmtree(tmp)
    shutil.copytree(snap, tmp)
    units = {}
    for u in jl(os.path.join(run, "units-src.jsonl")):
        units.setdefault(u["file"], []).append(u)
    by_uid = {u["uid"]: u for us in units.values() for u in us}
    edits, appends, gone, skipped = {}, {}, set(), []
    for it in items:
        act = it.get("action")
        if it.get("held_by_user") or act == "그대로" or it.get("kind") == "index-repair":
            continue
        if it.get("needs"):
            skipped.append(f"{it['id']}: needs {it['needs']}")
            continue
        us = [by_uid[x] for x in it.get("units", []) if x in by_uid]
        if not us and it.get("file") and act != "더함":
            fu = units.get(it["file"], [])
            us = [u for u in fu if not it.get("lines") or (u["lines"][0] <= it["lines"][-1] and u["lines"][1] >= it["lines"][0])]
        all_ids = {u["uid"] for u in units.get(it.get("file"), [])}
        whole = act in ("지움", "옮김", "합침") and it.get("file") and not it.get("lines") and \
            (it.get("whole") or not it.get("units") or (all_ids and all_ids <= set(it.get("units", []))))
        if whole:
            gone.add(it["file"])
        else:
            for k, u in enumerate(us):
                edits.setdefault(u["file"], []).append((u["lines"][0], u["lines"][1],
                                                        it.get("new") if act == "고침" and k == 0 else None))
        if act in ("옮김", "합침", "더함") and it.get("dest") and (it.get("new") or act == "옮김"):
            body = it.get("new") or "\n".join(u["text"] for u in us)
            appends.setdefault(it["dest"], []).append(body)
    for rel in gone:
        p = os.path.join(tmp, rel)
        if os.path.exists(p):
            os.remove(p)
    for rel, es in edits.items():
        p = os.path.join(tmp, rel)
        if rel in gone or not os.path.exists(p):
            continue
        lines = open(p, encoding="utf-8").read().split("\n")
        for s, e, new in sorted(set(es), key=lambda x: -x[0]):
            lines[s - 1:e] = new.split("\n") if new is not None else []
        open(p, "w", encoding="utf-8").write(re.sub(r"\n{3,}", "\n\n", "\n".join(lines)))
    for rel, bodies in appends.items():
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        txt = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        open(p, "w", encoding="utf-8").write(txt.rstrip("\n") + "\n\n" + "\n".join(bodies) + "\n")
    names = {os.path.basename(r) for r in gone}
    rw_p = os.path.join(run, "index-rewrites.json")
    rewrites = json.load(open(rw_p, encoding="utf-8")) if os.path.exists(rw_p) else {}
    dangling = []
    for rel in ledger.index_files(snap):  # the index: the frozen one + your checked rewrites − lines whose file is gone
        p = os.path.join(tmp, rel)
        d = os.path.dirname(p)
        repl = rewrites.get(rel, {})
        uid_at = {u["lines"][0]: u["uid"] for u in units.get(rel, [])}
        out = []
        for n, e in enumerate(open(p, encoding="utf-8").read().split("\n"), 1):
            m = ledger.INDEX_LINE.match(e)
            if m and index_units is not None and uid_at.get(n) not in index_units:
                if os.path.basename(m.group(1)) in names or not os.path.exists(os.path.join(d, m.group(1))):
                    dangling.append(f"{rel}:{n} {m.group(1)}")
                out.append(e)  # not approved to change: stays as frozen
                continue
            if m and (os.path.basename(m.group(1)) in names or not os.path.exists(os.path.join(d, m.group(1)))):
                continue
            if m and m.group(2) and m.group(1) in repl:
                e = e[: e.rfind(m.group(2))] + repl[m.group(1)]
            out.append(e)
        open(p, "w", encoding="utf-8").write("\n".join(out))
    if os.path.exists(target):
        shutil.rmtree(target)
    os.replace(tmp, target)
    if dangling:
        print(f"index repair not approved: {len(dangling)} index lines stay although their file goes — "
              + ", ".join(dangling[:5]) + (" …" if len(dangling) > 5 else ""))
    return gone, edits, appends, skipped


def apply(a):
    run = a.run
    items_p = a.items or os.path.join(run, "items.jsonl")
    edits_p = a.edits or os.path.join(run, "items-edits.jsonl")
    items = jl(items_p)
    if a.approvals:  # the tree to write to the live files: approved items only, items.jsonl untouched
        if not os.path.exists(a.approvals):
            print("refused: no approval recorded (ledger.py approve) — no approved-only tree built")
            return 4
        status = json.load(open(a.approvals, encoding="utf-8"))["status"]
        chosen = [it for it in items if status.get(it.get("id")) == "approve"]
        idx_ok = {u for it in chosen if it.get("kind") == "index-repair" for u in it.get("units", [])}
        gone, edits, appends, skipped = build(run, chosen, a.out or os.path.join(run, "draft-approved"), index_units=idx_ok)
        print(f"approved-only tree: {len(chosen)} of {len(items)} items, {len(gone)} files removed, {len(edits)} files edited")
        return 0
    if os.path.exists(edits_p):
        items = merge_edits(items, jl(edits_p))
    gone, edits, appends, skipped = build(run, items, a.out or os.path.join(run, "draft"))
    with open(items_p + ".tmp", "w", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    os.replace(items_p + ".tmp", items_p)
    if os.path.exists(edits_p):  # only now that the items and the draft are written
        os.replace(edits_p, edits_p + ".merged")
    print(f"draft rebuilt: {len(items)} items, {len(gone)} files removed, {len(edits)} files edited, {len(appends)} destinations"
          + (f"; skipped {len(skipped)} (" + ", ".join(skipped[:8]) + (" …" if len(skipped) > 8 else "") + ")" if skipped else ""))
    return 0


MIN_CAP = 90  # bytes per description below which rewriting is refused in favour of merging (index-plan uses the same bar)


def index_entries(path):
    out = []
    for i, ln in enumerate(open(path, encoding="utf-8").read().split("\n")):
        m = ledger.INDEX_LINE.match(ln)
        if m and m.group(2):
            out.append({"i": i, "line": ln, "target": m.group(1), "desc": m.group(2).strip(), "prefix": ln[: ln.rfind(m.group(2))]})
    return out


def index_sheet(a):
    run = a.run
    lim = json.load(open(a.limits or os.path.join(run, "limits.json"), encoding="utf-8"))["values"]
    tb, tl = int(int(lim["memory_index_max_bytes"]) * a.target), int(int(lim["memory_index_max_lines"]) * a.target)
    draft = os.path.join(run, "draft")
    sheet = {"rules": "뜻 전체를 한 문장으로. 앞부분만 남기지 않는다. 부정(하지 마라·않는다)·범위(만·모든·항상)는 그대로 둔다. "
                      "max_bytes(UTF-8 바이트) 안으로. 날짜·출처 괄호는 주제 파일에 있으니 빼도 된다.", "lines": [], "files": {}}
    for rel in ledger.index_files(draft):
        p = os.path.join(draft, rel)
        text = open(p, encoding="utf-8").read()
        es = index_entries(p)
        size = len(text.encode("utf-8"))
        budget = tb - (size - sum(len(e["desc"].encode()) for e in es))
        lens = [len(e["desc"].encode()) for e in es]
        lo, hi = 0, max(lens or [0])
        while lo < hi:  # the largest cap c with sum(min(len, c)) <= budget
            c = (lo + hi + 1) // 2
            if sum(min(n, c) for n in lens) <= budget:
                lo = c
            else:
                hi = c - 1
        cap = lo
        over = [e for e in es if len(e["desc"].encode()) > cap] if size > tb else []
        if over and cap < MIN_CAP:  # every line squeezed under ~30 Korean characters loses meaning: merging is the call to ask
            sheet["merge_needed"] = True
            sheet["files"][rel] = {"bytes": size, "target_bytes": tb, "cap": cap, "merge_needed": True}
            print(f"{rel}: {size} bytes (target {tb}) · cap would be {cap} bytes (< {MIN_CAP}) — do not rewrite; ask at gate 2 to merge "
                  f"similar topic files (or drop more lines), then run draft and index again")
            continue
        lines_over = len(text.splitlines()) > tl
        sheet["files"][rel] = {"bytes": size, "target_bytes": tb, "cap": cap, "lines_over_target": lines_over}
        d = os.path.dirname(p)
        for e in over:
            tp = os.path.join(d, e["target"])
            m = re.search(r"(?m)^description:\s*(.+)$", open(tp, encoding="utf-8", errors="replace").read()) if os.path.exists(tp) else None
            sheet["lines"].append({"file": rel, "target": e["target"], "now": e["desc"], "max_bytes": cap,
                                   "topic_description": (m.group(1).strip().strip("\"'") if m else "")[:300]})
        print(f"{rel}: {size} bytes (target {tb}) · cap {cap} bytes · {len(over)} lines to rewrite"
              + (" · still over the line target: drop or merge lines" if lines_over else ""))
    json.dump(sheet, open(os.path.join(run, "index-sheet.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


def index_apply(a):
    run = a.run
    pat = common.patterns()
    sheet = json.load(open(os.path.join(run, "index-sheet.json"), encoding="utf-8"))
    raw = open(a.answers, encoding="utf-8").read()
    ans = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    by = {(x["file"], x["target"]): x for x in sheet["lines"]}
    only = {x["target"]: x for x in sheet["lines"]}
    refused, done = [], 0
    files = {}
    for key, new in ans.items():
        x = by.get(tuple(key.split("::", 1))) if "::" in key else only.get(key)
        if not x or not isinstance(new, str):
            refused.append({"target": key, "why": "not on the sheet"})
            continue
        was, now = common.norm(x["now"]), common.norm(new.strip().lstrip("—- ").strip())
        why = []
        if len(now) < len(was) and was.startswith(now.rstrip(" .…")):
            why.append("cut short: the start of the old text — rewrite the whole meaning")
        lost = ledger.flips(was, pat["flip_classes"]) - ledger.flips(now, pat["flip_classes"])
        if lost:
            why.append(f"lost {sorted(lost)}: keep the ban, limit or scope")
        if len(now.encode()) > x["max_bytes"] * 1.1:
            why.append(f"too long: {len(now.encode())} bytes > {x['max_bytes']}")
        if why:
            refused.append({"target": x["target"], "now": x["now"], "answer": now, "why": "; ".join(why)})
            continue
        files.setdefault(x["file"], {})[x["target"]] = now
    rw_p = os.path.join(run, "index-rewrites.json")
    saved = json.load(open(rw_p, encoding="utf-8")) if os.path.exists(rw_p) else {}
    for rel, repl in files.items():
        saved.setdefault(rel, {}).update(repl)
    json.dump(saved, open(rw_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)  # rebuilds keep only these
    for rel, repl in files.items():
        p = os.path.join(run, "draft", rel)
        lines = open(p, encoding="utf-8").read().split("\n")
        for e in index_entries(p):
            if e["target"] in repl:
                lines[e["i"]] = e["prefix"] + repl[e["target"]]
                done += 1
        open(p, "w", encoding="utf-8").write("\n".join(lines))
    json.dump(refused, open(os.path.join(run, "index-refused.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"index rewrite: {done} applied, {len(refused)} refused (left as they were)")
    for r in refused[:20]:
        print(f"  refused {r['target']}: {r['why']}")
    return 1 if refused else 0


def merge_plan(a):
    """When the index only fits by squeezing every line under MIN_CAP, propose merges as items carrying the question:
    topic files whose names share a leading topic join the first of them (bodies moved verbatim, front matter dropped).
    Approve = merge, «보류» = keep apart. Written as edits (RUN/items-edits.jsonl); stops once the index would fit."""
    run = a.run
    lim = json.load(open(a.limits or os.path.join(run, "limits.json"), encoding="utf-8"))["values"]
    tb = int(int(lim["memory_index_max_bytes"]) * 0.8)
    draft = os.path.join(run, "draft")
    items = jl(os.path.join(run, "items.jsonl"))
    # a file another item already changes (or receives) is not merged: two changes to one file would clash
    taken = {i.get("file") for i in items} | {i.get("dest") for i in items if i.get("dest")}
    if any(str(i.get("id", "")).startswith("M") for i in items):
        print("merge items already proposed — nothing new")
        return 0
    units = {}
    for u in jl(os.path.join(run, "units-src.jsonl")):
        units.setdefault(u["file"], []).append(u)
    edits, n = [], 0
    for rel in ledger.index_files(draft):
        p = os.path.join(draft, rel)
        size = os.path.getsize(p)
        d = os.path.dirname(rel)
        entries = {e["target"]: e for e in index_entries(p)}
        groups = {}
        for target, e in entries.items():
            f = os.path.join(d, target)
            if f in taken or not os.path.exists(os.path.join(draft, f)) or any(u["kind"] == "code" for u in units.get(f, [])):
                continue
            toks = os.path.basename(target)[:-3].split("-")
            key = "-".join(toks[:2]) if len(toks) > 2 else toks[0]
            groups.setdefault(key, []).append(f)
        plan = sorted(((k, sorted(v)) for k, v in groups.items() if len(v) >= 2), key=lambda kv: -len(kv[1]))
        for key, members in plan:
            if size <= tb:
                break
            leader, rest = members[0], members[1:]
            for f in rest:
                name = os.path.basename(f)[:-3]
                link = re.compile(r"\[\[" + re.escape(name) + r"\]\]|\(" + re.escape(name) + r"\.md\)")
                linking = [u for fu, us_ in units.items() if fu != f and not fu.endswith("MEMORY.md") for u in us_ if link.search(u["text"])]
                busy = [u for u in linking if any(i.get("file") == u["file"] and (not i.get("lines") or
                                                  (i["lines"][0] <= u["lines"][1] and i["lines"][-1] >= u["lines"][0])) for i in items + edits)]
                if busy:
                    continue  # a line that links here is already being changed: merging would clash with it
                text = open(os.path.join(run, "snap", f), encoding="utf-8").read()
                m = re.match(r"---\n.*?\n---\n?", text, re.S)
                body = (text[m.end():] if m else text).strip()
                if not body:
                    continue
                n += 1
                edits.append({"id": f"M{n:03d}", "action": "합침", "file": f, "whole": True, "dest": leader, "new": body,
                              "effect": f"목차 한도: 줄마다 {MIN_CAP}바이트 아래로 깎지 않고 «{key}» 주제 파일을 하나로 모은다",
                              "evidence": [{"type": "ai-judgment", "note": f"이름이 «{key}»로 시작하는 주제 파일 {len(members)}개 — 목차 줄을 줄이려고 합침"}],
                              "question": f"«{key}» 주제 파일 {len(members)}개를 {os.path.basename(leader)}에 합칠까요? (권장: 합침 — 목차 줄 {len(rest)}개가 빠진다. 보류하면 따로 둔다)"})
                size -= len((entries[os.path.basename(f)]["line"] + "\n").encode())
                lname = os.path.basename(leader)[:-3]
                for u in linking:  # links to the merged file follow it to its new home (re-pointed, not turned into text)
                    n += 1
                    edits.append({"id": f"M{n:03d}", "action": "고침", "file": u["file"], "lines": u["lines"],
                                  "new": link.sub(lambda m_: f"[[{lname}]]" if m_.group(0).startswith("[[") else f"({lname}.md)", u["text"]),
                                  "effect": f"합친 파일 «{name}»을 가리키던 링크를 합쳐진 곳 «{lname}»으로 다시 잇는다",
                                  "evidence": [{"type": "ai-judgment", "note": "합침에 딸린 링크 다시 잇기"}],
                                  "question": f"(위 «{key}» 합침에 딸림) 합치면 이 링크도 함께 바뀝니다. 보류하면 합침도 함께 보류하세요"})
        print(f"{rel}: {len(edits)} merge items proposed; index would be about {size} bytes (target {tb})"
              + ("" if size <= tb else " — still over: more deletions or rewrites needed"))
    if edits:
        with open(os.path.join(run, "items-edits.jsonl"), "a", encoding="utf-8") as fh:
            for e in edits:
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    k = s.add_parser("skeleton"); k.add_argument("--run", required=True); k.add_argument("--out")
    x = s.add_parser("apply"); x.add_argument("--run", required=True); x.add_argument("--items"); x.add_argument("--edits")
    x.add_argument("--approvals", help="build only the approved items (into --out, default RUN/draft-approved)"); x.add_argument("--out")
    ix = s.add_parser("index-sheet"); ix.add_argument("--run", required=True); ix.add_argument("--limits"); ix.add_argument("--target", type=float, default=0.8)
    mp = s.add_parser("merge-plan"); mp.add_argument("--run", required=True); mp.add_argument("--limits")
    ia = s.add_parser("index-apply"); ia.add_argument("--run", required=True); ia.add_argument("--answers", required=True)
    a = p.parse_args()
    return {"skeleton": skeleton, "apply": apply, "index-sheet": index_sheet, "index-apply": index_apply, "merge-plan": merge_plan}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
