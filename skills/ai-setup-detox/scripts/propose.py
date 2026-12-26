#!/usr/bin/env python3
"""The proposal: items the conductor wrote (RUN/items.json) → a draft built from the frozen copy → one page for a person.

  build --run RUN      check every change, build RUN/draft, lint it against the frozen copy, write RUN/proposal.md
                       and RUN/proposal.json (the hash of the items it shows — apply refuses any other items)

items.json is a list; each item:
  {"title": "...", "why": "...", "effect": "what actually happens once fixed", "tag": "공식 점검" | "AI 판단",
   "changes": [{"file": "config/CLAUDE.md", "old": "exact text, found once", "new": "replacement ('' removes it)"},
               {"file": "...", "lines": [28, 29], "new": "..."} (lines of the frozen copy; no "new" removes them),
               {"file": "...", "delete": true}, {"file": "...", "append": "text"}, {"file": "config/new.md", "create": "text"}]}
Paths are snap-relative. Index lines (MEMORY.md) that point at a deleted file are dropped automatically.
"""
import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import common  # noqa: E402

TAGS = ("공식 점검", "AI 판단")
INDEX_LINE = re.compile(r"^\s*[-*] \[[^\]]+\]\(([^)#\s]+)\)")
BAN = ("negation", "only")  # «하지 마라» and «…에만»: lines a person should see go before approving


def load(run):
    return json.load(open(os.path.join(run, "items.json"), encoding="utf-8"))


def ban_lines(text):
    cls = common.patterns()["flip_classes"]
    return [ln for ln in text.splitlines() if ln.strip() and set(BAN) & common.flips(ln, cls)]


def build(run, indexes=None):
    """Apply the chosen items (all by default) to the frozen copy's text. Returns texts {rel: str | None (deleted)},
    created, auto (index lines dropped), bans {i: [(file, line or None (added), after)]}, errors [str]."""
    snap = json.load(open(os.path.join(run, "snap.json"), encoding="utf-8"))
    items = load(run)
    texts, created, errors, bans = {}, set(), [], {}
    get = lambda rel: texts[rel] if rel in texts else open(os.path.join(run, "snap", rel), encoding="utf-8", errors="replace").read()
    for i, it in enumerate(items):
        if indexes is not None and i not in indexes:
            continue
        n = i + 1
        for k in ("title", "why", "effect"):
            if not str(it.get(k) or "").strip():
                errors.append(f"item {n}: «{k}» is empty")
        if it.get("tag") not in TAGS:
            errors.append(f"item {n}: tag must be one of {TAGS}")
        if not it.get("changes"):
            errors.append(f"item {n}: no changes")
        for c in it.get("changes") or []:
            rel = c.get("file", "")
            if "create" in c:
                if rel in snap or rel in created or not rel.startswith(("config/", "repo/")) or ".." in rel.split("/"):
                    errors.append(f"item {n}: cannot create {rel} (exists, or outside the copy)")
                    continue
                texts[rel] = c["create"]
                created.add(rel)
                bans.setdefault(i, []).extend((rel, None, ln) for ln in ban_lines(c["create"]))
                continue
            if rel not in snap and rel not in created:
                errors.append(f"item {n}: {rel} is not in the frozen copy")
                continue
            if rel in snap and not (snap[rel].get("editable") and snap[rel].get("owner") == "user"):
                errors.append(f"item {n}: {rel} is not editable (someone else's file, or a link out)")
                continue
            if texts.get(rel, "") is None:
                errors.append(f"item {n}: {rel} was already deleted by an earlier item")
                continue
            now = get(rel)
            if c.get("delete"):
                kind = re.search(r"^\s*type:\s*(\w+)", now.split("\n---", 1)[0], re.M) if now.startswith("---") else None
                hit = [] if kind and kind.group(1) in ("project", "reference") else ban_lines(now)  # a status note holds no rules
                if hit:
                    bans.setdefault(i, []).extend((rel, ln, None) for ln in hit)
                texts[rel] = None
            elif "append" in c:
                bans.setdefault(i, []).extend((rel, None, ln) for ln in ban_lines(c["append"]))
                texts[rel] = now.rstrip("\n") + "\n\n" + c["append"].strip("\n") + "\n"
            elif "lines" in c or ("old" in c and "new" in c):
                old, new = c.get("old"), c.get("new", "")
                if "lines" in c:  # lines of the frozen copy (1-based, inclusive) stand for their exact text
                    src = open(os.path.join(run, "snap", rel), encoding="utf-8", errors="replace").read().splitlines() if rel in snap else []
                    ln_ = c["lines"] if isinstance(c["lines"], list) else [c["lines"]]
                    if len(ln_) not in (1, 2) or not all(isinstance(x, int) for x in ln_):
                        errors.append(f"item {n}: lines must be [a] or [a, b]")
                        continue
                    a_, b_ = ln_[0], ln_[-1]
                    if not (1 <= a_ <= b_ <= len(src)):
                        errors.append(f"item {n}: lines {c['lines']} are not in {rel}")
                        continue
                    old = c["shown_old"] = "\n".join(src[a_ - 1:b_])
                k = now.count(old) if old else 0
                if k != 1:
                    errors.append(f"item {n}: «{old[:60]}» is found {k} times in {rel} (must be exactly once)")
                    continue
                if new == "" and (old + "\n") in now and now.count(old + "\n") == 1:
                    old += "\n"  # a removed line takes its line break with it
                kept = {common.norm(x) for x in new.splitlines()}
                hit = [ln for ln in ban_lines(old) if common.norm(ln) not in kept]
                if hit:
                    bans.setdefault(i, []).extend((rel, ln, new.strip() or None) for ln in hit)
                was = {common.norm(x) for x in old.splitlines()}
                bans.setdefault(i, []).extend((rel, None, ln) for ln in ban_lines(new) if common.norm(ln) not in was)
                texts[rel] = now.replace(old, new, 1)
            else:
                errors.append(f"item {n}: a change needs old+new, lines(+new), delete, append or create")
    bans = {i: b for i, b in bans.items() if b}
    auto = []
    gone = {rel for rel, t in texts.items() if t is None}
    for rel in sorted(snap) + sorted(created):  # index lines that point at a deleted file go with it
        if os.path.basename(rel) != "MEMORY.md" or texts.get(rel, "") is None or \
                (rel in snap and not (snap[rel].get("editable") and snap[rel].get("owner") == "user")):
            continue  # someone else's index is not ours to edit (the dangling line shows up as a broken link)
        d = os.path.dirname(rel)
        lines = get(rel).splitlines(keepends=True)
        keep = []
        for ln in lines:
            m = INDEX_LINE.match(ln)
            if m and os.path.normpath(os.path.join(d, m.group(1))) in gone:
                auto.append((rel, ln.rstrip("\n")))
                continue
            keep.append(ln)
        if len(keep) != len(lines):
            texts[rel] = "".join(keep)
    return {"texts": texts, "created": sorted(created), "auto": auto, "bans": bans, "errors": errors, "items": items}


