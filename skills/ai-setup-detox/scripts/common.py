"""Shared helpers: harness locations block, hashing, run state. Standard library only."""
import hashlib
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    with open(path, "rb") as fh:
        return sha256_bytes(fh.read())


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def expand(path):
    return os.path.expandvars(os.path.expanduser(path))


def harness(path):
    """Read the ```json locations block of a references/harness-*.md file."""
    text = open(path, encoding="utf-8").read()
    m = re.search(r"```json locations\s*\n(.*?)```", text, re.S)
    if not m:
        raise SystemExit(f"{path}: no ```json locations block")
    return json.loads(m.group(1))


def patterns():
    return json.load(open(os.path.join(HERE, "patterns.json"), encoding="utf-8"))


# ---- run state (RUN/state.json) -------------------------------------------------
# scope is "full" or "partial"; may_apply is scope == "full". Nothing else decides writes.

def state_path(run):
    return os.path.join(run, "state.json")


def load_state(run):
    p = state_path(run)
    if os.path.exists(p):
        return json.load(open(p, encoding="utf-8"))
    return {"gaps": [], "steps": []}


def save_state(run, st):
    gaps = sorted({json.dumps(g, ensure_ascii=False, sort_keys=True) for g in st.get("gaps", [])})
    st["gaps"] = [json.loads(g) for g in gaps]
    st["scope"] = "full" if not st["gaps"] else "partial"
    st["may_apply"] = st["scope"] == "full"
    os.makedirs(run, exist_ok=True)
    json.dump(st, open(state_path(run), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return st


def set_gaps(run, source, gaps):
    """Replace the gaps contributed by one source (e.g. 'inventory', 'runner', 'docs', 'messages')."""
    st = load_state(run)
    st["gaps"] = [g for g in st.get("gaps", []) if g.get("source") != source] + [dict(g, source=source) for g in gaps]
    return save_state(run, st)


# ---- run units must all succeed -------------------------------------------------------------------
def runner_ok(done_path):
    """A unit run counts only if the process exited 0 and its JSON result (when it printed one) is not an error."""
    try:
        d = json.load(open(done_path, encoding="utf-8"))
    except (OSError, ValueError):
        return False, "no readable .done"
    sub, err = None, False
    try:
        raw = open(done_path[:-5] + ".out", encoding="utf-8", errors="replace").read()
        r = json.loads(raw[raw.find("{"):]) if "{" in raw else None
        if isinstance(r, dict):
            sub, err = r.get("subtype"), bool(r.get("is_error")) or str(r.get("subtype", "")).startswith("error")
    except (OSError, ValueError):
        pass
    if d.get("exit") != 0 or err:
        return False, f"exit {d.get('exit')}" + (f", result {sub}" if sub else "")
    return True, "ok"


def refresh_unit_gaps(run):
    """Every unit in RUN/units.json needs a successful run in RUN/audit (latest .done for that unit wins).
    Failed, cut off by budget, or never launched -> a gap -> scope partial."""
    units_p = os.path.join(run, "units.json")
    if not os.path.exists(units_p):
        return load_state(run)
    audit = os.path.join(run, "audit")
    latest = {}
    if os.path.isdir(audit):
        for f in os.listdir(audit):
            if not f.endswith(".done"):
                continue
            p = os.path.join(audit, f)
            try:
                u = json.load(open(p, encoding="utf-8")).get("unit")
            except (OSError, ValueError):
                continue
            if u and (u not in latest or os.path.getmtime(p) > os.path.getmtime(latest[u])):
                latest[u] = p
    gaps, after = [], []
    for u in json.load(open(units_p, encoding="utf-8")):
        bucket = after if u.get("reaudit_of") else gaps
        if u["id"] not in latest:
            bucket.append({"kind": "unit", "detail": f"{u['id']}: not run ({len(u['files'])} files unchecked)"})
            continue
        ok, why = runner_ok(latest[u["id"]])
        if not ok:
            bucket.append({"kind": "unit", "detail": f"{u['id']}: failed — {why} ({len(u['files'])} files unchecked)"})
    st = load_state(run)
    # re-audit runs after apply: its gaps do not block the apply, they block the word «완료» in the report
    st["reaudit_gaps"] = after
    save_state(run, st)
    return set_gaps(run, "runner", gaps)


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


def out_text(path):
    """The text a runner answered (the «result» of its JSON), or the raw file."""
    raw = open(path, encoding="utf-8", errors="replace").read()
    try:
        d = json.loads(raw[raw.find("{"):])
        if isinstance(d, dict) and "result" in d:
            return d["result"]
    except ValueError:
        pass
    return raw
