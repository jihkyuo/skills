#!/usr/bin/env python3
"""What one session actually reads, settled before anything is judged.

  roots    --harness H.md --run RUN [--messages M.jsonl] [--parent DIR ...] [--copy-mode]
           candidate project checkouts -> RUN/roots.json (every candidate starts undecided = a gap)
  decide   --run RUN [--exclude PATH ...]            include every candidate except the excluded ones (excluded = gap)
  scan     --harness H.md --run RUN [--root DIR]     targets with owner/readable/editable/sensitive -> RUN/inventory.json
  hooks    --harness H.md --run RUN [--observed O.json]   hook definitions (hooks key only) -> RUN/hooks.json
  contexts --harness H.md --run RUN                  bundles per entry point -> RUN/contexts.json
  snap     --run RUN                                 frozen copy of every readable, non-sensitive target -> RUN/snap/
  units    --run RUN [--max-files N] [--max-bytes B] run units over the frozen copy -> RUN/units.json
  reaudit  --run RUN --after DIR                     add re-audit units for changed files only (U1 whole if any of it changed)

Gaps (anything not seen) go to RUN/state.json; scope is "partial" while any gap exists, and partial never applies.
"""
import argparse
import fnmatch
import glob
import json
import os
import re
import shutil
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def jload(p, default=None):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default


def jsave(p, obj):
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def config_root(loc, override=None):
    if override:
        return os.path.realpath(common.expand(override))
    env = os.environ.get(loc.get("config_root_env", ""), "")
    return os.path.realpath(common.expand(env or loc["config_root_default"]))


def encode(path):
    return re.sub(r"[/.]", "-", path)


def has_instructions(d, loc):
    for pat in loc["project_files"]:
        if glob.glob(os.path.join(d, pat), recursive=True):
            return True
    return False


# ---------------------------------------------------------------------------- roots
def roots(a):
    loc = common.harness(a.harness)
    cands = {}

    def add(path, source):
        path = os.path.realpath(common.expand(path))
        cands.setdefault(path, {"path": path, "sources": [], "exists": os.path.isdir(path), "decision": "undecided"})
        if source not in cands[path]["sources"]:
            cands[path]["sources"].append(source)

    gaps = []
    if not a.copy_mode:
        if a.messages and os.path.exists(a.messages):
            for ln in open(a.messages, encoding="utf-8"):
                r = json.loads(ln)
                if r.get("cwd"):
                    add(r["cwd"], "transcripts")
        pl = loc.get("project_list")
        if pl:
            p = common.expand(pl["file"])
            try:
                data = json.load(open(p, encoding="utf-8"))  # only the key below is used; everything else is discarded
                for k in (data.get(pl["key"]) or {}):
                    add(k, "harness project list")
                del data
            except (OSError, ValueError):
                gaps.append({"kind": "roots", "detail": f"project list not readable: {pl['file']}"})
        for parent in a.parent or []:
            base = os.path.realpath(common.expand(parent))
            for d, subdirs, _ in os.walk(base, onerror=lambda e: gaps.append({"kind": "roots", "detail": f"cannot enter {e.filename}"})):
                depth = d[len(base):].count(os.sep)
                subdirs[:] = [s for s in subdirs if not s.startswith(".") and s != "node_modules"] if depth < 4 else []
                if has_instructions(d, loc):
                    add(d, f"under {parent}")
    out = sorted(cands.values(), key=lambda c: c["path"])
    jsave(os.path.join(a.run, "roots.json"), {"copy_mode": a.copy_mode, "candidates": out})
    gaps += [{"kind": "repo", "detail": f"undecided: {c['path']}"} for c in out]
    common.set_gaps(a.run, "roots", gaps)
    print(f"{len(out)} candidates ({'copy mode: targets are only inside ROOT' if a.copy_mode else 'decide each'})")
    for c in out:
        print(f"  {c['path']}  [{', '.join(c['sources'])}]{'' if c['exists'] else '  (missing)'}")
    return 0


def decide(a):
    p = os.path.join(a.run, "roots.json")
    data = jload(p)
    excl = {os.path.realpath(common.expand(x)) for x in a.exclude or []}
    gaps = []
    for c in data["candidates"]:
        c["decision"] = "excluded" if c["path"] in excl else "included"
        if c["decision"] == "excluded":
            gaps.append({"kind": "repo", "detail": f"excluded by the user: {c['path']}"})
        elif not c["exists"]:
            gaps.append({"kind": "repo", "detail": f"included but missing on disk: {c['path']}"})
    jsave(p, data)
    st = common.set_gaps(a.run, "roots", gaps)
    print(f"included {sum(c['decision'] == 'included' for c in data['candidates'])}, excluded {len(excl)}; scope={st['scope']}")
    return 0