def materialize(run, res, out):
    """The frozen copy with the built changes, at out (replaced)."""
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(os.path.join(run, "snap"), out, symlinks=True)
    for rel, t in res["texts"].items():
        p = os.path.join(out, rel)
        if t is None:
            if os.path.exists(p):
                os.remove(p)
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8").write(t)
    return out


def lint_new(run, tree, out_json):
    """Errors the tree has that the frozen copy did not, and the broken links left. Errors are compared as a multiset with
    only the line position masked (lines move when others are cut); an index that leaves more lines unread is new too."""
    lim = os.path.join(run, "limits.json")
    args = [sys.executable, os.path.join(HERE, "lint.py"), "check", "--root", tree, "--baseline", os.path.join(run, "snap"),
            "--limits", lim, "--json", out_json, "--max-warnings", "0"]
    if os.path.exists(os.path.join(run, "contexts.json")):
        args += ["--contexts", os.path.join(run, "contexts.json")]
    if os.path.exists(out_json):
        os.remove(out_json)  # never read an earlier run's result
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode not in (0, 1) or not os.path.exists(out_json):
        raise RuntimeError("the machine check did not finish: " + (p.stdout + p.stderr).strip()[-400:])
    after = json.load(open(out_json, encoding="utf-8"))
    before_p = os.path.join(run, "lint-before.json")
    bj = json.load(open(before_p, encoding="utf-8")) if os.path.exists(before_p) else {"errors": [], "stats": {}}
    size = re.compile(r"index over the limit|index uses")

    def key(e):
        e = re.sub(r"^([^:]+):\d+:", r"\1:", e)
        return re.sub(r"\d+", "#", e) if size.search(e) else e
    old = collections.Counter(key(e) for e in bj["errors"])
    new = []
    for e in after["errors"]:
        if old[key(e)] > 0:
            old[key(e)] -= 1
        else:
            new.append(e)
    b, a = bj["stats"].get("unloaded_index_lines", 0), after["stats"]["unloaded_index_lines"]
    if a > b:
        new.append(f"memory index: lines never read went up {b} → {a}")
    return new, after["stats"]["broken_links"]


