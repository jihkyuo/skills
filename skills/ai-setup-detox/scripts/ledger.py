#!/usr/bin/env python3
"""The ledger: atomic findings, source fragments, item checks, approvals, and where every sentence went.

  findings --run RUN                         official-tool outputs -> RUN/audit/findings.jsonl (atomic or unusable)
  units    --root DIR --out F.jsonl          fragments (front-matter field, heading, list item, paragraph, code, table row)
                                             and their sentences, with ids  file#sha8-n  /  file#sha8-n.k
  check    --run RUN --items I.jsonl         four cells, sources, 1:1 binding -> RUN/items-checked.jsonl (tags computed here)
  approve  --run RUN --items I.jsonl --reply-file F [--harness H.md]   reply grammar -> RUN/approvals.json
  coverage --run RUN --items I.jsonl --before DIR --after DIR [--approvals A.json]
  render   --run RUN --items I.jsonl         where-did-it-go table (markdown)
  proposal --run RUN --items items-checked.jsonl --out F.md   the four cells of every item, in the proposal order
                                             (지움 → 고침 → 옮김·합침 → 그대로 → 더함 apart → 보류), so the chat shows a summary
  account  --run RUN --items I.jsonl [--not-proposed F.jsonl] [--scope base|reaudit|all] [--out RUN/accounting.md]
           every finding gets a fate: an item, «not proposed + reason», or «held + reason» — anything else is «missing» (exit 1)
           F.jsonl lines: {"finding": "U1#12", "why": "keep|outside|tool", "reason": "...", "where": "..."} | {"file": "x.md", ...} | {"lint": "<start>", ...}
           only real blocks may leave a finding unproposed: keep (the audit itself said nothing to fix — official findings only),
           outside (the place to fix or move it to is outside the audited copy; "where" names it), tool (another tool owns and
           rewrites that block; "where" names it). Priority, volume, «next round», «ask the user later» are refused (counted missing):
           make an item instead — a meaning only a person can settle becomes a gate-2 question with a recommendation.
  index-plan --root DIR --limits L.json [--target 0.8]   how far each MEMORY.md must shrink, which lines to rewrite
  fill     --run RUN --items I.jsonl --after DRAFT   fill the mechanical cells in place, so the model writes less:
             «file» + «lines» [a, b] (or «file» alone for a whole-file 지움/옮김) -> «units»; «units» -> «now»;
             for 고침/합침 without «fate»: each source sentence -> the draft sentence it went to (same text, or the
             new sentence sharing most content words) or dropped; lost words -> dropped_terms, negation/only/all
             changes -> dropped_flips (those need separate approval). Cells the model wrote are never overwritten.
  index-fix  --run RUN --before SNAP --after DRAFT --out F.jsonl [--id P90]
             one repair item per shrunk MEMORY.md: lines matched by link target, fate and dropped words filled in

Item (one line of I.jsonl):
 {"id": "P01", "action": "지움|고침|옮김|합침|그대로|더함", "units": ["config/CLAUDE.md#1a2b3c4d-0"],
  "now": "text as written", "effect": "what actually happens", "evidence": [{"type": "official-audit", "finding": "U1#3"} |
  {"type": "official-doc", "doc": "memory", "quote": "..."} | {"type": "user-said", "ref": "<message id>", "quote": "..."} |
  {"type": "ai-judgment", "note": "..."}], "dest": "config/CLAUDE.md", "new": "new text",
  "fate": [{"sid": "<sentence id>", "dest_quote": "..."} | {"sid": "...", "dropped": true}], "dropped_terms": ["..."]}
"""
import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

ACTIONS = {"지움", "고침", "옮김", "합침", "그대로", "더함"}
SOURCES = {"official-audit", "official-doc", "user-said", "ai-judgment"}
REC = {"rewrite": "고침", "고침": "고침", "고쳐쓰기": "고침", "고쳐 쓰기": "고침", "remove": "지움", "delete": "지움", "지움": "지움",
       "삭제": "지움", "지우기": "지움", "move": "옮김", "옮김": "옮김", "옮기기": "옮김", "merge": "합침", "합침": "합침", "합치기": "합침",
       "flag": "그대로", "알림": "그대로", "표시": "그대로", "keep": "그대로", "유지": "그대로", "add": "더함", "추가": "더함"}
REC_RX = re.compile("(" + "|".join(sorted((re.escape(k) for k in REC), key=len, reverse=True)) + ")", re.I)
FINDING_SECT = re.compile(r"발견|보고|지적|높음|중간|낮음|finding|issue|flag|충돌|conflict|반대로|단독", re.I)
NONFINDING_SECT = re.compile(r"가정|전제|요약|건수|깨끗|질문|정해|결론|assum|summary|count|clean|question|scope|범위|diff", re.I)
LOC = re.compile(r"`?((?:[\w.~-]+/)*[\w.-]+\.md)(?::(\d+)(?:-(\d+))?)?`?")


def jl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if os.path.exists(p) else []


def out_text(path):
    raw = open(path, encoding="utf-8", errors="replace").read()
    try:
        d = json.loads(raw[raw.find("{"):])
        if isinstance(d, dict) and "result" in d:
            return d["result"]
    except ValueError:
        pass
    return raw


# ---------------------------------------------------------------------------- findings
def resolve(loc, snap_rels):
    m = [r for r in snap_rels if r == loc or r.endswith("/" + loc.lstrip("~/").split(".claude/", 1)[-1])]
    return m[0] if len(m) == 1 else None


def parse_findings(text, unit, snap_rels):
    out, section, kind = [], "", "unknown"
    diffs = []
    for m in re.finditer(r"^```diff\n(.*?)^```[ \t]*$", text, re.S | re.M):  # fence only at line start (diff lines may hold "-```")
        cur_file, start, plus = None, None, []
        for ln in m.group(1).splitlines():
            if ln.startswith("--- "):
                if cur_file and start and plus:
                    diffs.append((cur_file, start, "\n".join(plus)))
                cur_file, start, plus = re.sub(r"^[ab]/", "", ln[4:].strip()), None, []
            elif ln.startswith("@@"):
                if cur_file and start and plus:
                    diffs.append((cur_file, start, "\n".join(plus)))
                mm = re.search(r"(\d+)", ln)
                start, plus = (int(mm.group(1)) if mm else None), []
            elif ln.startswith("+") and not ln.startswith("+++"):
                plus.append(ln[1:])
        if cur_file and start and plus:
            diffs.append((cur_file, start, "\n".join(plus)))
    lines = text.splitlines()
    header = None
    fence = False
    for i, ln in enumerate(lines):
        if ln.startswith("```"):
            fence = not fence  # never read headings or rows inside code blocks (diffs hold "# …" lines)
            continue
        if fence:
            continue
        h = re.match(r"^#{1,4}\s+(.*)$", ln)
        if h:
            section = h.group(1)
            kind = "nonfinding" if NONFINDING_SECT.search(section) and not re.search(r"보고|발견|지적|finding", section, re.I) else (
                "finding" if FINDING_SECT.search(section) else "unknown")
            header = None
            continue
        if ln.startswith("|") and re.match(r"^\|[\s:-]+\|", ln):
            continue
        is_row = ln.startswith("|")
        is_block = re.match(r"^(\d+\.|[-*])\s+\*\*", ln) or re.match(r"^\*\*[A-Z]?\d+\.", ln) \
            or (kind == "finding" and re.match(r"^(\d+\.|[-*])\s+\S", ln)) \
            or (kind != "finding" and re.match(r"^(\d+\.|[-*])\s+\S", ln) and LOC.search(ln) and REC_RX.search(ln))
        # plain bullets in a findings section are findings; elsewhere, a bullet naming a file and a change is listed too
        if not (is_row or is_block):
            continue
        if is_row and header is None:
            header = [c.strip() for c in ln.strip().strip("|").split("|")]
            continue
        body = ln
        loc_text, rec_text = body, body
        if is_row and header:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            li = next((k for k, h in enumerate(header) if re.search(r"위치|location|where|파일:줄|^파일$|^file$", h, re.I)), None)
            ri = next((k for k, h in enumerate(header) if re.search(r"조치|권고|처리|action|recommend", h, re.I)), None)
            if li is not None and ri is not None and kind == "unknown":
                kind = "finding"  # a table with a location column and a recommendation column is a findings table
            if li is not None and li < len(cells):
                loc_text = cells[li]
            if ri is not None and ri < len(cells):
                rec_text = cells[ri]
        if is_block:
            j = i + 1
            while j < len(lines) and lines[j].strip() and not re.match(r"^(#|\||```|\d+\.\s|[-*]\s|\*\*[A-Z]?\d+\.)", lines[j]):
                body += "\n" + lines[j]
                j += 1
        fid = f"{unit}#{len(out) + 1}"
        locs = []
        last = None
        for mm in LOC.finditer(loc_text):
            last = mm.group(1)
            locs.append((mm.group(1), int(mm.group(2)) if mm.group(2) else None, int(mm.group(3) or mm.group(2) or 0) or None))
        for mm in re.finditer(r"(?<![\w.])`?:(\d+)(?:-(\d+))?`?", loc_text):
            if last and not any(l[1] == int(mm.group(1)) for l in locs):
                locs.append((last, int(mm.group(1)), int(mm.group(2) or mm.group(1))))
        head = re.split(r"[:：—–(]", rec_text.strip("| "), maxsplit=1)[0] if is_row and rec_text is not body else rec_text
        recs = sorted({REC.get(w.lower(), REC.get(w)) for w in REC_RX.findall(head)})
        f = {"finding": fid, "unit": unit, "section": section, "section_kind": kind, "claim": body.strip()}
        uniq = {(l[0], l[1], l[2]) for l in locs}
        why = None
        if kind != "finding":
            why = f"section «{section}» is not a findings section"
        elif len(uniq) != 1:
            why = f"{len(uniq)} locations in one finding"
        elif len(recs) != 1:
            why = f"{len(recs)} recommendations in one finding"
        else:
            loc, a1, b1 = uniq.pop()
            rel = resolve(loc, snap_rels)
            if not rel:
                why = f"location «{loc}» does not resolve to exactly one file"
            else:
                f.update(file=rel, span=[a1, b1] if a1 else None, recommendation=recs[0])
                for df, start, plus in diffs:
                    if resolve(df.split(" ")[0], snap_rels) == rel and a1 and start and start <= (b1 or a1) and start + plus.count("\n") >= a1:
                        f["replacement"] = plus
        f["atomic"] = why is None
        if why:
            f["unusable"] = why
            if len(recs) == 1:  # not evidence, but account still needs to know a change was asked for, and where
                f.setdefault("recommendation", recs[0])
                if len(uniq) == 1:
                    loc, a1, b1 = next(iter(uniq))
                    rel = resolve(loc, snap_rels)
                    if rel:
                        f.setdefault("file", rel)
                        f.setdefault("span", [a1, b1] if a1 else None)
        out.append(f)
    return out


