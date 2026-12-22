#!/usr/bin/env python3
"""Transcripts -> what the person actually typed. Parsers are per harness and fail closed.

  extract --harness H.md --out DIR [--run RUN]   DIR/messages.jsonl, DIR/by-month/*.txt, DIR/stats.json
  count   --file F --phrase P ... [--since D] [--until D]
  search  --file F --query REGEX
  origin  --harness H.md --name FILE --text T    the tool call that wrote T into FILE, and the human message before it
  hooks   --harness H.md --out F.json            hook texts observed in transcripts (event, cwd, branch, text)

Kinds: human (sub: said | paste, flag repeated) / injected / tool / agent / auto / unknown.
A record type or content block the parser does not know, on the human-role side, stops extraction (exit 3).
Unknown records elsewhere are counted; unless listed in the harness `ignorable_types`, they become a gap.
"""
import argparse
import collections
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

CLAUDE_KNOWN = {"user", "assistant", "attachment", "system", "summary", "progress", "file-history-snapshot",
                "queue-operation"}
CLAUDE_BLOCKS = {"text", "tool_result", "image", "document"}
CLAUDE_INJECT = ("<command-", "<local-command", "<system-reminder", "<task-notification", "Caveat:",
                 "[Request interrupted", "<bash-", "<user-prompt-submit-hook", "This session is being continued",
                 "[SYSTEM NOTIFICATION", "<task-")
CODEX_KNOWN = {"session_meta", "response_item", "event_msg", "turn_context", "compacted", "token_usage_record"}
CODEX_BLOCKS = {"input_text", "input_image"}
CODEX_INJECT = ("<environment_context>", "<user_instructions>", "# AGENTS.md", "<INSTRUCTIONS>")
AUTO_ENTRY = {"sdk-cli", "sdk-py", "sdk-ts"}
REPEAT_SESSIONS = 5


class Stop(Exception):
    pass


def files(pattern):
    return sorted(glob.glob(common.expand(pattern), recursive=True))


def strip_reminders(t):
    return re.sub(r"<system-reminder>.*?</system-reminder>", "", t, flags=re.S).strip()


def parse_claude(path, loc, out, stats):
    drop = tuple(loc.get("drop_prefix", []))
    ignorable = set(loc.get("ignorable_types", []))
    for n, ln in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
        stats["lines"] += 1
        try:
            d = json.loads(ln)
        except ValueError:
            stats["bad_json"] += 1
            continue
        t = d.get("type")
        msg = d.get("message") if isinstance(d.get("message"), dict) else None
        role = (msg or {}).get("role")
        if t not in CLAUDE_KNOWN:
            if t in ignorable:  # confirmed in the harness file not to carry what a person typed
                stats["unknown_ignorable"][t] += 1
                continue
            if role == "user":
                raise Stop(f"{path}:{n}: unknown record type {t!r} carries a user-role message")
            stats["unknown"][t] += 1
            continue
        if t != "user":
            stats["other"] += 1
            continue
        content = (msg or {}).get("content")
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content or ""}]
        kinds = {b.get("type") for b in blocks if isinstance(b, dict)}
        if kinds - CLAUDE_BLOCKS:
            raise Stop(f"{path}:{n}: unknown content block {sorted(kinds - CLAUDE_BLOCKS)} in a user message")
        base = {"id": f"{d.get('sessionId', '?')}:{d.get('uuid', n)}", "ts": d.get("timestamp", ""),
                "session": d.get("sessionId", ""), "cwd": d.get("cwd", ""), "branch": d.get("gitBranch", "")}
        if "tool_result" in kinds:
            out.append(dict(base, kind="tool", text=""))
            continue
        text = strip_reminders("\n".join(b.get("text", "") for b in blocks if b.get("type") == "text"))
        if d.get("isSidechain"):
            kind = "agent"
        elif d.get("isMeta") or not text or text.startswith(CLAUDE_INJECT) or (drop and text.startswith(drop)):
            kind = "injected"
        elif d.get("entrypoint") in AUTO_ENTRY:
            kind = "auto"
        else:
            kind = "human"
        out.append(dict(base, kind=kind, text=text))


