"""Synthetic fixtures. No real paths, people or messages."""
import json
import os
import subprocess
import sys
import tempfile

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(script, *args, cwd=None):
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout + p.stderr


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as fh:
        fh.write(text)
    return path


def harness(tmp, transcripts_glob, config_root, extra=None):
    loc = {
        "transcript_format": "claude-code",
        "transcripts_glob": transcripts_glob,
        "drop_prefix": ["[Coordinator:"],
        "ignorable_types": ["ai-title"],
        "config_root_env": "MC_TEST_UNUSED",
        "config_root_default": config_root,
        "global_files": ["CLAUDE.md"],
        "user_globs": {"agent": "agents/*.md", "skill": "skills/*/SKILL.md"},
        "memory_glob": "projects/*/memory/*.md",
        "memory_dir_for_checkout": "projects/{encoded}/memory/",
        "project_files": ["CLAUDE.md", "AGENTS.md"],
        "settings_files": ["settings.json"],
        "never_read": [],
        "doc_sources": [],
        "default_limits": {"memory_index_max_lines": 200, "memory_index_max_bytes": 25000},
    }
    loc.update(extra or {})
    return write(os.path.join(tmp, "harness-test.md"), "# test harness\n\n```json locations\n" + json.dumps(loc) + "\n```\n")


def transcript(path, records):
    write(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))


def user(text, sid="s1", uuid="u1", ts="2026-01-02T03:04:05Z", **kw):
    r = {"type": "user", "sessionId": sid, "uuid": uuid, "timestamp": ts, "cwd": "/tmp/x", "entrypoint": "cli",
         "message": {"role": "user", "content": text}}
    r.update(kw)
    return r


def tmpdir():
    return tempfile.mkdtemp(prefix="mc-test-")


def limits(run_dir):
    import datetime
    write(os.path.join(run_dir, "limits.json"), json.dumps({"checked_on": datetime.date.today().isoformat(),
          "values": {"memory_index_max_lines": 200, "memory_index_max_bytes": 25000}, "sources": []}))
    return os.path.join(run_dir, "limits.json")