def findings(a):
    snap_rels = list(json.load(open(os.path.join(a.run, "snap.json"))).keys())
    out = []
    for done in sorted(glob.glob(os.path.join(a.run, "audit", "*.done"))):
        d = json.load(open(done))
        name = os.path.basename(done)[:-5]
        outp = done[:-5] + ".out"
        if d.get("producer") != "official-tool":
            continue
        if common.sha256_file(outp) != d.get("out_sha256"):
            print(f"{name}: output changed after the run — not used")
            continue
        for f in parse_findings(out_text(outp), name, snap_rels):
            f["inputs"] = d.get("inputs", {})
            out.append(f)
    with open(os.path.join(a.run, "audit", "findings.jsonl"), "w", encoding="utf-8") as fh:
        for f in out:
            fh.write(json.dumps(f, ensure_ascii=False) + "\n")
    print(f"{len(out)} findings, {sum(f['atomic'] for f in out)} atomic")
    return 0


# ---------------------------------------------------------------------------- units
def fragments(text):
    """(kind, start_line, end_line, text) for every non-blank fragment."""
    lines = text.splitlines()
    out, i = [], 0
    if lines and lines[0] == "---":
        j = 1
        while j < len(lines) and lines[j] != "---":
            if lines[j].strip():
                out.append(("front", j + 1, j + 1, lines[j]))
            j += 1
        i = j + 1
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if ln.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append(("code", i + 1, j + 1, "\n".join(lines[i:j + 1])))
            i = j + 1
            continue
        if re.match(r"^#{1,6}\s", ln):
            out.append(("heading", i + 1, i + 1, ln))
            i += 1
            continue
        if ln.startswith("|"):
            out.append(("row", i + 1, i + 1, ln))
            i += 1
            continue
        if re.match(r"^\s*([-*+]|\d+\.)\s", ln):
            j = i + 1
            while j < len(lines) and lines[j].strip() and lines[j].startswith(("  ", "\t")) and not re.match(r"^\s*([-*+]|\d+\.)\s", lines[j]):
                j += 1
            out.append(("item", i + 1, j, "\n".join(lines[i:j])))
            i = j
            continue
        j = i + 1
        while j < len(lines) and lines[j].strip() and not re.match(r"^(#|```|\||\s*([-*+]|\d+\.)\s)", lines[j]):
            j += 1
        out.append(("para", i + 1, j, "\n".join(lines[i:j])))
        i = j
    return out


def sentences(kind, text):
    if kind == "code":
        return [text]
    if kind == "row":
        return [c.strip() for c in text.strip().strip("|").split("|") if c.strip()]
    t = common.norm(text)
    parts = re.split(r"(?<=[.!?。;])\s+|(?<=다\.)\s*|\s+·\s+", t)
    return [p for p in parts if p.strip()]


def build_units(root):
    out = []
    for d, _, fs in os.walk(root):
        for f in sorted(fs):
            if not f.endswith(".md"):
                continue
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root)
            seen = {}
            for kind, s, e, text in fragments(open(p, encoding="utf-8", errors="replace").read()):
                h = common.sha256_bytes(common.norm(text).encode("utf-8"))[:8]
                seen[h] = seen.get(h, -1) + 1
                uid = f"{rel}#{h}-{seen[h]}"
                out.append({"uid": uid, "file": rel, "kind": kind, "lines": [s, e], "text": text,
                            "sentences": [{"sid": f"{uid}.{k}", "text": x} for k, x in enumerate(sentences(kind, text))]})
    return out


def units_cmd(a):
    us = build_units(a.root)
    with open(a.out, "w", encoding="utf-8") as fh:
        for u in us:
            fh.write(json.dumps(u, ensure_ascii=False) + "\n")
    print(f"{len(us)} fragments, {sum(len(u['sentences']) for u in us)} sentences")
    return 0