def parse_codex(path, loc, out, stats):
    ignorable = set(loc.get("ignorable_types", []))
    session = os.path.basename(path)
    cwd = ""
    for n, ln in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
        stats["lines"] += 1
        try:
            d = json.loads(ln)
        except ValueError:
            stats["bad_json"] += 1
            continue
        t = d.get("type")
        p = d.get("payload") if isinstance(d.get("payload"), dict) else {}
        if t not in CODEX_KNOWN:
            if t in ignorable:
                stats["unknown_ignorable"][t] += 1
                continue
            if p.get("role") == "user":
                raise Stop(f"{path}:{n}: unknown record type {t!r} carries a user-role message")
            stats["unknown"][t] += 1
            continue
        if t == "session_meta":
            cwd = p.get("cwd", cwd)
            session = p.get("id", session)
        if not (t == "response_item" and p.get("type") == "message" and p.get("role") == "user"):
            stats["other"] += 1
            continue
        blocks = p.get("content") or []
        kinds = {b.get("type") for b in blocks if isinstance(b, dict)}
        if kinds - CODEX_BLOCKS:
            raise Stop(f"{path}:{n}: unknown content block {sorted(kinds - CODEX_BLOCKS)} in a user message")
        text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "input_text").strip()
        kind = "injected" if (not text or text.startswith(CODEX_INJECT)) else "human"
        out.append({"id": f"{session}:{n}", "ts": d.get("timestamp", ""), "session": session, "cwd": cwd,
                    "branch": "", "kind": kind, "text": text})


PARSERS = {"claude-code": parse_claude, "codex": parse_codex}


