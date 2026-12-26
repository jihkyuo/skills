#!/usr/bin/env python3
"""Backup, apply, restore — with a narrow contract.

  snapshot --run RUN                 copy every editable, non-sensitive, user-owned live file in RUN/snap.json -> RUN/backup/
  verify   --run RUN
  apply    --run RUN --items I.jsonl --approvals A.json [--draft DIR]
           only when state.may_apply, the checks passed for these exact items (RUN/check.ok) and the approval is for
           them; every target (and every file to delete) must still equal the frozen copy; each write is "hash check,
           write temp, rename"; on any error or interruption it puts back what it already wrote. It records what it
           wrote and the hash it left (manifest «applied»), new files as it makes them.
  restore  --run RUN [--apply]       preview unless --apply. Puts back ONLY files the apply wrote, and only while they
                                     still hold what the apply left; anything changed since is reported, not
                                     overwritten. Deletes ONLY files this skill created whose hash is unchanged.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def j(p):
    return json.load(open(p, encoding="utf-8"))


def snapshot(a):
    snap = j(os.path.join(a.run, "snap.json"))
    out = os.path.join(a.run, "backup")
    if os.path.exists(out):
        print("backup exists; not overwritten", file=sys.stderr)
        return 1
    man = {}
    for rel, m in snap.items():
        if not m.get("editable") or m.get("owner") != "user":
            continue
        live = m["live"]
        fd = os.open(live, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as fh:
            data = fh.read()
        dst = os.path.join(out, "files", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "wb").write(data)
        man[rel] = {"live": live, "sha256": common.sha256_bytes(data)}
    json.dump({"files": man, "created_paths": {}}, open(os.path.join(out, "manifest.json"), "w"), ensure_ascii=False, indent=1)
    print(f"backup {len(man)} files -> {out}")
    print(f"restore (preview first, then add --apply): python3 {os.path.abspath(__file__)} restore --run {os.path.abspath(a.run)}")
    return 0


def verify(a):
    man = j(os.path.join(a.run, "backup", "manifest.json"))["files"]
    bad = [r for r, m in man.items() if common.sha256_file(os.path.join(a.run, "backup", "files", r)) != m["sha256"]]
    print(f"backup check: {len(man)} files, {len(bad)} bad")
    return 1 if bad else 0


def atomic_write(path, data):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    try:  # mkstemp makes the temp file 600; keep the original file's mode (a new file gets the usual umask mode)
        mode = os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        um = os.umask(0)
        os.umask(um)
        mode = 0o666 & ~um
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".ai-setup-detox-")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def live_for(run, rel):
    """config/<x> -> config root/<x>; repo/<encoded>/<x> -> that checkout/<x>."""
    inv = j(os.path.join(run, "inventory.json"))
    if rel.startswith("config/"):
        return os.path.join(inv["config_root"], rel[len("config/"):])
    if rel.startswith("repo/"):
        enc, rest = rel[len("repo/"):].split("/", 1)
        for co in inv["checkouts"]:
            if __import__("re").sub(r"[/.]", "-", co) == enc:
                return os.path.join(co, rest)
    return None


def apply(a):
    st = common.refresh_unit_gaps(a.run)  # never trust a stale state.json: failed units are gaps
    if not st.get("may_apply"):
        print(f"refused: scope={st.get('scope')} — a partial check never applies. Gaps: {len(st.get('gaps', []))}")
        return 4
    if not os.path.exists(a.approvals):
        print("refused: no approval recorded (ledger.py approve) — nothing applied")
        return 4
    ap = j(a.approvals)
    items_sha = common.sha256_file(a.items)
    if ap["items_sha256"] != items_sha:
        print("refused: items changed after approval")
        return 4
    ok_p = os.path.join(a.run, "check.ok")
    if not os.path.exists(ok_p) or j(ok_p).get("items_sha256") != items_sha:
        print("refused: the checks have not passed for these exact items (RUN/check.ok) — run the checks, show the proposal, ask")
        return 4
    draft = os.path.abspath(a.draft or os.path.join(a.run, "draft"))
    import subprocess
    cov = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ledger.py"), "coverage",
                          "--run", a.run, "--items", a.items, "--before", os.path.join(a.run, "snap"),
                          "--after", draft, "--approvals", a.approvals], capture_output=True, text=True)
    if cov.returncode != 0:
        print("refused: the draft holds changes not covered by approved items\n" + cov.stdout[-1500:])
        return 4
    snap = j(os.path.join(a.run, "snap.json"))
    bman_p = os.path.join(a.run, "backup", "manifest.json")
    if not os.path.exists(bman_p):
        print("refused: no backup yet")
        return 4
    bman = j(bman_p)
    items = [json.loads(l) for l in open(a.items, encoding="utf-8") if l.strip()]
    dests = {i.get("dest") for i in items if ap["status"].get(i.get("id")) == "approve" and i.get("dest")}
    targets, ignored = [], []
    for d, _, fs in os.walk(draft):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), draft)
            if rel not in snap and rel not in dests:
                ignored.append(rel)  # not a target (e.g. a tool's cache file): never written, only reported
                continue
            new = open(os.path.join(draft, rel), "rb").read()
            if rel in snap:
                if common.sha256_bytes(new) != snap[rel]["sha256"]:
                    targets.append((rel, snap[rel]["live"], new, snap[rel]["sha256"]))
            else:
                targets.append((rel, None, new, None))
    deleted = [rel for rel in snap if snap[rel].get("editable") and not os.path.exists(os.path.join(draft, rel))]
    for rel, live, _, want in targets:
        if live and (not os.path.exists(live) or common.sha256_file(live) != want):
            print(f"refused: {rel} changed since the frozen copy — re-check that unit; nothing written")
            return 4
        if live and rel not in bman["files"]:
            print(f"refused: {rel} is not in the backup (not editable)")
            return 4
    inv_p = os.path.join(a.run, "inventory.json")
    inv = j(inv_p) if os.path.exists(inv_p) else {}
    roots = [os.path.realpath(r) for r in [inv.get("config_root")] + inv.get("checkouts", []) + [x["real"] for x in inv.get("linked_roots", [])] if r]
    inside = lambda p: any(p == r or p.startswith(r + os.sep) for r in roots)
    for rel, live, _, _ in targets:  # the real place of every write must be inside the config root (links included)
        where = os.path.realpath(live) if live else os.path.realpath(os.path.dirname(live_for(a.run, rel) or "/"))
        if roots and not inside(where):
            print(f"refused: {rel} would be written at {where}, outside the config root — nothing written")
            return 4
    for rel in deleted:
        if roots and not inside(os.path.realpath(snap[rel]["live"])):
            print(f"refused: {rel} (to delete) is outside the config root — nothing written")
            return 4
    for rel in deleted:
        live = snap[rel]["live"]
        if os.path.exists(live) and common.sha256_file(live) != snap[rel]["sha256"]:
            print(f"refused: {rel} (to delete) changed since the frozen copy — re-check that unit; nothing written")
            return 4
        if rel not in bman["files"]:
            print(f"refused: {rel} (to delete) is not in the backup")
            return 4
    written = []
    applied = bman.setdefault("applied", {})

    def save():
        json.dump(bman, open(bman_p, "w"), ensure_ascii=False, indent=1)
    try:
        for rel, live, data, want in targets:
            if live is None:
                live = live_for(a.run, rel)
                if live is None or os.path.lexists(live):
                    raise RuntimeError(f"new file {rel} has no free live path")
                bman["created_paths"][live] = common.sha256_bytes(data)
                save()  # recorded before the write: an interruption still leaves restore a way to remove it
                atomic_write(live, data)
                continue
            if common.sha256_file(live) != want:
                raise RuntimeError(f"{rel} changed during apply")
            written.append(rel)
            atomic_write(live, data)
            applied[rel] = {"live": live, "after": common.sha256_bytes(data)}
        for rel in deleted:
            live = snap[rel]["live"]
            if os.path.exists(live):
                written.append(rel)
                os.remove(live)
                applied[rel] = {"live": live, "after": None}
    except BaseException as e:  # any error or Ctrl-C: put back what was written, then report (and re-raise an interrupt)
        print(f"stopped: {type(e).__name__}: {e}; restoring {len(written)} files already written")
        for rel in written:
            atomic_write(bman["files"][rel]["live"], open(os.path.join(a.run, "backup", "files", rel), "rb").read())
            applied.pop(rel, None)
        for live, h in bman["created_paths"].items():
            if os.path.exists(live) and common.sha256_file(live) == h:
                os.remove(live)
        save()
        if not isinstance(e, Exception):
            raise
        return 4
    save()
    if ignored:
        print(f"ignored {len(ignored)} files in the draft that are not targets: " + ", ".join(sorted(ignored)[:5]) + (" …" if len(ignored) > 5 else ""))
    print(f"applied: {len(written)} files ({len(deleted)} deleted)")
    return 0


def restore(a):
    bman = j(os.path.join(a.run, "backup", "manifest.json"))
    applied = bman.get("applied")
    if applied is None:
        print("no apply was recorded in this backup — nothing to put back (files are never overwritten blindly)")
        return 0
    n, kept = 0, 0
    for rel, m in applied.items():
        live = m["live"]
        cur = common.sha256_file(live) if os.path.exists(live) else None
        if cur == bman["files"][rel]["sha256"]:
            continue  # already as it was
        if cur != m["after"]:  # changed after the apply (a person or another session): not ours to overwrite
            print(f"not overwritten {rel} — changed after the apply; compare it with {os.path.join(a.run, 'backup', 'files', rel)}")
            kept += 1
            continue
        print(("restored " if a.apply else "would restore ") + rel)
        if a.apply:
            atomic_write(live, open(os.path.join(a.run, "backup", "files", rel), "rb").read())
        n += 1
    for live, h in bman.get("created_paths", {}).items():
        if os.path.exists(live) and common.sha256_file(live) == h:
            print(("removed  " if a.apply else "created  ") + live)
            if a.apply:
                os.remove(live)
    print(f"{n} files {'restored' if a.apply else 'would be restored (dry run — add --apply)'}, {kept} not overwritten. "
          "Files the apply did not write, and files outside the backup, are never touched.")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    for name in ("snapshot", "verify"):
        x = s.add_parser(name); x.add_argument("--run", required=True)
    ap = s.add_parser("apply"); ap.add_argument("--run", required=True); ap.add_argument("--items", required=True); ap.add_argument("--approvals", required=True)
    ap.add_argument("--draft", help="the tree to write (default RUN/draft; steps.py apply passes the approved-only rebuild)")
    r = s.add_parser("restore"); r.add_argument("--run", required=True); r.add_argument("--apply", action="store_true")
    a = p.parse_args()
    return {"snapshot": snapshot, "verify": verify, "apply": apply, "restore": restore}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
