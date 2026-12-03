#!/usr/bin/env python3
"""Sync an APPROVED plan (epics + stories) to a Trello board.

    py push_plan.py plan.json

Fully idempotent: safe to re-run every time plan.json changes. It matches
cards by title across ALL lanes and:
  - creates the board / standard lists / epic labels only if missing;
  - adds a card to 'To do' for any story that isn't on the board yet;
  - refreshes an existing card's description, epic label and Breakdown steps
    to match the plan (adds missing steps only - never deletes or unticks);
  - leaves a card's lane and ticked steps alone, so work already done survives.

So editing plan.json and pushing again updates the board in place; it never
duplicates a story. The board the agent works later = this same board.
Nothing here runs any work; it only keeps the approved cards in sync.
"""
import json
import os
import sys
from pathlib import Path

import trello

LISTS = ["Suggestions", "To do", "Doing", "Done", "Blocked"]


def ensure_board(plan):
    bid = plan.get("board_id") or os.environ.get("TRELLO_BOARD_ID")
    if bid:
        return bid
    name = plan.get("board", "AI Project Manager")
    org = plan.get("workspace") or os.environ.get("TRELLO_WORKSPACE") or None
    b = trello.create_board(name, org)
    print("created board:", name,
          ("in workspace " + org) if org else "(personal - no workspace set)",
          "->", b.get("shortUrl") or b["id"])
    print(">>> reuse it: add to secrets.env   TRELLO_BOARD_ID=%s" % b["id"])
    return b["id"]


def ensure_lists(bid):
    existing = {l["name"]: l for l in trello.board_lists(bid)}
    out = {}
    for i, name in enumerate(LISTS):
        if name in existing:
            out[name] = existing[name]["id"]
        else:
            l = trello.create_list(bid, name, str((i + 1) * 100))
            out[name] = l["id"]
            print("created list:", name)
    return out


def ensure_labels(bid, epics):
    existing = {l["name"]: l["id"]
                for l in trello.board_labels(bid) if l.get("name")}
    out = {}
    for e in epics:
        nm = e["name"]
        if nm in existing:
            out[nm] = existing[nm]
        else:
            lab = trello.create_label(bid, nm, e.get("color", "blue"))
            out[nm] = lab["id"]
            print("created epic label:", nm)
    return out


def card_desc(s):
    lines = []
    if s.get("goal"):
        lines += [s["goal"], ""]
    if s.get("criteria"):
        lines.append("## Acceptance criteria")
        lines += ["- [ ] %s" % c for c in s["criteria"]]
        lines.append("")
    if s.get("scope"):
        lines.append("## Scope - may touch")
        lines += ["- %s" % x for x in s["scope"]]
        lines.append("")
    if s.get("tools"):
        lines += ["## Tools", ", ".join(s["tools"]), ""]
    if s.get("no"):
        lines += ["## Guardrails", "do NOT: " + ", ".join(s["no"])]
    return "\n".join(lines).strip()


def index_cards(lists):
    # title -> existing card (first match wins), scanned across every lane
    idx = {}
    for name in LISTS:
        for c in trello.cards_in_list(lists[name]):
            idx.setdefault(c["name"], dict(c, lane=name))
    return idx


def breakdown_items(card_id):
    # the 'Breakdown' checklist and the set of step names already on it
    for cl in trello.card_checklists(card_id):
        if cl.get("name") == "Breakdown":
            return cl, {it["name"] for it in cl.get("checkItems", [])}
    return None, set()


def sync_steps(card_id, steps):
    # add any plan steps the card is missing; never remove or untick existing
    if not steps:
        return 0
    cl, have = breakdown_items(card_id)
    if cl is None:
        cl = trello.create_checklist(card_id, "Breakdown")
        have = set()
    added = 0
    for st in steps:
        if st not in have:
            trello.add_checkitem(cl["id"], st)
            added += 1
    return added


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: py push_plan.py plan.json")
    plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    bid = ensure_board(plan)
    lists = ensure_lists(bid)
    labels = ensure_labels(bid, plan.get("epics", []))
    existing = index_cards(lists)
    todo = lists["To do"]
    added = updated = unchanged = 0

    for s in plan.get("stories", []):
        title = s["title"]
        desc = card_desc(s)
        steps = s.get("steps") or []
        want_label = labels.get(s.get("epic"))
        cur = existing.get(title)

        if cur is None:                                   # brand-new story
            idl = [want_label] if want_label else None
            card = trello.create_card(todo, title, desc, idl)
            n = sync_steps(card["id"], steps)
            added += 1
            print("  + added:", title, ("(%d steps)" % n) if n else "")
            continue

        changed = False                                   # existing -> reconcile
        if desc.strip() != (cur.get("desc") or "").strip():
            trello.update_card(cur["id"], desc=desc)
            changed = True
        if want_label and want_label not in (cur.get("idLabels") or []):
            trello.add_label(cur["id"], want_label)
            changed = True
        if sync_steps(cur["id"], steps):
            changed = True
        if changed:
            updated += 1
            print("  ~ updated:", title, "(in %s)" % cur["lane"])
        else:
            unchanged += 1

    print("done - synced %d stories: %d new, %d updated, %d unchanged."
          % (added + updated + unchanged, added, updated, unchanged))


if __name__ == "__main__":
    main()
