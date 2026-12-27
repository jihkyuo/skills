#!/usr/bin/env python3
"""Backup, apply, restore — with a narrow contract.

  snapshot --run RUN                 copy every editable, non-sensitive, user-owned live file in RUN/snap.json -> RUN/backup/
  verify   --run RUN
  apply    --run RUN
           only when state.may_apply and RUN/approved.json names items of the proposal the person saw (same items hash
           as RUN/proposal.json and RUN/items.json). It rebuilds the approved items alone from the frozen copy; every
           target (and every file to delete) must still equal the frozen copy; each write is "hash check, write temp,
           rename"; on any error or interruption it puts back what it already wrote. It records what it wrote and the
           hash it left (manifest «applied»), new files as it makes them.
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
    final = os.path.join(a.run, "backup")
    if os.path.exists(os.path.join(final, "manifest.json")):
        print("backup exists; not overwritten", file=sys.stderr)
        return 1
    if os.path.exists(final):  # a backup that never finished (no manifest): it never backed anything up
        shutil.rmtree(final)
    out = final + ".partial"  # built aside and renamed at the end, so a failure leaves no half backup behind
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out, mode=0o700)
    man = {}
    for rel, m in snap.items():
        if not m.get("editable") or m.get("owner") != "user":
            continue
        live = m["live"]
        fd = os.open(live, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as fh:
            data = fh.read()
        dst = os.path.join(out, "files", rel)
        os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # backups hold the person's settings: owner only
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        man[rel] = {"live": live, "sha256": common.sha256_bytes(data)}
    json.dump({"files": man, "created_paths": {}}, open(os.path.join(out, "manifest.json"), "w"), ensure_ascii=False, indent=1)
    os.rename(out, final)
    out = final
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
    ap_p, pr_p = os.path.join(a.run, "approved.json"), os.path.join(a.run, "proposal.json")
    if not os.path.exists(ap_p) or not os.path.exists(pr_p):
        print("refused: no approval recorded for a shown proposal (steps.py propose, then steps.py apply --approve) — nothing applied")
        return 4
    ap, items_sha = j(ap_p), common.sha256_file(os.path.join(a.run, "items.json"))
    if not (ap["items_sha256"] == j(pr_p)["items_sha256"] == items_sha):
        print("refused: the items changed after the proposal was shown or approved — build and show it again, then ask")
        return 4
    import propose
    res = propose.build(a.run, set(ap["indexes"]))
    if res["errors"]:
        print("refused: the approved items do not build on their own:\n  " + "\n  ".join(res["errors"][:10]))
        return 4
    tree = propose.materialize(a.run, res, os.path.join(a.run, "draft-approved"))  # what is written, also for the re-audit
    try:
        new_errors, _ = propose.lint_new(a.run, tree, os.path.join(a.run, "lint-after.json"))
    except RuntimeError as e:
        print(f"refused: {e}")
        return 4
    if new_errors:
        print("refused: the approved items would add machine-check errors — nothing applied:\n  " + "\n  ".join(x[:200] for x in new_errors[:10]))
        return 4
    snap = j(os.path.join(a.run, "snap.json"))
    bman_p = os.path.join(a.run, "backup", "manifest.json")
    if not os.path.exists(bman_p):
        print("refused: no backup yet")
        return 4
    bman = j(bman_p)
    targets = []
    for rel, t in res["texts"].items():
        if t is None:
            continue
        new = t.encode("utf-8")
        if rel in snap:
            if common.sha256_bytes(new) != snap[rel]["sha256"]:
                targets.append((rel, snap[rel]["live"], new, snap[rel]["sha256"]))
        else:
            targets.append((rel, None, new, None))
    deleted = sorted(rel for rel, t in res["texts"].items() if t is None and rel in snap)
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
    ap = s.add_parser("apply"); ap.add_argument("--run", required=True)
    r = s.add_parser("restore"); r.add_argument("--run", required=True); r.add_argument("--apply", action="store_true")
    a = p.parse_args()
    return {"snapshot": snapshot, "verify": verify, "apply": apply, "restore": restore}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