# ---------------------------------------------------------------------------- check
def check_item(it, units, finds, msgs, docs, snapman):
    why, tags = [], []
    act = it.get("action")
    if act not in ACTIONS:
        why.append(f"action «{act}» not in {sorted(ACTIONS)}")
    us = [units.get(u) for u in it.get("units", [])]
    if act != "더함":
        if not it.get("units") or None in us:
            why.append("cell 1: unknown or missing fragment ids")
        elif not it.get("now") or common.norm(it["now"])[:200] not in common.norm(" ".join(u["text"] for u in us)):
            why.append("cell 1: «now» is not the text of those fragments")
    if not it.get("effect"):
        why.append("cell 2 (what actually happens) is empty")
    evs = it.get("evidence") or []
    if not evs:
        why.append("cell 3 (evidence) is empty")
    for ev in evs:
        t = ev.get("type")
        if t not in SOURCES:
            why.append(f"source «{t}» not in {sorted(SOURCES)}")
        elif t == "official-audit":
            f = finds.get(ev.get("finding", ""))
            if not f:
                why.append(f"finding {ev.get('finding')} does not exist")
            elif not f.get("atomic"):
                why.append(f"finding {f['finding']} is not atomic ({f.get('unusable')})")
            elif not us or None in us:
                why.append("official finding needs the item's fragments")
            else:
                bound = all(u["file"] == f["file"] for u in us)
                if bound and f.get("inputs", {}).get(f["file"]) not in (None, (snapman.get(f["file"]) or {}).get("sha256")):
                    bound = False
                    why.append(f"{f['file']} changed since the auditor saw it")
                if bound and f.get("span"):
                    a1, b1 = f["span"]
                    bound = any(u["lines"][0] <= (b1 or a1) and u["lines"][1] >= a1 for u in us)
                    quoted = re.findall(r"«([^»]{6,})»", f["claim"])
                    if bound and quoted and not any(quote_matches(q, " ".join(u["text"] for u in us)) for q in quoted):
                        bound = False
                elif bound:
                    now = common.norm(it.get("now", ""))
                    body = common.norm(open(os.path.join(snapdir_of(snapman), f["file"]), encoding="utf-8").read()) if snapman else ""
                    bound = len(now) >= 15 and now in common.norm(f["claim"]) and body.count(now) == 1
                if not bound:
                    why.append(f"finding {f['finding']} does not point at this item's place")
                elif f.get("recommendation") != act and it.get("deviation"):
                    # cited, not followed, with a reason the user sees: not a hold, and not an «official» tag either
                    tags.append(f"[공식 점검 {f['finding']}: «{f.get('recommendation')}» 권고와 다르게 — 이유 있음]")
                elif f.get("recommendation") != act:
                    why.append(f"finding {f['finding']} recommends «{f.get('recommendation')}», item does «{act}» — "
                               f"follow it, or write the reason in «deviation»")
                else:
                    tags.append(f"[공식 점검 {f['finding']}]")
                    if act in ("고침", "합침") and common.norm(it.get("new", "")) != common.norm(f.get("replacement", "") or "\0"):
                        tags.append("[AI 판단: 고친 글]")
        elif t == "official-doc":
            d = docs.get(ev.get("doc", ""))
            if d is None or common.norm(ev.get("quote", "")) not in d or len(common.norm(ev.get("quote", ""))) < 10:
                why.append("official doc: not a fetched doc_sources doc, or the quote is not in it")
            else:
                tags.append(f"[공식 문서 {ev['doc']}]")
        elif t == "user-said":
            m = msgs.get(ev.get("ref", ""))
            q = common.norm(ev.get("quote", ""))
            if not m or m.get("kind") != "human" or m.get("sub") != "said":
                why.append("user-said: no such human message (pastes, templates and injected text do not count)")
            elif len(q) < 6 or q not in common.norm(m["text"]):
                why.append("user-said: the quote is not in that message")
            else:
                tags.append(f"[사용자 발언 {m['ts'][:10]}]")
        elif t == "ai-judgment":
            tags.append("[AI 판단]")
    # the official audit said remove / rewrite at this very place, and the item does something weaker: say why
    rank = {"지움": 3, "고침": 2, "합침": 2, "옮김": 2, "그대로": 0}
    if us and None not in us:
        for f in finds.values():
            if not f.get("atomic") or not f.get("span") or f.get("recommendation") not in ("지움", "고침") or f.get("unit", "").startswith("R"):
                continue
            a1, b1 = f["span"]
            if any(u["file"] == f["file"] and u["lines"][0] <= (b1 or a1) and u["lines"][1] >= a1 for u in us) \
                    and rank.get(act, 1) < rank[f["recommendation"]] and not it.get("deviation"):
                why.append(f"official audit {f['finding']} recommends {f['recommendation']} here, the item does «{act}» — "
                           f"follow it, or write the reason in «deviation» (shown to the user)")
    if it.get("deviation"):
        tags.append("[공식 점검과 다르게: 이유 있음]")
    marks = common.patterns().get("scope_marks", [])
    if it.get("mark") and act == "고침" and not any(m in (it.get("new") or "") for m in marks):
        why.append(f"the scope mark {marks[0] if marks else ''} was removed from «new» — keep it (it is not a new rule, only approved "
                   f"on its own), or take «mark» off and give the inheritance finding another fate")
    if it.get("question") and act == "그대로":
        why.append("a question item carries its recommended change (approve = do it, «보류» = leave it as it is) — "
                   "put the recommendation in the item instead of «그대로»")
    if it.get("dropped_flips"):
        tags.append("[따로 승인: 부정·범위어 바뀜]")
    if act == "더함" and not any(t.startswith("[사용자 발언") for t in tags):
        why.append("a new rule needs a dated user-said source")
    if act in ("옮김", "합침") and not it.get("dest"):
        why.append("move/merge without a destination")
    return why, tags


def plain(s):
    """Text without markdown emphasis, code ticks and quote marks — auditors quote the words, not the markup."""
    return common.norm(re.sub(r"[*`\"“”‘’']", "", s or ""))


def quote_matches(q, text):
    """An auditor's «quote» matches the place when its fragments (split at … or ...) appear in order, or when most of
    its content words are there (auditors shorten and paraphrase). Location is checked separately; this guards against
    a quote that belongs to some other line."""
    t = plain(text)
    frags = [x for x in (plain(f) for f in re.split(r"…|\.\.\.", q)) if len(x) >= 3]
    pos, ok = 0, bool(frags)
    for f in frags:
        k = t.find(f, pos)
        if k < 0:
            ok = False
            break
        pos = k + len(f)
    if ok:
        return True
    qt = content_terms(plain(q))
    return bool(qt) and len(qt & content_terms(t)) >= 0.6 * len(qt)


def snapdir_of(snapman):
    return snapman.get("__dir__", "")


def load_ctx(run, items_path):
    units = {u["uid"]: u for u in jl(os.path.join(run, "units-src.jsonl"))}
    finds = {f["finding"]: f for f in jl(os.path.join(run, "audit", "findings.jsonl"))}
    msgs = {m["id"]: m for m in jl(os.path.join(run, "mirror", "messages.jsonl"))}
    docs = {}
    di = os.path.join(run, "docs", "index.json")
    if os.path.exists(di):
        for k in json.load(open(di)):
            docs[k] = common.norm(open(os.path.join(run, "docs", f"{k}.txt"), encoding="utf-8").read())
    sm = os.path.join(run, "snap.json")
    snapman = json.load(open(sm)) if os.path.exists(sm) else {}
    snapman["__dir__"] = os.path.join(run, "snap")
    return units, finds, msgs, docs, snapman, jl(items_path)


def check(a):
    units, finds, msgs, docs, snapman, items = load_ctx(a.run, a.items)
    bad = 0
    with open(os.path.join(a.run, "items-checked.jsonl"), "w", encoding="utf-8") as fh:
        for it in items:
            why, tags = check_item(it, units, finds, msgs, docs, snapman)
            it = dict(it, tags=tags, held=why)
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
            if why:
                bad += 1
                print(f"held {it.get('id')}: " + " / ".join(why))
    print(f"item check: {bad} held of {len(items)}")
    return 1 if bad else 0


