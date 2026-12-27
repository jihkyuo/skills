#!/usr/bin/env python3
"""Machine checks over a frozen copy (RUN/snap) or a draft (RUN/draft). Paths are snap-relative.

  check   --root DIR --limits L.json [--contexts C.json] [--baseline SNAPDIR] [--json OUT] [--max-warnings N]
  compare BEFORE.json AFTER.json

errors:   memory index over the limit (lines never read) or over 80% of it · broken [[links]] / (links.md) / @imports
          · names of deleted files left as plain text (needs --baseline) · new cut shapes: empty brackets, a sentence
          starting with a particle, an orphaned «How to apply:», a numbered list that skips (needs --baseline) · working phrases · empty or heading-like
          description · index line cut with an ellipsis
warnings: topic file missing from the index · pressure words · finished-work signals · index line that may end mid-sentence
candidates (for the model to judge): opposite pairs inside one context · capability mismatch in agent contexts
          · main-session rules inherited by agents · skill-vs-skill pairs (potential unless used together)
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

TERMINAL = tuple(".。!?)」»』…다음함요됨임")
INDEX_DESC = re.compile(r"^\s*[-*] \[[^\]]+\]\(([^)#\s]+)\)\s*(?:[—-]\s*(.*))?$")


flips = common.flips
LABEL = re.compile(r"^\s*(?:[-*]\s+)?\**\s*(How to apply|Why)\s*:\s*\**\s*(.*)$", re.I)


def fragments(text):
    """Shapes that cut or moved text leaves behind: (line, message). Compared against the frozen copy, so only new ones count."""
    out, fence, last_label, nums = [], False, None, {}
    for i, ln in enumerate(text.splitlines(), 1):
        if ln.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        if not ln.strip() or ln.lstrip().startswith("#"):
            last_label, nums = None, {}
            continue
        bare = re.sub(r"`[^`]*`", "", ln)
        if re.search(r"\(\s*\)|（\s*）", bare):
            out.append((i, "empty brackets — a link was cut out; keep its words or move the whole sentence"))
        m = re.search(r"(?:[.!?。]\s*|^\s*(?:[-*]\s+)?)(의|와|과|를|을|로|에서)\s", bare)
        if m:
            out.append((i, f"a sentence starts with «{m.group(1)}» — a link was cut out of it"))
        lab = LABEL.match(ln)
        if lab and not lab.group(2).strip(" *"):
            out.append((i, f"«{lab.group(1)}:» with no text after it"))
        elif lab and last_label == lab.group(1).lower():
            out.append((i, f"«{lab.group(1)}:» right after another one — the rule it belongs to is missing"))
        last_label = lab.group(1).lower() if lab else None
        n = re.match(r"^(\s*)(\d+)\.\s", ln)
        if n:
            ind, k = len(n.group(1)), int(n.group(2))
            if k != 1 and ind in nums and k != nums[ind] + 1:
                out.append((i, f"numbered list jumps {nums[ind]} → {k} — renumber it"))
            nums[ind] = k
    return out


def md_files(root):
    out = []
    for d, _, fs in os.walk(root):
        out += [os.path.join(d, f) for f in fs if f.endswith(".md")]
    return sorted(out)


def frontmatter(text):
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    if end < 0:
        return None
    return {m.group(1): m.group(2).strip().strip("\"'") for m in re.finditer(r"^([A-Za-z_-]+):\s*(.*)$", text[4:end], re.M)}


def check(a):
    lim = json.load(open(a.limits, encoding="utf-8"))
    if lim.get("checked_on") != datetime.date.today().isoformat():
        print("limits.json was not made today: re-check the official doc (docs.py) or use docs.py limits --fallback", file=sys.stderr)
        return 2
    v = lim["values"]
    max_lines, max_bytes = int(v["memory_index_max_lines"]), int(v["memory_index_max_bytes"])
    pat = common.patterns()
    working = [re.compile(p, re.M) for p in pat["working"]]
    pressure = re.compile("|".join(pat["pressure"]))
    stale = [re.compile(p) for p in pat["stale"]]
    root = os.path.abspath(a.root)
    files = md_files(root)
    rel = lambda p: os.path.relpath(p, root)
    texts = {rel(f): open(f, encoding="utf-8", errors="replace").read() for f in files}
    errors, warnings = [], []
    stats = {"md_files": len(files), "memory_files": sum("/memory/" in r for r in texts), "total_bytes": 0,
             "unloaded_index_lines": 0, "broken_links": 0, "orphan_topic_files": 0, "dead_names": 0,
             "limits_unverified": bool(lim.get("unverified"))}
    deleted = set()
    if a.baseline:
        base = {os.path.relpath(f, a.baseline) for f in md_files(a.baseline)}
        deleted = {os.path.basename(r)[:-3] for r in base - set(texts)}
    if a.baseline:  # a rewritten index line must keep its meaning: not a cut, and no lost ban / limit / «all»
        for r, text in texts.items():
            bp = os.path.join(a.baseline, r)
            if os.path.basename(r) != "MEMORY.md" or not os.path.exists(bp):
                continue
            old = {m.group(1): m.group(2).strip() for m in (INDEX_DESC.match(l) for l in open(bp, encoding="utf-8")) if m and m.group(2)}
            for i, ln in enumerate(text.splitlines(), 1):
                m = INDEX_DESC.match(ln)
                if not m or not m.group(2) or m.group(1) not in old or common.norm(old[m.group(1)]) == common.norm(m.group(2)):
                    continue
                was, now = common.norm(old[m.group(1)]), common.norm(m.group(2))
                if len(now) < len(was) and was.startswith(now.rstrip(" .…")):
                    errors.append(f"{r}:{i}: index description cut short («{now[-30:]}» is the start of the old one) — rewrite the whole meaning")
                lost = flips(was, pat["flip_classes"]) - flips(now, pat["flip_classes"])
                if lost:
                    errors.append(f"{r}:{i}: index description lost {sorted(lost)} («{was[:60]}» → «{now[:60]}») — keep the ban, limit or scope")
    if a.baseline:  # broken shapes count only where the draft has more of them than the frozen copy
        for r, text in texts.items():
            bp = os.path.join(a.baseline, r)
            base = collections.Counter(msg for _, msg in fragments(open(bp, encoding="utf-8", errors="replace").read())) \
                if os.path.exists(bp) else collections.Counter()
            for i, msg in fragments(text):
                if base[msg] > 0:
                    base[msg] -= 1
                else:
                    errors.append(f"{r}:{i}: {msg}")
    for r, text in texts.items():
        lines = text.splitlines()
        stats["total_bytes"] += len(text.encode("utf-8"))
        d = os.path.dirname(os.path.join(root, r))
        if os.path.basename(r) == "MEMORY.md":
            b, cut = 0, None
            for i, ln in enumerate(lines, 1):
                b += len((ln + "\n").encode("utf-8"))
                if i > max_lines or b > max_bytes:
                    cut = i
                    break
            total_b = len(text.encode("utf-8"))
            if cut:
                n = len(lines) - cut + 1
                stats["unloaded_index_lines"] += n
                errors.append(f"{r}:{cut}: index over the limit ({max_lines} lines / {max_bytes} bytes) — {n} lines from here are never read")
            elif len(lines) > 0.8 * max_lines or total_b > 0.8 * max_bytes:
                errors.append(f"{r}: index uses {len(lines)}/{max_lines} lines, {total_b}/{max_bytes} bytes — keep it under 80%")
            listed = set(re.findall(r"\]\(([^)#\s]+\.md)\)", text)) | {m + ".md" for m in re.findall(r"\[\[([^\]|#]+)\]\]", text)}
            for t in sorted(os.listdir(d)):
                if t.endswith(".md") and t != "MEMORY.md" and t not in listed:
                    stats["orphan_topic_files"] += 1
                    warnings.append(f"{os.path.relpath(os.path.join(d, t), root)}: not in MEMORY.md — never offered")
            for i, ln in enumerate(lines, 1):
                m = re.match(r"^\s*[-*] \[[^\]]+\]\([^)]+\)\s*[—-]\s*(.+)$", ln)
                if not m:
                    continue
                desc = m.group(1).strip()
                if desc.endswith(("…", "...")):
                    errors.append(f"{r}:{i}: index description cut short («{desc[-20:]}») — rewrite it shorter, do not truncate")
                elif len(desc) >= 40 and not desc.endswith(TERMINAL):
                    warnings.append(f"{r}:{i}: index description may end mid-sentence («{desc[-20:]}»)")
        for i, ln in enumerate(lines, 1):
            for m in re.findall(r"\[\[([^\]|#]+)\]\]", ln):
                if not os.path.exists(os.path.join(d, m.strip() + ".md")):
                    stats["broken_links"] += 1
                    errors.append(f"{r}:{i}: broken link [[{m}]] — re-point it to where the content went, or delete the line")
            for m in re.findall(r"\]\(([^)#\s]+\.md)\)", ln):
                if not m.startswith(("http", "/", "~")) and not os.path.exists(os.path.normpath(os.path.join(d, m))):
                    stats["broken_links"] += 1
                    errors.append(f"{r}:{i}: broken link ({m})")
            if os.path.basename(r) == "CLAUDE.md":
                mm = re.match(r"^@(\S+)\s*$", ln.strip())
                if mm and not mm.group(1).startswith("~") and not os.path.exists(os.path.normpath(os.path.join(d, mm.group(1)))):
                    stats["broken_links"] += 1
                    errors.append(f"{r}:{i}: import target missing {ln.strip()}")
            for name in deleted:
                if len(name) >= 6 and re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", ln):
                    stats["dead_names"] += 1
                    errors.append(f"{r}:{i}: names a deleted file «{name}» as plain text — re-point the link or delete the line")
            for rx in working:
                m = rx.search(ln)
                if m:
                    errors.append(f"{r}:{i}: working phrase «{m.group(0)}»")
            m = pressure.search(ln)
            if m:
                warnings.append(f"{r}:{i}: pressure word «{m.group(0)}»")
            for rx in stale:
                m = rx.search(ln)
                if m:
                    warnings.append(f"{r}:{i}: finished-work signal «{m.group(0)}»")
                    break
        fm = frontmatter(text)
        if fm is not None and os.path.basename(r) != "MEMORY.md" and ("/memory/" in r or "/agents/" in r or r.endswith("SKILL.md")):
            desc = fm.get("description", "")
            if not desc:
                errors.append(f"{r}:1: empty description")
            elif desc.startswith("#") or any(rx.search(desc) for rx in working):
                errors.append(f"{r}:1: description is a heading or working phrase «{desc[:60]}»")
    cands = conflicts(a, texts, pat) if a.contexts else []
    stats["conflict_candidates"] = len(cands)
    stats["errors"], stats["warnings"] = len(errors), len(warnings)
    for e in errors:
        print("error   " + e)
    for w in warnings[: a.max_warnings]:
        print("warning " + w)
    if len(warnings) > a.max_warnings:
        print(f"warning … {len(warnings) - a.max_warnings} more (all in --json)")
    for c in cands:
        print(f"candidate [{c['context']}] {c['label']}: {c['a'][0]} ↔ {c['b'][0]}" + (f" ({c['note']})" if c.get("note") else ""))
    print(json.dumps(stats, ensure_ascii=False))
    if a.json:
        json.dump({"root": root, "limits": lim, "stats": stats, "errors": errors, "warnings": warnings, "candidates": cands},
                  open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 1 if errors else 0


def hits(texts, files, rx):
    out = []
    for f in files:
        for i, l in enumerate(texts.get(f, "").splitlines(), 1):
            if rx.search(l):
                out.append(f"{f}:{i} {l.strip()[:120]}")
    return out


def conflicts(a, texts, pat):
    ctx = json.load(open(a.contexts, encoding="utf-8"))
    pairs = [(re.compile(x), re.compile(y), label) for x, y, label in pat["conflict_pairs"]]
    out = []
    for c in ctx["contexts"]:
        files = [f for f in c.get("always", []) + c.get("on_demand", []) + c.get("skill_files", []) if f in texts]
        for ra, rb, label in pairs:
            ha, hb = hits(texts, files, ra), hits(texts, files, rb)
            if ha and hb:
                out.append({"context": c["id"], "label": label, "a": ha[:6], "b": hb[:6]})
        if c["kind"] == "agent":
            body = [f for f in c["always"] if "/agents/" in f]
            ask = hits(texts, body, re.compile(r"묻는다|물어본다|ask the user"))
            tools = c.get("tools", "inherit")
            if ask and tools != "inherit" and not re.search(r"AskUser|ask", tools, re.I):
                out.append({"context": c["id"], "label": "agent told to ask but has no way to ask", "a": ask[:3], "b": [f"tools: {tools}"]})
            inh = hits(texts, [f for f in c["always"] if f not in body], re.compile(r"서브에이전트|subagent|/code-review|implementer"))
            if inh:
                out.append({"context": c["id"], "label": "main-session routing/verification rules inherited by an agent",
                            "a": inh[:3], "b": body[:1]})
    # an always-read line that switches a heavy mode on when the person says certain everyday words (quoted phrases)
    trig = re.compile(r"[\"“'«]([^\"”'»]{1,20})[\"”'»].{0,40}(같은|라는|이라는|하면|면\s*자동|시그널|신호).{0,40}(모드|전환|자동으로|켠다|들어간다)")
    seen_t = set()
    for c in ctx["contexts"]:
        for f in c.get("always", []):
            if "/memory/" in f or f in seen_t:
                continue
            seen_t.add(f)
            for i, l in enumerate(texts.get(f, "").splitlines(), 1):
                if trig.search(l):
                    out.append({"context": c["id"], "label": "broad trigger phrase (everyday words switch a mode on)",
                                "a": [f"{f}:{i} {l.strip()[:120]}"], "b": ["the same words occur in ordinary questions"]})
    files_of = {c["id"].split(":", 1)[1]: c.get("skill_files", []) for c in ctx["contexts"] if c["kind"] == "skill"}
    for p in ctx.get("skill_pairs", []):
        fa, fb = files_of.get(p["a"], []), files_of.get(p["b"], [])
        for ra, rb, label in pairs:
            for x, y in ((fa, fb), (fb, fa)):
                ha, hb = hits(texts, x, ra), hits(texts, y, rb)
                if ha and hb:
                    potential = p["evidence"].startswith("none")
                    out.append({"context": f"skills:{p['a']}+{p['b']}", "label": label, "a": ha[:3], "b": hb[:3],
                                "note": "potential only — not a basis for delete/rewrite" if potential else "used together"})
    return out


def compare(a):
    b, c = json.load(open(a.before))["stats"], json.load(open(a.after))["stats"]
    print("| number | before | after |\n|---|---|---|")
    for k in ("md_files", "memory_files", "total_bytes", "unloaded_index_lines", "broken_links", "orphan_topic_files",
              "dead_names", "conflict_candidates", "errors", "warnings"):
        print(f"| {k} | {b.get(k)} | {c.get(k)} |")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    c = s.add_parser("check"); c.add_argument("--root", required=True); c.add_argument("--limits", required=True)
    c.add_argument("--contexts"); c.add_argument("--baseline"); c.add_argument("--json"); c.add_argument("--max-warnings", type=int, default=40)
    k = s.add_parser("compare"); k.add_argument("before"); k.add_argument("after")
    a = p.parse_args()
    return check(a) if a.cmd == "check" else compare(a)


if __name__ == "__main__":
    sys.exit(main())