# ---------------------------------------------------------------------------- scan
def sensitive(name, pats):
    return any(fnmatch.fnmatch(name, p) for p in pats)


def classify(path, base, rel, kind, owner, loaded, pats, allowed_roots, copy_mode=False):
    """lstat first; never follow a link without re-judging its real target. «Inside» is judged on the real path, so a
    linked folder on the way (not only a linked file) cannot lead out. In copy mode, a real path outside the copy is
    not even read."""
    item = {"path": path, "rel": rel, "kind": kind, "owner": owner, "loaded": loaded, "link": False}
    try:
        st = os.lstat(path)
    except OSError as e:
        return dict(item, readable=False, editable=False, sensitive=False, why=f"lstat: {e.strerror}")
    real = os.path.realpath(path)  # the file or any folder on the way may be a link
    item["link"] = stat.S_ISLNK(st.st_mode) or real != os.path.abspath(path)
    if item["link"]:
        item["real"] = real
    is_sens = sensitive(os.path.basename(path), pats) or sensitive(os.path.basename(real), pats)
    roots = [os.path.realpath(r) for r in allowed_roots]
    inside = any(real == r or real.startswith(r + os.sep) for r in roots)
    if copy_mode and not inside and not is_sens:
        return dict(item, readable=False, editable=False, sensitive=False,
                    why="real path outside the copy (a link on the way) — not read in copy mode")
    if is_sens:
        return dict(item, readable=False, editable=False, sensitive=True, why="secret-shaped name (not opened)")
    if not os.path.isfile(real):
        return dict(item, readable=False, editable=False, sensitive=False, why="not a regular file")
    if not os.access(real, os.R_OK):
        return dict(item, readable=False, editable=False, sensitive=False, why="no read permission")
    data = open(real, "rb").read()
    item.update(readable=True, sensitive=False, editable=owner == "user" and inside and os.access(real, os.W_OK),
                bytes=len(data), lines=data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1),
                sha256=common.sha256_bytes(data))
    if not inside:
        item["why"] = "real path outside the targets (read only)"
    return item


def imports(path):
    out = []
    try:
        for ln in open(path, encoding="utf-8", errors="replace"):
            m = re.match(r"^@(\S+)\s*$", ln.strip())
            if m:
                out.append(m.group(1))
    except OSError:
        pass
    return out