# ---------------------------------------------------------------------------- fill
def fill(a):
    pat = common.patterns()
    src = {}
    for u in jl(os.path.join(a.run, "units-src.jsonl")):
        src.setdefault(u["file"], []).append(u)
    by_id = {u["uid"]: u for us in src.values() for u in us}
    items, notes = jl(a.items), []
    for it in items:
        if not it.get("units") and it.get("file") and it.get("action") != "더함":
            us = src.get(it["file"], [])
            if it.get("lines"):
                a1, b1 = it["lines"][0], it["lines"][-1]
                us = [u for u in us if u["lines"][0] <= b1 and u["lines"][1] >= a1]
            elif it.get("action") not in ("지움", "옮김", "합침"):
                us = []  # a partial rewrite must say which lines
            it["units"] = [u["uid"] for u in us]
            if not it.get("lines") and it.get("action") in ("지움", "옮김", "합침"):
                it["whole"] = True  # the ids are for the ledger; the item still means the whole file
            if not us:
                notes.append(f"{it.get('id')}: no fragments at {it['file']} {it.get('lines', '')}")
        us = [by_id[x] for x in it.get("units", []) if x in by_id]
        if it.get("action") == "지움" and us and not it.get("whole"):  # always, whatever filled the item before
            # deleting a line that holds a ban / limit / «all» is shown and approved on its own (whole-file deletes are not)
            it["dropped_flips"] = sorted(set().union(*(flips(common.norm(u["text"]), pat["flip_classes"]) for u in us)))
            it["filled"] = "flips"
        if us and not it.get("now"):
            it["now"] = "\n".join(u["text"] for u in us)
        if it.get("action") in ("고침", "합침") and us and (not it.get("fate") or it.get("filled") == "fate"):
            owned = it.get("filled") == "fate"  # fill wrote these cells before: they follow the current «new», not the old one
            dest_file = it.setdefault("dest", us[0]["file"])
            p = os.path.join(a.after, dest_file)
            frags = fragments(open(p, encoding="utf-8", errors="replace").read()) if os.path.exists(p) else []
            dsent = [common.norm(x) for kind, _, _, txt in frags for x in sentences(kind, txt) if x.strip()]
            before_txt = common.norm(" ".join(u["text"] for u in src.get(dest_file, [])))
            own = [common.norm(x) for kind, _, _, txt in fragments(it["new"]) for x in sentences(kind, txt)] if it.get("new") else []
            fresh = [x for x in dsent if x in own] or [x for x in dsent if x not in before_txt] or dsent
            fate, lost_all, flips_all = [], set(), set()
            for u in us:
                for snt in u["sentences"]:
                    t = common.norm(snt["text"])
                    same = next((x for x in dsent if t and t in x), None)
                    if same:
                        fate.append({"sid": snt["sid"], "dest_quote": t})
                        flips_all |= flips(t, pat["flip_classes"]) ^ flips(same, pat["flip_classes"])  # e.g. a scope mark added
                        continue
                    terms = content_terms(t)
                    best = max(fresh, key=lambda x: len(terms & content_terms(x)), default=None)
                    one_to_one = len(own) == 1 and sum(len(u2["sentences"]) for u2 in us) == 1 and own[0] in dsent
                    if one_to_one:  # one sentence rewritten as one sentence: that is where it went (lost words are listed)
                        best = own[0]
                    elif best is None or not terms or len(terms & content_terms(best)) < 0.5 * len(terms):
                        fate.append({"sid": snt["sid"], "dropped": True})
                        flips_all |= flips(t, pat["flip_classes"])  # a dropped ban / limit is a meaning change too
                        continue
                    fate.append({"sid": snt["sid"], "dest_quote": best})
                    lost_all |= {x for x in terms if x not in best}
                    flips_all |= flips(t, pat["flip_classes"]) ^ flips(best, pat["flip_classes"])
            it["fate"] = fate
            if owned:
                it["dropped_terms"] = sorted(lost_all)
                if flips_all:
                    it["dropped_flips"] = sorted(flips_all)
                else:
                    it.pop("dropped_flips", None)
            else:
                it.setdefault("dropped_terms", sorted(lost_all))
                if flips_all:
                    it["dropped_flips"] = sorted(set(it.get("dropped_flips", [])) | flips_all)
            it["filled"] = "fate"
    with open(a.items, "w", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    for n in notes:
        print("fill: " + n)
    print(f"filled {len(items)} items" + (f"; {len(notes)} could not be placed" if notes else ""))
    return 1 if notes else 0


# ---------------------------------------------------------------------------- approve
def ids_of(spec, known):
    out = []
    for tok in re.split(r"[\s,]+", spec.strip()):
        if not tok:
            continue
        if tok in known:  # an exact id like «P90-2» is never read as a range
            out.append(tok)
            continue
        m = re.fullmatch(r"([A-Z]+)(\d+)-(?:[A-Z]+)?(\d+)", tok)
        if m:
            w = len(m.group(2))
            out += [f"{m.group(1)}{n:0{w}d}" for n in range(int(m.group(2)), int(m.group(3)) + 1)]
        else:
            out.append(tok)
    unknown = [x for x in out if x not in known]
    if unknown:
        raise ValueError(f"unknown ids {unknown}")
    return out


def reply_in_transcripts(reply, harness_path):
    import messages  # same folder
    loc = common.harness(harness_path)
    rows, stats = [], {"lines": 0, "bad_json": 0, "other": 0, "unknown": __import__("collections").Counter(),
                       "unknown_ignorable": __import__("collections").Counter()}
    for f in sorted(glob.glob(common.expand(loc["transcripts_glob"])), key=os.path.getmtime)[-50:]:
        try:
            messages.PARSERS[loc["transcript_format"]](f, loc, rows, stats)
        except messages.Stop:
            continue
    for r in sorted(rows, key=lambda r: r.get("ts", ""), reverse=True):  # the newest message with these words
        # "auto" = a non-interactive run (claude -p): the person running it typed that turn
        if r["kind"] in ("human", "auto") and r["text"].strip() == reply.strip():
            return r
    return None


def approve(a):
    items = jl(a.items)
    ids = [i["id"] for i in items]
    adds = {i["id"] for i in items if i.get("action") == "더함"}
    # rewrites that drop or add a negation / «only» / «all» are never covered by «전부 승인»
    sep = {i["id"] for i in items if i.get("dropped_flips") or i.get("separate_approval")}
    reply = open(a.reply_file, encoding="utf-8").read()
    TAG = re.compile(r"\s*#([0-9a-f]{6})\b")
    status = {}
    try:
        for line in reply.splitlines():
            line = TAG.sub("", line).strip()  # «전부 승인 #a1b2c3»: the tag is not part of the grammar
            if re.fullmatch(r"전부 승인|approve all", line):
                for i in ids:
                    if i not in adds and i not in sep:
                        status.setdefault(i, "approve")
                continue
            m = re.match(r"^(더함 승인|따로 승인|승인|보류|거절|approve adds|approve separately|approve|hold|reject)\s*:\s*(.*)$", line)
            if not m:
                continue
            verb = {"더함 승인": "approve-add", "approve adds": "approve-add", "따로 승인": "approve-sep", "approve separately": "approve-sep",
                    "승인": "approve", "approve": "approve",
                    "보류": "hold", "hold": "hold", "거절": "reject", "reject": "reject"}[m.group(1)]
            for i in ids_of(m.group(2), set(ids)):
                if verb == "approve" and i in adds:
                    raise ValueError(f"{i} adds a rule: approve it with «더함 승인:»")
                if verb == "approve" and i in sep:
                    raise ValueError(f"{i} changes a negation or scope: approve it with «따로 승인:» after reading its lines")
                if verb == "approve-add" and i not in adds:
                    raise ValueError(f"{i} is not an addition")
                if verb == "approve-sep" and i not in sep:
                    raise ValueError(f"{i} does not need a separate approval")
                if i in status and status[i] != "approve":
                    raise ValueError(f"{i} given twice")
                status[i] = "approve" if verb in ("approve-add", "approve-sep") else verb
    except ValueError as e:
        print(f"ambiguous reply: {e}")
        return 5
    missing = [i for i in ids if i not in status]
    if missing:
        print(f"ambiguous reply: no decision for {missing} (additions and negation/scope changes are never covered by «전부 승인»)")
        return 5
    items_sha = common.sha256_file(a.items)
    ok_p = os.path.join(a.run, "check.ok")
    if not os.path.exists(ok_p) or json.load(open(ok_p)).get("items_sha256") != items_sha:
        print("refused: the checks have not passed for these exact items (RUN/check.ok) — run the checks, show that proposal, then ask")
        return 5
    if not a.harness:  # no transcript to tell answers apart: the answer names the checked items by their tag
        tags = TAG.findall(reply)
        if items_sha[:6] not in tags:
            print(f"refused: without the conversation record, the answer must carry the tag of the items it approves: "
                  f"#{items_sha[:6]} (e.g. «전부 승인 #{items_sha[:6]}») — an answer for other items has another tag")
            return 5
    src = reply_in_transcripts(reply, a.harness) if a.harness else None
    answer = (src["id"] if src else None) or "text:" + common.sha256_bytes(reply.strip().encode())
    log_p = os.path.join(a.run, "approvals-log.jsonl")
    log = jl(log_p)
    if any(e["answer"] == answer and e["items_sha256"] != items_sha for e in log):
        # an answer approves the items it was given to; changed items need a new answer (a new message, even with the same words)
        print("refused: this answer already approved other items — show what changed and ask again "
              "(the same answer cannot approve different items)")
        return 5
    st = common.load_state(a.run)
    out = {"items_sha256": items_sha, "status": status, "reply_sha256": common.sha256_bytes(reply.encode()), "answer": answer,
           "reply_message": src["id"] if src else None, "reply_checked": bool(src), "scope_at_approval": st.get("scope")}
    if a.harness and not src:
        print("the reply text is not a human message in the transcripts — not recorded")
        return 5
    json.dump(out, open(os.path.join(a.run, "approvals.json"), "w"), ensure_ascii=False, indent=1)
    with open(log_p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"answer": answer, "items_sha256": items_sha}) + "\n")
    print(f"approved {sum(v == 'approve' for v in status.values())}, held {sum(v == 'hold' for v in status.values())}, "
          f"rejected {sum(v == 'reject' for v in status.values())}; scope={st.get('scope')}"
          + ("" if st.get("may_apply") else " — partial: nothing will be applied"))
    return 0


# ---------------------------------------------------------------------------- coverage
def content_terms(s):
    terms = set()
    for w in re.findall(r"`[^`]+`|[A-Za-z][\w-]+|\d+|[가-힣]{2,}", s):
        terms.add(w if w.startswith("`") or not re.match(r"[가-힣]", w) else w[:2])
    return terms


def flips(s, classes):
    """Which meaning classes (negation / only / all) the sentence carries. «금지» → «~하지 않는다» keeps «negation»."""
    out = set()
    for name, words in classes.items():
        for w in words:
            if w.startswith("re:"):  # a pattern, for forms a plain word cannot tell apart («하지 마라» vs «만든다»)
                hit = re.search(w[3:], s)
            else:
                hit = re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", s, re.I) if re.match(r"[A-Za-z]", w) else w in s
            if hit:
                out.add(name)
                break
    return out