def short(s, n=300):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n] + "…"


def what(c):
    f = c["file"]
    if c.get("delete"):
        return f"{f} — 파일 지움"
    if "create" in c:
        return f"{f} — 새 파일: «{short(c['create'])}»"
    if "append" in c:
        return f"{f} — 끝에 더함: «{short(c['append'])}»"
    return f"{f} — «{short(c.get('shown_old', c.get('old')))}» → " + (f"«{short(c.get('new'))}»" if c.get("new") else "지움")


def page(run, items, res, new_errors, broken):
    order = sorted(range(len(items)), key=lambda i: (i not in res["bans"], i))
    num = {i: k + 1 for k, i in enumerate(order)}
    out = [f"# 제안서 — 항목 {len(items)}개", "",
           f"고친 뒤 기계 검사: 새 오류 {len(new_errors)}개 · 끊긴 링크 {broken}개",
           "", "승인은 셋 중 하나로 답한다: «전부» · 번호(예: 1, 3, 5) · «안 함». 승인하기 전에는 설정 파일을 건드리지 않는다.", ""]
    out += [f"- 새 오류: {e}" for e in new_errors[:20]]
    banned = [i for i in order if i in res["bans"]]

    def item(i):
        it = items[i]
        lines = [f"### {num[i]}. {it['title']} [{it['tag']}]", ""]
        lines += [f"- 무엇: {what(c)}" for c in it["changes"]]
        seen = {}
        for f, ln, after in res["bans"].get(i, []):
            seen[f] = seen.get(f, 0) + 1
            if seen[f] > 3:
                continue
            if ln is None:
                lines.append(f"- 더하는 금지 줄: {f} «{short(after, 200)}»")
            else:
                lines.append(f"- 금지 줄: {f} «{short(ln, 200)}» → " + (f"«{short(after, 200)}»" if after else "지움"))
        lines += [f"- 금지 줄: {f} 외 {k - 3}줄" for f, k in seen.items() if k > 3]
        lines += [f"- 왜: {it['why']}", f"- 고치면: {it['effect']}", ""]
        return lines
    if banned:
        out += ["", f"## 먼저 보세요 — «하지 마라»·«…만» 같은 금지 줄을 지우거나 바꾸거나 더하는 항목 {len(banned)}개", ""]
        for i in banned:
            out += item(i)
    out += ["", "## 항목" if not banned else "## 나머지 항목", ""]
    for i in order:
        if i not in res["bans"]:
            out += item(i)
    if res["auto"]:
        out += ["## 따라서 고쳐지는 것", "", f"- 지운 파일을 가리키던 목차 줄 {len(res['auto'])}개가 같이 빠진다."]
    st = common.load_state(run)
    unread = st.get("unread") or {}
    if unread:
        out += ["", f"모델이 본문을 다 읽지 않은 메모리: 앞부분·설명 줄만 {len(unread.get('partly', []))}개 · 안 넘긴 것 "
                f"{len(unread.get('none', []))}개(신호 없음 — 기계 검사만). 목록: RUN/triage.json"]
    return "\n".join(out) + "\n", order


def build_cmd(a):
    run = a.run
    res = build(run)
    items = res["items"]
    if res["errors"]:
        print(f"not built — fix items.json ({len(res['errors'])}):\n  " + "\n  ".join(res["errors"][:40]))
        return 2
    tree = materialize(run, res, os.path.join(run, "draft"))
    try:
        new_errors, broken = lint_new(run, tree, os.path.join(run, "lint-draft.json"))
    except RuntimeError as e:
        print(f"not built — {e}")
        return 2
    md, order = page(run, items, res, new_errors, broken)
    open(os.path.join(run, "proposal.md"), "w", encoding="utf-8").write(md)
    json.dump({"items_sha256": common.sha256_file(os.path.join(run, "items.json")), "order": order,
               "new_errors": len(new_errors), "broken_links": broken}, open(os.path.join(run, "proposal.json"), "w"), indent=1)
    print(f"proposal: {len(items)} items ({len(res['bans'])} change a ban line — on top), index lines dropped with their files "
          f"{len(res['auto'])}; after the fix: new errors {len(new_errors)}, broken links {broken}")
    for e in new_errors[:12]:
        print("  new error: " + e[:220])
    print(f"read: {os.path.join(run, 'proposal.md')}")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    b = s.add_parser("build"); b.add_argument("--run", required=True)
    a = p.parse_args()
    a.run = os.path.abspath(a.run)
    return build_cmd(a)


if __name__ == "__main__":
    sys.exit(main())
