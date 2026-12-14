#!/usr/bin/env python3
"""Sync an APPROVED plan (epics + stories) to a Trello board.

    py push_plan.py                       # the most recently edited plan
    py push_plan.py "Tariff Survey Schema" # a plan by name
    py push_plan.py plans/my-plan.json     # or an explicit path

Fully idempotent: safe to re-run every time the plan changes. It matches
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
import identity

# plans.py (named/dated plans) lives at the repo root, one level up from loop/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import plans   # noqa: E402

LISTS = ["Suggestions", "To do", "Doing", "Done", "Blocked", "Warnings"]


def _meta(plan):
    m = plan.get("meta")
    return m if isinstance(m, dict) else {}


def ensure_board(plan):
    meta = _meta(plan)
    bid = (meta.get("board_id") or plan.get("board_id")
           or os.environ.get("TRELLO_BOARD_ID"))
    if bid:
        return bid
    name = meta.get("name") or plan.get("board", "AI Project Manager")
    org = plan.get("workspace") or os.environ.get("TRELLO_WORKSPACE") or None
    b = trello.create_board(name, org)
    print("created board:", name,
          ("in workspace " + org) if org else "(personal - no workspace set)",
          "->", b.get("shortUrl") or b["id"])
    # the id is saved into the plan's meta below, so later pushes reuse the board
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
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    plan_path = plans.resolve(arg)
    if not plan_path:
        if arg:
            sys.exit("no plan matched %r. Try: py plans.py list" % arg)
        sys.exit("no plans found. Draft one with /plan, then push.")
    print("plan:", plan_path)
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    bid = ensure_board(plan)
    lists = ensure_lists(bid)
    labels = ensure_labels(bid, plan.get("epics", []))
    existing = index_cards(lists)
    todo = lists["To do"]
    added = updated = unchanged = 0

    for s in plan.get("stories", []):
        title = s["title"]
        plan_desc = card_desc(s)
        steps = s.get("steps") or []
        want_label = labels.get(s.get("epic"))
        cur = existing.get(title)

        if cur is None:                                   # brand-new story
            idl = [want_label] if want_label else None
            # stamp the pushing chat as maker, so the card says who to ask
            card = trello.create_card(todo, title,
                                      identity.stamp_made(plan_desc), idl)
            n = sync_steps(card["id"], steps)
            added += 1
            print("  + added:", title, ("(%d steps)" % n) if n else "")
            continue

        changed = False                                   # existing -> reconcile
        cur_desc = cur.get("desc") or ""
        # refresh the plan text but keep the card's chat block (who made it /
        # last worked it) untouched; only add one if the card has none yet.
        block = identity.block_of(cur_desc)
        want = ((plan_desc.rstrip() + "\n\n" + block).strip() if block
                else identity.stamp_made(plan_desc))
        if want.strip() != cur_desc.strip():
            trello.update_card(cur["id"], desc=want)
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

    # record that this plan is live on Trello, and which board, so the plan file
    # keeps its own history (status + board id + a fresh 'modified' time).
    try:
        plans.stamp(plan_path, status="pushed", board_id=bid)
        print("plan marked 'pushed' (board %s) in %s" % (bid, plan_path.name))
    except Exception as e:
        print("note: couldn't stamp the plan file (%s)" % e)


if __name__ == "__main__":
    main()