def scan(a):
    loc = common.harness(a.harness)
    pats = common.patterns()["sensitive_names"] + loc.get("never_read", [])
    croot = config_root(loc, a.root)
    roots_data = jload(os.path.join(a.run, "roots.json"), {"candidates": []})
    checkouts = [c["path"] for c in roots_data["candidates"] if c["decision"] == "included" and c["exists"]]
    allowed = [croot] + checkouts
    copy_mode = bool(roots_data.get("copy_mode"))
    linked_roots, blocked = [], []
    if not copy_mode and os.path.isdir(croot):
        # real mode, owner's rule (12-26): a top-level link is followed only when it really points inside a home AI settings
        # folder (harness «home_config_dirs», e.g. ~/.claude) and the person said yes to «it really is here»; any other
        # link is not followed. Copy mode never follows links.
        home = [os.path.realpath(common.expand(x)) for x in loc.get("home_config_dirs", [])]
        cp = os.path.join(a.run, "links-confirmed.json")
        yes = set(jload(cp, [])) if os.path.exists(cp) else set()
        for e in sorted(os.listdir(croot)):
            p = os.path.join(croot, e)
            if not (os.path.islink(p) and os.path.isdir(p)):
                continue
            real = os.path.realpath(p)
            in_home = any(real == h or real.startswith(h + os.sep) for h in home)
            status = ("confirmed" if real in yes else "needs_confirm") if in_home else "refused"
            linked_roots.append({"link": p, "real": real, "status": status})
            if status == "confirmed":
                allowed.append(real)
            else:
                why = (f"link {p} → {real}: 실제 위치는 여기입니다, 맞나요? — confirm before it is followed (steps.py confirm-links)"
                       if status == "needs_confirm" else
                       f"link {p} → {real}: outside the home AI settings folders ({', '.join(home) or 'none named'}) — not followed")
                blocked.append((p, why))
    items, seen_real, not_followed = [], {}, []

    def add(path, base, prefix, kind, owner, loaded):
        rel = prefix + os.path.relpath(path, base)
        stop = next((why for lp, why in blocked if path == lp or path.startswith(lp + os.sep)), None)
        if stop:  # under a link that is not followed: not opened at all
            it = {"path": path, "rel": rel, "kind": kind, "owner": owner, "loaded": loaded, "link": True,
                  "readable": False, "editable": False, "sensitive": False, "why": stop}
            items.append(it)
            return it
        it = classify(path, base, rel, kind, owner, loaded, pats, allowed, copy_mode)
        key = it.get("real", path)
        if key in seen_real:
            seen_real[key].setdefault("also", []).append(rel)
            return seen_real[key]
        seen_real[key] = it
        items.append(it)
        return it

    def add_with_imports(path, base, prefix, kind, owner):
        add(path, base, prefix, kind, owner, "always")
        for imp in imports(path):
            target = common.expand(imp) if imp.startswith("~") else os.path.normpath(os.path.join(os.path.dirname(path), imp))
            real_root = os.path.realpath(croot)
            if copy_mode and not os.path.realpath(target).startswith(real_root + os.sep):
                # copy mode: the copy is the whole world — never open a file outside it (it may be the real settings)
                not_followed.append({"kind": "import", "detail": f"{prefix}{os.path.relpath(path, base)}: @{imp} points outside the copy — "
                                                                  "not followed (copy mode); copy that file into the copy to include it"})
                continue
            b = croot if target.startswith(croot) else os.path.dirname(target)
            add(target, b, prefix if b == base else "imported/", "import", "user", "always")

    for g in loc["global_files"]:
        p = os.path.join(croot, g)
        if os.path.lexists(p):
            add_with_imports(p, croot, "config/", "global", "user")
    for kind, pat in loc["user_globs"].items():
        for p in sorted(glob.glob(os.path.join(croot, pat))):
            add(p, croot, "config/", kind, "user", "on-demand" if kind in ("skill", "memory-topic") else "always")
    for p in sorted(glob.glob(os.path.join(croot, loc["memory_glob"]))):
        add(p, croot, "config/", "memory-index" if os.path.basename(p) == "MEMORY.md" else "memory-topic", "user",
            "always" if os.path.basename(p) == "MEMORY.md" else "on-demand")
    for pat in loc.get("installed_skill_globs", []):
        for p in sorted(glob.glob(os.path.join(croot, pat), recursive=True)):
            add(p, croot, "config/", "installed-skill", "installed", "on-demand")
    for co in checkouts:
        prefix = f"repo/{encode(co)}/"
        for pat in loc["project_files"]:
            for p in sorted(glob.glob(os.path.join(co, pat), recursive=True)):
                if os.path.basename(p) in ("CLAUDE.md", "CLAUDE.local.md"):
                    add_with_imports(p, co, prefix, "project", "user")
                else:
                    add(p, co, prefix, "project", "user", "always" if "/skills/" not in p else "on-demand")
    for s in loc.get("settings_files", []):
        for base in [croot] + checkouts:
            p = os.path.join(base, s)
            if os.path.lexists(p):
                add(p, base, "config/" if base == croot else f"repo/{encode(base)}/", "settings", "user", "always")
    jsave(os.path.join(a.run, "inventory.json"), {"config_root": croot, "checkouts": checkouts, "items": items, "copy_mode": copy_mode, "linked_roots": linked_roots})
    gaps = [{"kind": "unreadable", "detail": f"{it['rel']}: {it['why']}"} for it in items
            if not it["readable"] and not it["sensitive"] and it["kind"] not in ("settings", "installed-skill")] + not_followed \
        + [{"kind": "link", "detail": why} for _, why in blocked]
    st = common.set_gaps(a.run, "scan", gaps)
    by = {}
    for it in items:
        by.setdefault(it["kind"], 0)
        by[it["kind"]] += 1
    print(json.dumps({"items": len(items), "by_kind": by, "sensitive": sum(i["sensitive"] for i in items),
                      "links": sum(i["link"] for i in items), "scope": st["scope"]}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------- hooks
def redact(s, shapes):
    for rx in shapes:
        s = re.sub(rx, "[hidden]", s)
    return s


def static_text(cmd, pats, inside=None):
    m = re.fullmatch(r"\s*(?:echo|printf)\s+(['\"])(.*)\1\s*", cmd, re.S)
    if m:
        return m.group(2)
    m = re.fullmatch(r"\s*cat\s+(['\"]?)([^\s'\";|&]+)\1\s*", cmd)
    if m:
        p = common.expand(m.group(2))
        if inside and not os.path.realpath(p).startswith(os.path.realpath(inside) + os.sep):
            return None  # copy mode: a hook's file outside the copy is not read (reported as a hook not seen)
        if os.path.isfile(p) and not sensitive(os.path.basename(p), pats):
            return open(p, encoding="utf-8", errors="replace").read()
    return None


def hooks(a):
    loc = common.harness(a.harness)
    pats = common.patterns()["sensitive_names"] + loc.get("never_read", [])
    shapes = common.patterns()["secret_shapes"]
    inv = jload(os.path.join(a.run, "inventory.json"))
    observed = jload(a.observed, []) if a.observed else []
    sources = [it["path"] for it in inv["items"] if it["kind"] == "settings"]
    for pat in loc.get("plugin_hook_globs", []):
        sources += glob.glob(os.path.join(inv["config_root"], pat), recursive=True)
    out = []
    for src in sources:
        try:
            data = json.load(open(src, encoding="utf-8"))
            h = data.get("hooks") or {}
            del data  # nothing but the hooks key is kept
        except (OSError, ValueError):
            out.append({"source": src, "status": "unreadable"})
            continue
        for event, groups in h.items():
            for g in groups or []:
                for hk in g.get("hooks", []):
                    cmd = hk.get("command", "")
                    text = static_text(cmd, pats, inv["config_root"] if inv.get("copy_mode") else None)
                    seen = [o for o in observed if o.get("event") == event]
                    out.append({"source": src, "event": event, "matcher": g.get("matcher", ""), "command": redact(cmd, shapes),
                                "status": "static" if text is not None else ("observed" if seen else "unseen"),
                                "text": text if text is not None else None,
                                "samples": [{"cwd": o["cwd"], "branch": o["branch"], "text": o["text"]} for o in seen[:5]]})
    jsave(os.path.join(a.run, "hooks.json"), out)
    c = {}
    for o in out:
        c[o.get("status")] = c.get(o.get("status"), 0) + 1
    print(json.dumps(c))
    return 0


# ---------------------------------------------------------------------------- contexts
def skill_invocations(loc):
    pairs = set()
    for f in glob.glob(common.expand(loc["transcripts_glob"])):
        used = set()
        try:
            for ln in open(f, encoding="utf-8", errors="replace"):
                if '"Skill"' not in ln:
                    continue
                d = json.loads(ln)
                for b in (d.get("message") or {}).get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Skill":
                        used.add(str((b.get("input") or {}).get("skill", "")).split(":")[-1])
        except (OSError, ValueError):
            continue
        for x in used:
            for y in used:
                if x < y:
                    pairs.add((x, y))
    return pairs


def contexts(a):
    loc = common.harness(a.harness)
    inv = jload(os.path.join(a.run, "inventory.json"))
    hk = jload(os.path.join(a.run, "hooks.json"), [])
    items = [it for it in inv["items"] if it["readable"]]
    by_rel = {it["rel"]: it for it in items}
    glob_always = [it["rel"] for it in items if it["rel"].startswith(("config/", "imported/")) and it["loaded"] == "always"
                   and it["kind"] in ("global", "import", "memory-index")]
    hook_texts = [{"event": h["event"], "status": h["status"], "text": h["text"] or (h["samples"][0]["text"] if h.get("samples") else None)}
                  for h in hk if h.get("status") in ("static", "observed")]
    ctx, gaps = [], []
    sessions = [{"id": "session@config", "always": glob_always, "on_demand": [it["rel"] for it in items if it["kind"] == "memory-topic"]}]
    for co in inv["checkouts"]:
        pre = f"repo/{encode(co)}/"
        mem = f"config/{loc['memory_dir_for_checkout'].replace('{encoded}', encode(co))}"
        sessions.append({"id": f"session@{co}", "always": glob_always + [r for r in by_rel if r.startswith(pre) and by_rel[r]["loaded"] == "always"]
                         + [r for r in by_rel if r.startswith(mem) and r.endswith("MEMORY.md")],
                         "on_demand": [r for r in by_rel if r.startswith(mem) and not r.endswith("MEMORY.md")]})
    for s in sessions:
        ctx.append(dict(s, kind="session", hooks=hook_texts))
    skill_names = {}
    for it in items:
        if it["kind"] in ("skill", "installed-skill") or (it["kind"] == "project" and it["rel"].endswith("SKILL.md")):
            skill_names[os.path.basename(os.path.dirname(it["path"]))] = it
    for it in items:
        if it["kind"] == "agent":
            body = open(it["path"], encoding="utf-8", errors="replace").read()
            tools = re.search(r"^tools:\s*(.*)$", body, re.M)
            ctx.append({"id": f"agent:{os.path.basename(it['path'])[:-3]}", "kind": "agent", "always": glob_always + [it["rel"]],
                        "tools": tools.group(1).strip() if tools else "inherit"})
    for name, it in skill_names.items():
        body = open(it["path"], encoding="utf-8", errors="replace").read()
        loaded, todo, dynamic = [it["rel"]], [it["path"]], False
        while todo:
            cur = todo.pop()
            text = open(cur, encoding="utf-8", errors="replace").read()
            for ref in re.findall(r"(?<![\w/])((?:references|scripts|assets)/[\w./<>{}$-]+\.md)", text):
                if re.search(r"[<>{}$]", ref):
                    dynamic = True
                    continue
                p = os.path.join(os.path.dirname(it["path"]), ref)
                rel = it["rel"].rsplit("/", 1)[0] + "/" + ref
                if os.path.isfile(p) and rel not in loaded:
                    loaded.append(rel)
                    todo.append(p)
        named = sorted(n for n in skill_names if n != name and re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", body))
        if dynamic:
            gaps.append({"kind": "skill-load", "detail": f"{name}: reference path built at run time"})
        ctx.append({"id": f"skill:{name}", "kind": "skill", "owner": it["owner"], "always": glob_always, "skill_files": loaded,
                    "calls": named})
    seen_pairs = skill_invocations(loc)
    names = sorted(skill_names)
    pairs = [{"a": x, "b": y, "evidence": "used together in one session" if (x, y) in seen_pairs else "none (potential only)"}
             for i, x in enumerate(names) for y in names[i + 1:]]
    jsave(os.path.join(a.run, "contexts.json"), {"contexts": ctx, "skill_pairs": pairs})
    common.set_gaps(a.run, "contexts", gaps)
    print(f"{len(ctx)} contexts, {len(pairs)} skill pairs ({sum(p['evidence'] != 'none (potential only)' for p in pairs)} with evidence)")
    return 0


# ---------------------------------------------------------------------------- snap / units
def snap(a):
    inv = jload(os.path.join(a.run, "inventory.json"))
    d = os.path.join(a.run, "snap")
    if os.path.exists(d):
        print("snap exists; not overwritten", file=sys.stderr)
        return 1
    man = {}
    for it in inv["items"]:
        if not it["readable"] or it["sensitive"] or it["kind"] == "settings":
            continue
        src = it.get("real", it["path"])
        fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as fh:
            data = fh.read()
        if common.sha256_bytes(data) != it["sha256"]:
            print(f"changed during snap: {it['rel']}", file=sys.stderr)
            return 2
        out = os.path.join(d, it["rel"])
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "wb").write(data)
        man[it["rel"]] = {"sha256": it["sha256"], "live": src, "editable": it["editable"], "owner": it["owner"], "kind": it["kind"]}
    jsave(os.path.join(a.run, "snap.json"), man)
    print(f"snap: {len(man)} files")
    return 0


def units(a):
    import triage  # U1 = official audit of what every session reads; U2… = the gaps, with only the flagged memory inlined
    return triage.units(a)


def reaudit(a):
    """One re-audit unit (official tool) over what changed: the always-read files whole when any of them changed,
    plus each changed or new memory file. Its prompt points at the files under --after."""
    import triage
    man = jload(os.path.join(a.run, "snap.json"))
    units_p = os.path.join(a.run, "units.json")
    us = jload(units_p)
    base = [u for u in us if not u.get("reaudit_of")]
    changed = set()
    for rel, m in man.items():
        p = os.path.join(a.after, rel)
        if not os.path.exists(p) or common.sha256_file(p) != m["sha256"]:
            changed.add(rel)
    new_files = set()
    for d, _, fs in os.walk(a.after):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), a.after)
            if rel not in man and f.endswith(".md"):
                new_files.add(rel)
    import ledger  # a file that only lost sentences cannot say anything new: no re-audit for it (listed instead)
    only_cut = set()
    for rel in list(changed):
        p = os.path.join(a.after, rel)
        if not os.path.exists(p):
            continue
        sent = lambda root: {common.norm(x) for k, _, _, t in ledger.fragments(open(os.path.join(root, rel), encoding="utf-8", errors="replace").read())
                             for x in ledger.sentences(k, t)}
        if sent(a.after) <= sent(os.path.join(a.run, "snap")):
            only_cut.add(rel)
    changed -= only_cut
    u1 = next((u["files"] for u in base if u["id"] == "U1"), [])
    files = [f for f in u1 if os.path.exists(os.path.join(a.after, f))] if changed & set(u1) else []
    files += sorted(f for f in (changed - set(u1)) | new_files if os.path.exists(os.path.join(a.after, f)) and f not in files)
    added = []
    if files:
        rid = f"R{sum(1 for u in us if u.get('reaudit_of')) + 1}"
        added.append({"id": rid, "reaudit_of": "U1", "files": files, "producer_hint": "official-tool"})
        os.makedirs(os.path.join(a.run, "audit"), exist_ok=True)
        open(os.path.join(a.run, "audit", rid + ".prompt"), "w", encoding="utf-8").write(
            triage.U1_PROMPT.format(files=", ".join(os.path.join(os.path.abspath(a.after), f) for f in files)) + "\n")
    jsave(units_p, us + added)
    common.refresh_unit_gaps(a.run)
    st = common.load_state(a.run)
    st["reaudit_skipped_only_cut"] = sorted(only_cut)
    common.save_state(a.run, st)
    print(f"{len(changed)} changed files ({len(only_cut)} more only lost sentences — not re-audited); re-audit units: " + (", ".join(f"{x['id']}({len(x['files'])} files)" for x in added) or "none"))
    return 0