def sentence_of(text, quote):
    for s in re.split(r"(?<=[.!?。;])\s+|(?<=다\.)\s*", common.norm(text)):
        if common.norm(quote) in s:
            return s
    return None


def coverage(a):
    pat = common.patterns()
    items = jl(a.items)
    if a.approvals:
        ap = json.load(open(a.approvals))
        if ap["items_sha256"] != common.sha256_file(a.items):
            print("approvals.json does not match these items (items changed after approval)")
            return 1
        items = [i for i in items if ap["status"].get(i["id"]) == "approve"]
    before = {u["uid"]: u for u in build_units(a.before)}
    after_units = build_units(a.after)
    after_files = {}
    for u in after_units:
        after_files.setdefault(u["file"], []).append(u)
    after_text = {f: open(os.path.join(a.after, f), encoding="utf-8", errors="replace").read() for f in after_files}
    after_ids = {u["uid"] for u in after_units}
    claimed = {}
    for it in items:
        for u in it.get("units", []):
            claimed[u] = it
    problems = []
    for uid, u in before.items():
        if uid in after_ids:
            continue
        it = claimed.get(uid)
        if not it or it.get("action") == "그대로":
            problems.append(f"missing  {u['file']}:{u['lines'][0]} «{common.norm(u['text'])[:70]}» changed without an approved item")
            continue
        act = it["action"]
        if u["kind"] == "code" and act in ("고침", "합침"):
            problems.append(f"code     {uid}: code blocks are kept, moved verbatim or deleted — not rewritten")
        if act == "옮김":
            if common.norm(u["text"]) not in common.norm(after_text.get(it.get("dest", ""), "")):
                problems.append(f"not moved {it['id']}: «{common.norm(u['text'])[:50]}» is not in {it.get('dest')}")
        if act in ("고침", "합침"):
            fate = {f["sid"]: f for f in it.get("fate", [])}
            dropped_terms = set(it.get("dropped_terms", []))
            dest = after_text.get(it.get("dest") or u["file"], "")
            for s in u["sentences"]:
                f = fate.get(s["sid"])
                if not f:
                    problems.append(f"no fate  {it['id']}: sentence «{s['text'][:50]}» has no dest_quote or dropped")
                    continue
                if f.get("dropped"):
                    lost_m = flips(s["text"], pat["flip_classes"]) - set(it.get("dropped_flips", []))
                    if lost_m and it.get("kind") != "index-repair":  # index lines of gone files: index-fix marks its own
                        problems.append(f"dropped  {it['id']}: «{s['text'][:40]}» carries {sorted(lost_m)} — list it in dropped_flips "
                                        f"(approved on its own) or keep the sentence")
                    continue
                q = f.get("dest_quote", "")
                sent = sentence_of(dest, q) if q else None
                if not sent:
                    problems.append(f"bad quote {it['id']}: dest_quote «{q[:40]}» is not inside one sentence of {it.get('dest') or u['file']}")
                    continue
                lost = {t for t in content_terms(s["text"]) if t not in q} - dropped_terms
                if lost:
                    problems.append(f"lost     {it['id']}: «{s['text'][:40]}» loses {sorted(lost)[:6]} (list them in dropped_terms or keep them)")
                fa, fb = flips(s["text"], pat["flip_classes"]), flips(q, pat["flip_classes"])
                if (fa ^ fb) - set(it.get("dropped_flips", [])):  # listed ones are shown to the user and approved
                    problems.append(f"flipped  {it['id']}: negation/scope words differ {sorted(fa ^ fb)} between «{s['text'][:30]}» and «{q[:30]}»")
    quotes = {}
    for it in items:
        for f in it.get("fate", []):
            q = f.get("dest_quote")
            if q and sentence_of(after_text.get(it.get("dest") or "", ""), q):  # an invalid quote covers nothing
                quotes.setdefault(it.get("dest"), []).append(common.norm(q))
        if it.get("action") == "더함" and it.get("new"):
            quotes.setdefault(it.get("dest") or (it.get("units") or [""])[0].split("#")[0], []).append(common.norm(it["new"]))
        if it.get("action") == "옮김":
            for uid in it.get("units", []):
                if uid in before:
                    quotes.setdefault(it.get("dest"), []).append(common.norm(before[uid]["text"]))
    allowed = sorted(pat["connectives"], key=len, reverse=True)
    before_files = {u["file"] for u in before.values()}
    for f, us in after_files.items():
        for u in us:
            if u["uid"] in before:
                continue
            rest = common.norm(u["text"])
            for q in sorted(quotes.get(f, []) + [common.norm(x["text"]) for x in before.values() if x["file"] == f], key=len, reverse=True):
                if q and q in rest:
                    rest = rest.replace(q, " ")
            for mark in pat.get("scope_marks", []):  # fixed marks the rubric prescribes; fill makes them a separate approval
                rest = rest.replace(common.norm(mark), " ")
            rest = re.sub(r"^#+|^[-*+]|\d+\.|[\s\W_]", " ", rest)
            for c in allowed:
                rest = re.sub(r"(?<![\w가-힣])" + re.escape(c) + r"(?![\w가-힣])", " ", rest)
            if rest.strip():
                problems.append(f"unsourced {f}:{u['lines'][0]} new text «{rest.strip()[:60]}» — make it a 더함 item or remove it")
        if f not in before_files and not any(it.get("dest") == f for it in items):
            problems.append(f"new file {f}: not the destination of any approved item")
    for p in problems:
        print(p)
    print(f"coverage: {len(problems)} problems, {len(items)} items")
    return 1 if problems else 0


def render(a):
    print("| item | action | from | where it went | sources |\n|---|---|---|---|---|")
    for it in jl(a.items):
        dest = it.get("dest") or "(same file)"
        if it.get("action") == "지움":
            dest = "deleted"
        dropped = [f["sid"] for f in it.get("fate", []) if f.get("dropped")]
        extra = (f"; dropped sentences {len(dropped)}" if dropped else "") + (f"; dropped words {it['dropped_terms']}" if it.get("dropped_terms") else "") \
            + (f"; **negation/scope words removed {it['dropped_flips']}**" if it.get("dropped_flips") else "")
        print(f"| {it['id']} | {it['action']} | {', '.join(it.get('units', [])) or '-'} | {dest}{extra} | {' '.join(it.get('tags', []))} |")
    return 0


def proposal(a):
    units = {u["uid"]: u for u in jl(os.path.join(a.run, "units-src.jsonl"))}
    finds = {f["finding"]: f for f in jl(os.path.join(a.run, "audit", "findings.jsonl"))}
    items = jl(a.items)
    order = ["지움", "고침", "옮김", "합침", "그대로", "더함"]
    held = [i for i in items if i.get("held")]
    ok = sorted((i for i in items if not i.get("held")), key=lambda i: (order.index(i["action"]) if i.get("action") in order else 9, i["id"]))
    cut = lambda t, n=300: (re.sub(r"\s+", " ", t or "").strip()[:n] + ("…" if len(re.sub(r"\s+", " ", t or "").strip()) > n else ""))
    out = [f"# 제안 — 항목 {len(items)}개 (보류 {len(held)})", ""]
    qp = os.path.join(a.run, "questions.md")
    if os.path.exists(qp):  # questions the checks left for gate 2 (e.g. merging topic files so the index fits)
        out += ["## 관문 ②에서 먼저 물을 것", "", open(qp, encoding="utf-8").read().strip(), ""]
    head = None
    for it in ok + held:
        sect = "보류" if it.get("held") else ("새로 더하는 줄 (하나씩 따로 승인)" if it.get("action") == "더함" else it.get("action"))
        if sect != head:
            out += ["", f"## {sect}", ""]
            head = sect
            if sect == "지움":  # whole-file deletes are approved with the rest, but the ones holding a ban / limit are shown first
                pat = common.patterns()["flip_classes"]
                flagged = []
                for x in ok:
                    if x.get("action") != "지움" or not (x.get("whole") or (x.get("file") and not x.get("lines"))):
                        continue
                    lines = [u for u in (units[v] for v in x.get("units", []) if v in units) if flips(common.norm(u["text"]), pat)]
                    if lines:
                        flagged.append((x, lines))
                if flagged:
                    out += [f"**금지·범위어가 든 줄이 있는 통째 지움 {len(flagged)}개** — 파일째 지우면 이 줄들도 사라진다:", ""]
                    for x, lines in flagged:
                        out.append(f"- [{x['id']}] {x['file']}: " + " / ".join(f"«{cut(u['text'], 120)}» ({u['lines'][0]}줄)" for u in lines[:3])
                                   + (f" 외 {len(lines) - 3}줄" if len(lines) > 3 else ""))
                    out.append("")
        us = [units[u] for u in it.get("units", []) if u in units]
        where = ", ".join(sorted({f"{u['file']}:{u['lines'][0]}" for u in us})) or it.get("dest") or "-"
        quotes = [cut(finds[e["finding"]]["claim"], 200) for e in it.get("evidence") or [] if e.get("finding") in finds]
        out += [f"**[{it['id']}] {it.get('action')}**" + (" · " + " ".join(it.get("tags", [])) if it.get("tags") else ""),
                f"1. 지금 적힌 말: {where} «{cut(it.get('now'))}»",
                f"2. 그래서 생기는 일: {cut(it.get('effect'), 400)}",
                "3. 근거: " + (" ".join(it.get("tags", [])) or "-") + ("".join(f" — 지적 원문: «{q}»" for q in quotes[:2])),
                f"4. 처리: {it.get('action')}" + (f" → «{cut(it.get('new'))}»" if it.get("new") else "")
                + (f" (옮길 곳 {it['dest']})" if it.get("action") in ("옮김", "합침") and it.get("dest") else "")
                + (f" · **따로 승인: 부정·범위어 {it['dropped_flips']}**" if it.get("dropped_flips") else ""),
                ("   보류 이유: " + "; ".join(it["held"])) if it.get("held") else "",
                ("   질문: " + it["question"]) if it.get("question") else "",
                ("   공식 점검과 다르게 한 이유: " + it["deviation"]) if it.get("deviation") else "", ""]
    open(a.out, "w", encoding="utf-8").write("\n".join(l for l in out if l is not None) + "\n")
    print(f"proposal: {len(ok)} items, {len(held)} held -> {a.out}")
    return 0


