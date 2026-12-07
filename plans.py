#!/usr/bin/env python3
"""Named, dated plans for the AI Project Manager.

A plan is a JSON file in  <repo>/plans/<slug>.json  carrying a `meta` block
(name, author, created, modified, status, board_id) alongside the
board/epics/stories that push_plan.py syncs to Trello. This module stamps the
metadata and finds plans by name — so plans are named, never overwritten, and
each remembers when it was made, last changed, and whether it's live on Trello.

    py plans.py list                     # every plan, newest first
    py plans.py stamp <file> [flags]     # refresh meta (created/modified/author)
    py plans.py path [name]              # absolute path of a plan (latest if none)

Flags for `stamp`:  --name "<name>"   --status draft|pushed|done   --board-id <id>

Timestamps come from the system clock; author from `git config user.email`.
Nothing here is hard-coded per machine.
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent
PLANS = REPO / "plans"
STATUSES = ("draft", "pushed", "done")


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s or "plan"


def author():
    """Who made the plan — read from git, so it's never guessed or hard-coded."""
    for key in ("user.email", "user.name"):
        try:
            v = subprocess.run(["git", "config", key], cwd=str(REPO),
                               capture_output=True, text=True, timeout=5
                               ).stdout.strip()
            if v:
                return v
        except Exception:
            pass
    return os.environ.get("USERNAME") or os.environ.get("USER") or ""


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(data, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def stamp(path, name=None, status=None, board_id=None):
    """Add or refresh a plan's `meta` block in place. `created` is set once and
    then preserved; `modified` is bumped every call; `author` filled if blank."""
    p = Path(path)
    data = load(p)
    m = data.get("meta")
    if not isinstance(m, dict):
        m = {}
    m["name"] = name or m.get("name") or data.get("board") or p.stem
    m["created"] = m.get("created") or now()
    m["modified"] = now()
    m["author"] = m.get("author") or author()
    if status:
        m["status"] = status
    else:
        m.setdefault("status", "draft")
    if board_id:
        m["board_id"] = board_id
    else:
        m.setdefault("board_id", data.get("board_id", ""))
    # keep meta as the first key for readability
    data = {"meta": m, **{k: v for k, v in data.items() if k != "meta"}}
    save(data, p)
    return data


def all_plans():
    """Every plan in plans/, newest-modified first, as (path, meta) pairs."""
    PLANS.mkdir(exist_ok=True)
    out = []
    for f in PLANS.glob("*.json"):
        try:
            d = load(f)
        except Exception:
            continue
        out.append((f, d.get("meta") or {}))
    out.sort(key=lambda t: t[1].get("modified", ""), reverse=True)
    return out


def latest():
    ps = all_plans()
    if ps:
        return ps[0][0]
    legacy = REPO / "loop" / "plan.json"   # pre-plans.py layout
    return legacy if legacy.exists() else None


def resolve(arg):
    """Turn a user argument (a path, a plan name/slug, or nothing) into a file.
    Nothing -> the most recently modified plan."""
    if not arg:
        return latest()
    p = Path(arg)
    if p.exists():
        return p
    cand = PLANS / (arg if arg.endswith(".json") else slugify(arg) + ".json")
    return cand if cand.exists() else None


def _parse_flags(args):
    out = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--name", "--status", "--board-id") and i + 1 < len(args):
            out[a.lstrip("-").replace("-", "_")] = args[i + 1]
            i += 2
        else:
            i += 1
    return out


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else "list"

    if cmd == "list":
        ps = all_plans()
        if not ps:
            print("No plans yet. /plan creates one in", PLANS)
            return
        print("%-30s %-7s %-16s %-16s %s"
              % ("file", "status", "created", "modified", "name"))
        for f, m in ps:
            print("%-30s %-7s %-16s %-16s %s"
                  % (f.name, m.get("status", "?"), m.get("created", "?"),
                     m.get("modified", "?"), m.get("name", "")))
        return

    if cmd == "stamp":
        if len(a) < 2:
            sys.exit("usage: py plans.py stamp <file> "
                     "[--name N] [--status S] [--board-id B]")
        stamp(a[1], **_parse_flags(a[2:]))
        print("stamped", a[1])
        return

    if cmd == "path":
        p = resolve(a[1] if len(a) > 1 else None)
        print(str(p) if p else "")
        return

    sys.exit("commands: list | stamp <file> [flags] | path [name]")


if __name__ == "__main__":
    main()