def confirm_links(a):
    """Record the person's yes to «the real place is here» for top-level links that point inside a home AI folder."""
    inv = jload(os.path.join(a.run, "inventory.json"))
    known = {x["link"]: x for x in inv.get("linked_roots", [])}
    cp = os.path.join(a.run, "links-confirmed.json")
    yes = set(jload(cp, [])) if os.path.exists(cp) else set()
    for link in a.link:
        x = known.get(link) or known.get(os.path.abspath(common.expand(link)))
        if not x:
            print(f"refused: {link} is not a top-level link of the config root (run scan first)")
            return 2
        if x["status"] == "refused":
            print(f"refused: {link} → {x['real']} is outside the home AI settings folders — it is never followed")
            return 2
        yes.add(x["real"])
        print(f"confirmed: {link} → {x['real']}")
    jsave(cp, sorted(yes))
    print("run scan (steps.py prepare) again")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    r = s.add_parser("roots"); r.add_argument("--harness", required=True); r.add_argument("--run", required=True)
    r.add_argument("--messages"); r.add_argument("--parent", action="append"); r.add_argument("--copy-mode", action="store_true")
    d = s.add_parser("decide"); d.add_argument("--run", required=True); d.add_argument("--exclude", action="append")
    c = s.add_parser("scan"); c.add_argument("--harness", required=True); c.add_argument("--run", required=True); c.add_argument("--root")
    h = s.add_parser("hooks"); h.add_argument("--harness", required=True); h.add_argument("--run", required=True); h.add_argument("--observed")
    x = s.add_parser("contexts"); x.add_argument("--harness", required=True); x.add_argument("--run", required=True)
    n = s.add_parser("snap"); n.add_argument("--run", required=True)
    u = s.add_parser("units"); u.add_argument("--run", required=True); u.add_argument("--max-bytes", type=int, default=300000)
    u.add_argument("--rubric")
    cl = s.add_parser("confirm-links"); cl.add_argument("--run", required=True); cl.add_argument("--link", action="append", required=True)
    ra = s.add_parser("reaudit"); ra.add_argument("--run", required=True); ra.add_argument("--after", required=True)
    a = p.parse_args()
    return {"confirm-links": confirm_links, "reaudit": reaudit, "roots": roots, "decide": decide, "scan": scan, "hooks": hooks, "contexts": contexts, "snap": snap, "units": units}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