INDEX_LINE = re.compile(r"^\s*[-*] \[[^\]]+\]\(([^)#\s]+)\)\s*(?:[—-]\s*(.*))?$")


def index_files(root):
    return sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs if f == "MEMORY.md")


def index_plan(a):
    lim = json.load(open(a.limits, encoding="utf-8"))["values"]
    max_l, max_b = int(lim["memory_index_max_lines"]), int(lim["memory_index_max_bytes"])
    for rel in index_files(a.root):
        text = open(os.path.join(a.root, rel), encoding="utf-8").read()
        lines = text.splitlines()
        b = len(text.encode("utf-8"))
        tl, tb = int(max_l * a.target), int(max_b * a.target)
        print(f"{rel}: {len(lines)} lines / {b} bytes — target ≤ {tl} lines, ≤ {tb} bytes ({int(a.target * 100)}% of the limit)")
        if len(lines) <= tl and b <= tb:
            print("  already inside the target")
            continue
        d = os.path.dirname(os.path.join(a.root, rel))
        entries = []
        for i, ln in enumerate(lines, 1):
            m = INDEX_LINE.match(ln)
            if m:
                entries.append((i, ln, m.group(1), m.group(2) or ""))
        gone = [e for e in entries if not os.path.exists(os.path.join(d, e[2]))]
        fixed = b - sum(len((e[1] + "\n").encode()) for e in entries)
        keep = [e for e in entries if e not in gone]
        # one description cap for every kept line so the file fits the target bytes
        budget = tb - fixed - sum(len((e[1][: len(e[1]) - len(e[3])] + "\n").encode()) for e in keep)
        cap = max(0, budget // max(1, len(keep)))
        over = [e for e in keep if len(e[3].encode()) > cap]
        print(f"  index lines {len(entries)} · pointing at missing files {len(gone)} (delete) · description cap ≈ {cap} bytes "
              f"(~{cap // 3} Korean chars) · lines to rewrite {len(over)}")
        for e in sorted(over, key=lambda e: -len(e[3].encode()))[: a.show]:
            print(f"    {rel}:{e[0]} ({len(e[3].encode())} bytes) {e[3][:80]}")
        dels = rubric_deletes(a.run) if a.run else set()
        freed = [e for e in keep if os.path.basename(e[2]) in dels]
        if freed:
            fb = sum(len((e[1] + "\n").encode()) for e in freed)
            rest = [e for e in keep if e not in freed]
            cap2 = max(0, (tb - fixed - sum(len((e[1][: len(e[1]) - len(e[3])] + "\n").encode()) for e in rest)) // max(1, len(rest)))
            print(f"  rubric runners judged {len(freed)} indexed topic files «지움»: dropping their lines frees {fb} bytes; "
                  f"then the description cap ≈ {cap2} bytes (~{cap2 // 3} Korean chars) for {len(rest)} lines")
        if cap < 90:
            print("  shortening alone cannot reach the target: first drop lines of topic files proposed for deletion "
                  "(finished-work state, merged into a cluster), then rewrite the rest")
        print("  rewrite each long description as one short sentence (the topic file keeps the details); never cut mid-sentence")
    return 0


def rubric_deletes(run):
    """Topic files a rubric runner judged 지움 (from its per-file table). Advice for the plan, not a source."""
    out = set()
    for done in glob.glob(os.path.join(run, "audit", "*.done")):
        try:
            d = json.load(open(done))
        except ValueError:
            continue
        if d.get("producer") != "rubric-model" or not common.runner_ok(done)[0]:
            continue
        fi = vi = None
        for ln in out_text(done[:-5] + ".out").splitlines():
            if not ln.startswith("|"):
                fi = vi = None
                continue
            cells = [c.strip(" `") for c in ln.strip().strip("|").split("|")]
            if fi is None:  # header row of this table
                fi = next((k for k, c in enumerate(cells) if c in ("파일", "file")), None)
                vi = next((k for k, c in enumerate(cells) if c in ("판정", "verdict")), None)
                if fi is None or vi is None:
                    fi = vi = -1
                continue
            if fi < 0 or re.match(r"^[\s:-]+$", cells[0]) or len(cells) <= max(fi, vi):
                continue
            if cells[vi] == "지움":
                name = os.path.basename(cells[fi])
                out.add(name if name.endswith(".md") else name + ".md")
    return out


def index_fix(a):
    lim_doc = None
    lp = os.path.join(a.run, "limits.json")
    if os.path.exists(lp):
        lim_doc = next((s for s in json.load(open(lp)).get("sources", []) if s.get("type") == "official-doc"), None)
    pat = common.patterns()
    before = build_units(a.before)
    out, n = [], 0
    for rel in index_files(a.before):
        after_p = os.path.join(a.after, rel)
        if not os.path.exists(after_p):
            continue
        new_lines = {}
        for ln in open(after_p, encoding="utf-8").read().splitlines():
            m = INDEX_LINE.match(ln)
            if m:
                new_lines[m.group(1)] = ln
        after_text = open(after_p, encoding="utf-8").read()
        groups = {"plain": ([], [], set()), "check": ([], [], set())}  # units, fate, dropped terms
        changed = []
        for u in before:
            if u["file"] != rel or u["kind"] != "item":
                continue
            m = INDEX_LINE.match(u["text"].splitlines()[0])
            if not m or common.norm(u["text"]) in common.norm(after_text):
                continue
            new = new_lines.get(m.group(1))
            fate, dropped, lost = [], set(), set()
            for snt in u["sentences"]:
                if new is None:
                    fate.append({"sid": snt["sid"], "dropped": True})
                    continue
                q = next((x for x in re.split(r"(?<=[.!?。;])\s+|(?<=다\.)\s*", common.norm(new)) if x.strip()), common.norm(new))
                fate.append({"sid": snt["sid"], "dest_quote": q})
                dropped |= {t for t in content_terms(snt["text"]) if t not in q}
                lost |= flips(snt["text"], pat["flip_classes"]) ^ flips(q, pat["flip_classes"])
            if new is None and os.path.exists(os.path.join(a.after, os.path.dirname(rel), m.group(1))):
                lost.add("orphaned")  # the line leaves the index but its topic file stays: nothing will ever offer it
            g = groups["check" if lost else "plain"]
            g[0].append(u["uid"]); g[1].extend(fate); g[2].update(dropped)
            if lost:
                changed.append({"uid": u["uid"], "classes": sorted(lost), "old": common.norm(u["text"])[:200], "new": common.norm(new or "")[:200]})
        ev = [{"type": "ai-judgment", "note": "shortened index lines (the topic files keep the details)"}]
        if lim_doc:
            ev.insert(0, {"type": "official-doc", "doc": lim_doc.get("doc"), "quote": lim_doc.get("quote")})
        for key, (units, fate, dropped) in groups.items():
            if not units:
                continue
            n += 1
            it = {"id": a.id if n == 1 else f"{a.id}-{n}", "action": "고침", "kind": "index-repair", "units": units, "dest": rel,
                  "now": before[[u["uid"] for u in before].index(units[0])]["text"].splitlines()[0],
                  "effect": "the index is over the load limit: lines past it are never read at session start",
                  "evidence": ev, "fate": fate, "dropped_terms": sorted(dropped), "dropped_flips": []}
            if key == "check":
                # a negation / «only» / «all» left (or entered) these lines: approved separately, line by line in the proposal
                it["dropped_flips"] = sorted({c for x in changed for c in x["classes"]})
                it["separate_approval"] = True
                it["meaning_changes"] = changed
                it["effect"] += "; in these lines a negation or scope word changed — check each one before approving"
            out.append(it)
    with open(a.out, "w", encoding="utf-8") as fh:
        for it in out:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    print(f"{len(out)} index repair items -> {a.out}" + "".join(
        f"\n  {i['id']}: {len(i['units'])} lines, {len(i['dropped_terms'])} dropped words"
        + (f", negation/scope changed in {len(i['meaning_changes'])} lines {i['dropped_flips']} — separate approval («따로 승인: {i['id']}»)"
           if i.get("separate_approval") else "") for i in out))
    return 0


def rubric_rows(path):
    """Per-file verdict rows of a rubric runner's tables (header with 파일 and 판정 columns)."""
    rows, fi, vi = [], None, None
    for ln in out_text(path).splitlines():
        if not ln.startswith("|"):
            fi = vi = None
            continue
        cells = [c.strip(" `") for c in ln.strip().strip("|").split("|")]
        if fi is None:
            fi = next((k for k, c in enumerate(cells) if c in ("파일", "file")), -1)
            vi = next((k for k, c in enumerate(cells) if c in ("판정", "verdict")), -1)
            continue
        if fi < 0 or vi < 0 or re.match(r"^[\s:-]+$", cells[0]) or len(cells) <= max(fi, vi):
            continue
        m = re.match(r"[\w.-]+", os.path.basename(cells[fi]))  # drop marks after the name («x ⚠»)
        if not m:
            continue
        name = m.group(0)
        rows.append({"file": name if name.endswith(".md") else name + ".md", "verdict": cells[vi], "row": ln.strip()[:200]})
    return rows


NP_WHY = {"keep", "outside", "tool"}
NP_DEFER = re.compile(r"다음\s*(회차|판|번|단계|기회|에)|나중|추후|후속|이번\s*회차|우선\s*순위|급한|급하지|분량|양이\s*많|"
                      r"묶어서|한꺼번에|범위를\s*좁|next\s*(round|run|time)|\blater\b|priorit|too\s*many", re.I)
NP_ASK = re.compile(r"사용자\s*(확인|에게|판단|결정)|확인\s*(후|받|하고)|물어|뜻이\s*(갈|약|바뀔|달라)|사람이\s*정|ask\s*the\s*user", re.I)
KEEP_SAID = re.compile(r"정상|문제\s*(없|가\s*없)|그대로|유지|허용|괜찮|이상\s*없|(?<![지고바])둡니다|(?<![지고바])둔다|남겨\s*둡|"
                       r"적용하지\s*않(았|습|는)|대상이\s*아니|\bkeep\b|\bok\b|\bfine\b|\bno\s*(issue|problem|change)", re.I)


def np_refusal(e, kind, run, finding=None, place=None):
    """Why a «not proposed» line is not a real block (None when it is). kind: finding | file | lint."""
    why, reason, where = e.get("why"), e.get("reason") or "", (e.get("where") or "").strip()
    if NP_ASK.search(reason) or why == "ask":
        return "a meaning only a person can settle is asked at gate 2 (make the item, put the question with a recommendation), not deferred"
    if NP_DEFER.search(reason):
        return "priority, volume or «next round» is not a reason to leave a finding out — make an item"
    if why not in NP_WHY:
        return f"why must be keep, outside or tool (got {why!r}) — anything else becomes an item"
    if why == "keep":
        if kind != "finding":
            return "keep is only for a finding the audit itself said to leave; to keep a line by your own judgment, propose a «그대로» item"
        if not (finding and (finding.get("recommendation") == "그대로" or
                             (finding.get("recommendation") not in ("고침", "지움", "옮김", "합침") and KEEP_SAID.search(finding.get("claim", ""))))):
            return "keep, but the finding itself does not say the line is fine — propose a «그대로» item if you judge so"
    if why in ("outside", "tool") and not where:
        return f"why={why} needs «where» (the place outside the copy, or the tool that owns the block)"
    if why == "outside":
        rel = where.split(":")[0]
        rel = rel[2:] if rel.startswith("./") else rel
        if rel.startswith("config/") or (rel and os.path.exists(os.path.join(run, "snap", rel))):
            return f"«{where}» is inside the audited copy — that is not outside"
        own = place or (finding or {}).get("file")
        if own and os.path.exists(os.path.join(run, "snap", own)):
            return (f"the place to fix ({own}) is inside the copy — fix it there (e.g. generalize the line) and keep where the "
                    f"rest belongs as a note; «outside» is only for a place to fix that is itself outside")
    return None


def account(a):
    items = jl(a.items)
    checked = {i["id"]: i for i in jl(os.path.join(a.run, "items-checked.jsonl"))}
    notp = jl(a.not_proposed) if a.not_proposed and os.path.exists(a.not_proposed) else []
    units = {u["uid"]: u for u in jl(os.path.join(a.run, "units-src.jsonl"))}
    units_cfg = json.load(open(os.path.join(a.run, "units.json"))) if os.path.exists(os.path.join(a.run, "units.json")) else []
    reaudit_ids = {u["id"] for u in units_cfg if u.get("reaudit_of")}
    runner_unit = {}
    for done in glob.glob(os.path.join(a.run, "audit", "*.done")):
        try:
            runner_unit[os.path.basename(done)[:-5]] = json.load(open(done)).get("unit")
        except ValueError:
            pass
    def in_scope(runner):
        u = runner_unit.get(runner, runner)
        return a.scope == "all" or (u in reaudit_ids) == (a.scope == "reaudit")
    ev_ref = {}
    for it in items:
        for ev in it.get("evidence") or []:
            if ev.get("finding"):
                ev_ref.setdefault(ev["finding"], []).append(it["id"])
    by_place = []  # (file, first line, last line, item id)
    for it in items:
        for uid in it.get("units", []):
            u = units.get(uid)
            if u:
                by_place.append((u["file"], u["lines"][0], u["lines"][1], it["id"]))
    def items_at(file, a1=None, b1=None):
        return sorted({i for f, s, e, i in by_place if f == file and (a1 is None or (s <= (b1 or a1) and e >= a1))})
    def items_in_basename(name):
        return sorted({i for f, s, e, i in by_place if os.path.basename(f) == name})
    whole_ids = {it["id"] for it in items if it.get("whole") or (it.get("file") and not it.get("lines") and it.get("action") in ("지움", "옮김", "합침"))}
    np_find = {x["finding"]: x for x in notp if x.get("finding")}
    np_file = {x["file"]: x for x in notp if x.get("file")}
    np_lint = [(x["lint"], x) for x in notp if x.get("lint")]
    rows, missing, refused = [], 0, {}
    needs_body = []  # every gap runner's «본문 필요» rows, saved once after all of them

    def not_proposed(e, kind, key, finding=None, place=None):
        """(fate, is_missing) for a «not proposed» line: a real block, or refused and counted missing."""
        why = np_refusal(e, kind, a.run, finding, place)
        if why:
            refused[key] = why
            return "**빠짐** — 미룬 이유 거절: " + why, True
        return f"제안 안 함 — [{e['why']}{': ' + e['where'] if e.get('where') else ''}] " + (e.get("reason") or ""), False

    def fate_of(ids):
        held = [i for i in ids if checked.get(i, {}).get("held")]
        ok = [i for i in ids if i not in held]
        parts = []
        if ok:
            parts.append("제안 " + " ".join(ok))
        if held:
            parts.append("보류 " + " ".join(f"{i}({'; '.join(checked[i]['held'])[:80]})" for i in held))
        return " · ".join(parts)

    for f in jl(os.path.join(a.run, "audit", "findings.jsonl")):
        if not in_scope(f["unit"]):
            continue
        summary = f.get("section_kind") != "finding"
        if summary and (f.get("recommendation") not in ("지움", "고침", "옮김", "합침") or not LOC.search(f.get("claim", ""))):
            continue  # summary prose with no change asked for at a named file (its rows are findings elsewhere)
        what = re.sub(r"\s+", " ", f["claim"])[:110]
        # by place only when the finding names a line; a whole-file finding needs an item that cites it
        placed = (f.get("atomic") or summary) and f.get("span")
        ids = ev_ref.get(f["finding"], []) + (items_at(f["file"], *f["span"]) if placed else [])
        ids = sorted(set(ids))
        if ids:
            fate = fate_of(ids)
        elif f["finding"] in np_find:
            fate, miss = not_proposed(np_find[f["finding"]], "finding", f["finding"], f)
            missing += miss
        elif f.get("atomic") and f.get("recommendation") == "그대로":
            fate = "제안 안 함 — 공식 점검이 «그대로»(알림만) 권고"
        else:
            fate, missing = "**빠짐**", missing + 1
        rows.append((f["finding"], "공식 점검(요약 절)" if summary else ("공식 점검" if f.get("atomic") else "공식 점검(위치 여럿)"), what, fate))
    for done in sorted(glob.glob(os.path.join(a.run, "audit", "*.done"))):
        name = os.path.basename(done)[:-5]
        try:
            prod = json.load(open(done)).get("producer")
        except ValueError:
            continue
        if prod != "rubric-model" or not in_scope(name) or not common.runner_ok(done)[0]:
            continue
        import draft as _draft
        al_p = os.path.join(a.run, "aliases.json")
        aliases = json.load(open(al_p)) if os.path.exists(al_p) else {}
        snap_rels = set(json.load(open(os.path.join(a.run, "snap.json")))) if os.path.exists(os.path.join(a.run, "snap.json")) else set()
        for r in _draft.gap_rows(done[:-5] + ".out", aliases):
            if r["verdict"] == "판정" or (r["verdict"] == "그대로" and not re.search(r"본문\s*(이\s*)?(필요|확인)", r.get("raw", ""))):
                continue
            if r["verdict"] == "그대로":  # the check saw only the head and could not judge: listed, and reported as unread
                needs_body.append(r["file"])
                rows.append((f"{name}:{r['file']}", "기준표 «판정 못 함»", r.get("raw", "")[:110],
                             "판정 못 함 — 본문을 넘기지 않았다(앞부분만). 보고의 «안 읽은 것»에 들어간다"))
                continue
            if r["file"] in snap_rels:
                f_ = r["file"]
            else:  # a shortened path: only when exactly one file of the copy ends with it
                tail = [x for x in snap_rels if x.endswith("/" + r["file"])]
                f_ = tail[0] if len(tail) == 1 else None
            r["file"] = f_ or r["file"]
            r["row"] = r.get("raw", "")
            # the exact file (and line): a row about one repo's CLAUDE.md is not handled by another file of that name.
            # A row with no line: only a whole-file item, or (a one-rule memory file) any item in that file.
            small = f_ and "/memory/" in f_ and not f_.endswith("MEMORY.md")
            ids = (items_at(f_, r["line"], r["line"]) if r["line"] else (items_at(f_) if small else [])) if f_ else []
            ids = sorted(set(ids) | {i for f2, s2, e2, i in by_place if f_ and f2 == f_ and i in whole_ids})
            if ids:
                fate = fate_of(ids)
            elif r["file"] in np_file or os.path.basename(r["file"]) in np_file:
                fate, miss = not_proposed(np_file.get(r["file"]) or np_file[os.path.basename(r["file"])], "file", f"{name}:{r['file']}",
                                          place=f_)
                missing += miss
            else:
                fate, missing = "**빠짐**", missing + 1
            rows.append((f"{name}:{r['file']}", f"기준표 «{r['verdict']}»", r["row"][:110], fate))
            continue

    judged = {r[0].split(":", 1)[1] for r in rows if r[0].startswith("U2b:") and "판정 못 함" not in r[1]}
    needs_body = [f for f in needs_body if f not in judged]  # the second pass, with the whole body, judged these
    if needs_body or judged:
        st = common.load_state(a.run)
        st.setdefault("unread", {})["needs_body"] = sorted(set(needs_body))
        common.save_state(a.run, st)
    lp = os.path.join(a.run, "lint-before.json")
    if os.path.exists(lp) and a.scope != "reaudit":
        lint = json.load(open(lp))
        # pressure words in files every session reads are findings too (the rubric's «압박·위임 문구»)
        for w in lint.get("warnings", []):
            m = re.match(r"^((?:config/CLAUDE\.md|config/agents/[^:]+|repo/[^:]+/(?:CLAUDE|AGENTS)\.md)):(\d+): pressure word «(.+)»", w)
            if not m:
                continue
            ids = items_at(m.group(1), int(m.group(2)), int(m.group(2)))
            np_ = next((x for pre, x in np_lint if w.startswith(pre)), None)
            if ids:
                fate = fate_of(ids)
            elif np_:
                fate, miss = not_proposed(np_, "lint", w[:110])
                missing += miss
            else:
                fate, missing = "**빠짐**", missing + 1
            rows.append(("lint", "기계 검사(압박 문구)", w[:110], fate))
        for e in lint.get("errors", []):
            m = re.match(r"^([^:]+):(\d+)?:?", e)
            file, line = (m.group(1), int(m.group(2)) if m and m.group(2) else None) if m else (None, None)
            ids = items_at(file, line, line) if file else []
            if not ids and file and "index" in e:
                ids = [i["id"] for i in items if i.get("kind") == "index-repair" and i.get("dest") == file]
            np_ = next((x for pre, x in np_lint if e.startswith(pre)), None)
            if ids:
                fate = fate_of(ids)
            elif np_:
                fate, miss = not_proposed(np_, "lint", e[:110])
                missing += miss
            else:
                fate, missing = "**빠짐**", missing + 1
            rows.append(("lint", "기계 검사", e[:110], fate))
    md = ["| 지적 | 출처 | 무엇 | 행방 |", "|---|---|---|---|"] + [f"| {r[0]} | {r[1]} | {r[2].replace('|', '/')} | {r[3]} |" for r in rows]
    out = a.out or os.path.join(a.run, "accounting.md")
    open(out, "w", encoding="utf-8").write("\n".join(md) + "\n")
    print(f"findings accounted: {len(rows) - missing}/{len(rows)}; missing {missing} -> {out}")
    for r in rows:
        if r[3].startswith("**빠짐**"):
            key = r[0] if r[0] != "lint" else r[2]
            print(f"  missing {r[0]} {r[1]}: {r[2][:90]}" + (f"\n    refused not-proposed: {refused[key]}" if key in refused else ""))
    return 1 if missing else 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    f = s.add_parser("findings"); f.add_argument("--run", required=True)
    u = s.add_parser("units"); u.add_argument("--root", required=True); u.add_argument("--out", required=True)
    c = s.add_parser("check"); c.add_argument("--run", required=True); c.add_argument("--items", required=True)
    ap = s.add_parser("approve"); ap.add_argument("--run", required=True); ap.add_argument("--items", required=True)
    ap.add_argument("--reply-file", required=True); ap.add_argument("--harness")
    v = s.add_parser("coverage"); v.add_argument("--run", required=True); v.add_argument("--items", required=True)
    v.add_argument("--before", required=True); v.add_argument("--after", required=True); v.add_argument("--approvals")
    r = s.add_parser("render"); r.add_argument("--run", required=True); r.add_argument("--items", required=True)
    ip = s.add_parser("index-plan"); ip.add_argument("--root", required=True); ip.add_argument("--limits", required=True)
    ip.add_argument("--target", type=float, default=0.8); ip.add_argument("--show", type=int, default=10); ip.add_argument("--run")
    ix = s.add_parser("index-fix"); ix.add_argument("--run", required=True); ix.add_argument("--before", required=True)
    ix.add_argument("--after", required=True); ix.add_argument("--out", required=True); ix.add_argument("--id", default="P90")
    pr = s.add_parser("proposal"); pr.add_argument("--run", required=True); pr.add_argument("--items", required=True); pr.add_argument("--out", required=True)
    fl = s.add_parser("fill"); fl.add_argument("--run", required=True); fl.add_argument("--items", required=True); fl.add_argument("--after", required=True)
    ac = s.add_parser("account"); ac.add_argument("--run", required=True); ac.add_argument("--items", required=True)
    ac.add_argument("--not-proposed"); ac.add_argument("--scope", choices=["base", "reaudit", "all"], default="base"); ac.add_argument("--out")
    a = p.parse_args()
    return {"proposal": proposal, "fill": fill, "account": account, "index-plan": index_plan, "index-fix": index_fix, "findings": findings, "units": units_cmd, "check": check, "approve": approve, "coverage": coverage, "render": render}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