def extract(a):
    loc = common.harness(a.harness)
    parser = PARSERS[loc["transcript_format"]]
    rows = []
    stats = {"lines": 0, "bad_json": 0, "other": 0, "unknown": collections.Counter(),
             "unknown_ignorable": collections.Counter()}
    try:
        for f in files(loc["transcripts_glob"]):
            parser(f, loc, rows, stats)
    except Stop as e:
        print(f"STOP {e}", file=sys.stderr)
        return 3
    seen, uniq = set(), []
    for r in rows:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        uniq.append(r)
    rows = sorted(uniq, key=lambda r: r["ts"])
    heads = collections.defaultdict(set)
    for r in rows:
        if r["kind"] == "human":
            r["sub"] = "paste" if (len(r["text"]) > 1500 or "<pasted_content" in r["text"]) else "said"
            heads[r["text"][:60]].add(r["session"])
    for r in rows:
        if r["kind"] == "human":
            r["repeated"] = len(r["text"]) >= 120 and len(heads[r["text"][:60]]) >= REPEAT_SESSIONS
    os.makedirs(os.path.join(a.out, "by-month"), exist_ok=True)
    with open(os.path.join(a.out, "messages.jsonl"), "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    months = collections.defaultdict(list)
    for r in rows:
        if r["kind"] != "human":
            continue
        body = r["text"] if r["sub"] == "said" else r["text"][:300] + f" …(pasted {len(r['text'])} chars)"
        where = os.path.basename(r["cwd"].rstrip("/")) or "?"
        months[r["ts"][:7] or "unknown"].append(f"[{r['ts'][:16].replace('T', ' ')}] ({where}) id={r['id']}\n{body}\n")
    for m, lines in months.items():
        open(os.path.join(a.out, "by-month", f"{m}.txt"), "w", encoding="utf-8").write("\n".join(lines))
    human = [r for r in rows if r["kind"] == "human"]
    unknown_lines = sum(stats["unknown"].values()) + stats["bad_json"]
    out = {"records": stats["lines"], "kinds": collections.Counter(r["kind"] for r in rows),
           "human": len(human), "repeated": sum(1 for r in human if r.get("repeated")),
           "unknown_types": dict(stats["unknown"]), "ignorable_types_seen": dict(stats["unknown_ignorable"]),
           "bad_json": stats["bad_json"], "unread_lines": unknown_lines,
           "first": human[0]["ts"] if human else None, "last": human[-1]["ts"] if human else None,
           "months": {m: len(v) for m, v in sorted(months.items())}}
    json.dump(out, open(os.path.join(a.out, "stats.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False))
    if a.run:
        gaps = [{"kind": "transcript", "detail": f"{unknown_lines} transcript lines not read",
                 "types": sorted(stats["unknown"])}] if unknown_lines else []
        common.set_gaps(a.run, "messages", gaps)
    if not human:
        print("STOP 0 human messages: check the location or format", file=sys.stderr)
        return 3
    return 0


def load(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def count(a):
    rows = [r for r in load(a.file) if r["kind"] == "human" and r.get("sub") == "said"
            and (not a.since or r["ts"][:10] >= a.since) and (not a.until or r["ts"][:10] <= a.until)]
    n = len(rows)
    out = {"said_messages": n, "since": a.since, "until": a.until, "phrases": {}}
    for p in a.phrase:
        rx = re.compile(re.escape(p), re.I)
        hits = [r for r in rows if rx.search(r["text"])]
        out["phrases"][p] = {"messages": len(hits), "per_100": round(100 * len(hits) / n, 2) if n else 0,
                             "by_month": dict(sorted(collections.Counter(r["ts"][:7] for r in hits).items())),
                             "examples": [h["id"] for h in hits[:3]]}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def search(a):
    rx = re.compile(a.query, re.I)
    hits = [r for r in load(a.file) if r["kind"] == "human" and rx.search(r["text"])]
    for r in hits[: a.limit]:
        print(f"{r['ts'][:16]} {r['id']}{' (repeated)' if r.get('repeated') else ''}\n  {r['text'][:a.width].replace(chr(10), ' ')}")
    print(f"{len(hits)} matches")
    return 0


def origin(a):
    loc = common.harness(a.harness)
    if loc["transcript_format"] != "claude-code":
        print("origin search is implemented for claude-code transcripts only")
        return 0
    want = common.norm(a.text)
    found = 0
    for f in files(loc["transcripts_glob"]):
        last = ("", "")
        for ln in open(f, encoding="utf-8", errors="replace"):
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            m = d.get("message") if isinstance(d.get("message"), dict) else {}
            if d.get("type") == "user" and not d.get("isSidechain") and isinstance(m.get("content"), (str, list)):
                c = m["content"]
                t = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
                t = strip_reminders(t)
                if t and not t.startswith(CLAUDE_INJECT):
                    last = (d.get("timestamp", ""), t)
            if d.get("type") != "assistant":
                continue
            for b in m.get("content") or []:
                if not (isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Write", "Edit", "MultiEdit")):
                    continue
                inp = b.get("input") or {}
                if os.path.basename(inp.get("file_path", "")) != a.name:
                    continue
                body = common.norm(" ".join(str(inp.get(k, "")) for k in ("content", "new_string")) +
                                   " ".join(str(e.get("new_string", "")) for e in inp.get("edits", []) or []))
                if want and want in body:
                    found += 1
                    print(json.dumps({"written_at": d.get("timestamp"), "session": d.get("sessionId"), "file": inp.get("file_path"),
                                      "human_before_at": last[0], "human_before": last[1][:400]}, ensure_ascii=False))
    if not found:
        print("origin not found")
    return 0


def hooks(a):
    loc = common.harness(a.harness)
    seen = collections.Counter()
    meta = {}
    for f in files(loc["transcripts_glob"]):
        for ln in open(f, encoding="utf-8", errors="replace"):
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            att = d.get("attachment") if isinstance(d.get("attachment"), dict) else None
            text, event, name = None, None, None
            if att and str(att.get("type", "")).startswith("hook"):
                text = att.get("content") if isinstance(att.get("content"), str) else None
                event, name = att.get("hookEvent") or att.get("type"), att.get("hookName")
            elif isinstance(d.get("hookAdditionalContext"), str):
                text, event = d["hookAdditionalContext"], "SessionStart"
            if text and text.strip():
                key = (event, name, d.get("cwd", ""), d.get("gitBranch", ""), text.strip()[:2000])
                seen[key] += 1
    out = [{"event": k[0], "hook": k[1], "cwd": k[2], "branch": k[3], "text": k[4], "seen": n} for k, n in seen.most_common()]
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(out)} observed hook texts")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    e = s.add_parser("extract"); e.add_argument("--harness", required=True); e.add_argument("--out", required=True); e.add_argument("--run")
    c = s.add_parser("count"); c.add_argument("--file", required=True); c.add_argument("--phrase", nargs="+", required=True)
    c.add_argument("--since"); c.add_argument("--until")
    q = s.add_parser("search"); q.add_argument("--file", required=True); q.add_argument("--query", required=True)
    q.add_argument("--limit", type=int, default=20); q.add_argument("--width", type=int, default=240)
    o = s.add_parser("origin"); o.add_argument("--harness", required=True); o.add_argument("--name", required=True); o.add_argument("--text", required=True)
    h = s.add_parser("hooks"); h.add_argument("--harness", required=True); h.add_argument("--out", required=True)
    a = p.parse_args()
    return {"extract": extract, "count": count, "search": search, "origin": origin, "hooks": hooks}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
