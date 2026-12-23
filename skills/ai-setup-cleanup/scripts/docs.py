#!/usr/bin/env python3
"""Official docs, fetched by this script (not by the model) from the harness file's doc_sources only.

  fetch  --harness H.md --run RUN [ID ...]       RUN/docs/<id>.txt + RUN/docs/index.json (final URL, time, sha256)
  limits --harness H.md --run RUN --doc ID --quote "<sentence>" --set KEY=VALUE ... [--unit "<note>"]   (VALUE as the doc writes it: 200, 25KB)
         writes RUN/limits.json only if the quote is in the fetched text and every value appears in the quote
  limits --harness H.md --run RUN --fallback     doc unavailable: harness defaults, source "unverified-config", gap recorded
"""
import argparse
import datetime
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402


def to_text(raw):
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"[ \t]+", " ", html.unescape(raw))


def fetch(a):
    loc = common.harness(a.harness)
    srcs = {d["id"]: d for d in loc["doc_sources"]}
    want = a.ids or list(srcs)
    out_dir = os.path.join(a.run, "docs")
    os.makedirs(out_dir, exist_ok=True)
    idx_path = os.path.join(out_dir, "index.json")
    idx = json.load(open(idx_path)) if os.path.exists(idx_path) else {}
    gaps = []
    for i in want:
        d = srcs.get(i)
        if not d:
            print(f"{i}: not in doc_sources (only listed docs can be official)")
            continue
        try:
            req = urllib.request.Request(d["url"], headers={"User-Agent": "ai-setup-cleanup"})
            with urllib.request.urlopen(req, timeout=30) as r:
                final = r.geturl()
                body = r.read().decode("utf-8", "replace")
        except Exception as e:  # network, TLS, HTTP errors all mean "not verified"
            gaps.append({"kind": "docs", "detail": f"{i}: fetch failed ({type(e).__name__})"})
            print(f"{i}: FAIL {e}")
            continue
        host = urllib.parse.urlparse(final).hostname or ""
        if not any(host == h or host.endswith("." + h) for h in d["allowed_domains"]):
            gaps.append({"kind": "docs", "detail": f"{i}: redirected off the allowed domains ({host})"})
            print(f"{i}: FAIL final host {host} not allowed")
            continue
        text = to_text(body) if "<html" in body[:2000].lower() else body
        open(os.path.join(out_dir, f"{i}.txt"), "w", encoding="utf-8").write(text)
        idx[i] = {"url": d["url"], "final_url": final, "fetched_at": datetime.datetime.now().isoformat(timespec="seconds"),
                  "sha256": common.sha256_bytes(text.encode("utf-8"))}
        print(f"{i}: ok {len(text)} chars")
    json.dump(idx, open(idx_path, "w"), indent=1)
    common.set_gaps(a.run, "docs", gaps)
    return 1 if gaps else 0


def limits(a):
    loc = common.harness(a.harness)
    today = datetime.date.today().isoformat()
    out = os.path.join(a.run, "limits.json")
    if a.fallback:
        json.dump({"checked_on": today, "unverified": True, "values": loc["default_limits"],
                   "sources": [{"type": "unverified-config", "note": "harness file values; the official doc was not fetched"}]},
                  open(out, "w"), ensure_ascii=False, indent=1)
        common.set_gaps(a.run, "docs", [{"kind": "docs", "detail": "limits not verified against the official doc"}])
        print("limits from harness defaults (unverified-config)")
        return 0
    idx = json.load(open(os.path.join(a.run, "docs", "index.json")))
    if a.doc not in idx:
        print(f"{a.doc} was not fetched")
        return 1
    text = common.norm(open(os.path.join(a.run, "docs", f"{a.doc}.txt"), encoding="utf-8").read())
    q = common.norm(a.quote)
    if q not in text:
        print("quote not found in the fetched doc")
        return 1
    values = {}
    for kv in a.set:
        k, v = kv.split("=", 1)
        if v not in q:
            print(f"value {v} for {k} does not appear in the quote (write it as the doc does, e.g. 25KB)")
            return 1
        m = re.fullmatch(r"(\d+)\s*(KiB|KB|MiB|MB)?", v)
        if not m:
            print(f"value {v} is not a number with an optional KB/KiB/MB/MiB unit")
            return 1
        # KB/MB are read as 1000-based: the smaller reading, so nothing is counted as loaded that might not be
        values[k] = int(m.group(1)) * {None: 1, "KB": 1000, "KiB": 1024, "MB": 1000 ** 2, "MiB": 1024 ** 2}[m.group(2)]
    prev = json.load(open(out)) if os.path.exists(out) else {}
    if prev.get("unverified"):
        prev = {}
    prev.setdefault("values", {}).update(values)
    prev.setdefault("sources", []).append({"type": "official-doc", "doc": a.doc, "url": idx[a.doc]["final_url"], "quote": a.quote, "unit": a.unit})
    prev["checked_on"] = today
    json.dump(prev, open(out, "w"), ensure_ascii=False, indent=1)
    print(f"limits: {values}")
    return 0


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    f = s.add_parser("fetch"); f.add_argument("--harness", required=True); f.add_argument("--run", required=True); f.add_argument("ids", nargs="*")
    m = s.add_parser("limits"); m.add_argument("--harness", required=True); m.add_argument("--run", required=True)
    m.add_argument("--doc"); m.add_argument("--quote"); m.add_argument("--set", nargs="*", default=[]); m.add_argument("--unit")
    m.add_argument("--fallback", action="store_true")
    a = p.parse_args()
    return fetch(a) if a.cmd == "fetch" else limits(a)


if __name__ == "__main__":
    sys.exit(main())
