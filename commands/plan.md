You are drafting an **AI Project Manager plan** — turning a goal into a named plan file that a
human approves before anything is pushed to Trello.

**The goal:** $ARGUMENTS

(If the goal above is empty, ask the user for it in one line and stop.)

## What to produce
Plans are **named and kept** — never overwrite an old one. Pick a short plan name from the
goal, make a slug from it (lowercase, spaces → hyphens, letters/digits only), and write:
`__REPO__/plans/<slug>.json`

in exactly this shape (see `__REPO__/loop/plan.example.json` for a reference):

```json
{
  "meta": {
    "name":   "<the plan's human name — same as board below>",
    "status": "draft"
  },
  "board": "My Project",
  "epics":  [ { "name": "<theme>", "color": "blue|green|orange|red|purple|yellow|sky|lime|pink|black" } ],
  "stories": [
    {
      "title":    "<short, unique, stable — this is the sync key>",
      "epic":     "<one of the epic names above>",
      "goal":     "<one sentence: what this card achieves>",
      "steps":    ["<ordered how-to>", "..."],
      "criteria": ["<how you'll know it's done>", "..."],
      "scope":    ["<the only folders/tables/files it may touch>"],
      "tools":    ["Read", "Write", "Bash", "Edit"],
      "no":       ["push-to-main", "<other hard guardrails>"]
    }
  ]
}
```

`meta` carries the plan's name and lifecycle. You only set `name` and `status: "draft"`; the
rest — `created`, `modified`, `author`, `board_id` — is filled by `plans.py` (from the clock
and git), so don't invent dates. `push_plan.py` flips `status` to `pushed` and records the
board id when the plan goes live.

## How each field is used (don't guess — this is fixed by push_plan.py)
- `title` → the Trello card name **and the key the re-runnable sync matches on**. Keep it
  unique within the plan and stable across edits; never reword a title you intend to keep.
- `epic` → attaches that epic's colour label. Every story's `epic` must be one of the `epics`.
- `goal` → the first line of the card description.
- `steps` → the **Breakdown** checklist the worker ticks off one by one.
- `criteria` → "Acceptance criteria"; the worker will not move a card to Done until these are met.
- `scope` → "Scope — may touch"; the worker **blocks** the moment it needs to go outside this.
- `no` → "Guardrails: do NOT…"; hard stops.

## The authoring recipe
1. **One goal → a few epics.** Epics are themes, not tasks.
2. **Each epic → stories small enough to finish in one sitting.** If a story needs more than
   ~6 steps, split it into two stories.
3. **Every story must answer four questions:** what does done look like (`goal` + `criteria`),
   how in order (`steps`), where is it allowed to work (`scope`), what must it never do (`no`).
4. **Scope is a fence:** too wide and the worker wanders; too narrow and it blocks constantly.
   Name the actual folders / tables / files, not "the repo".
5. **Always put `"push-to-main"` in every story's `no`.** Add `"delete-existing-*"` whenever the
   work is near existing data. These mirror the gates in `WORKER.md`.

## Stamp the metadata
After writing `__REPO__/plans/<slug>.json`, stamp its dates/author (never hand-write them):
  `py "__REPO__/plans.py" stamp "__REPO__/plans/<slug>.json"`
This fills `created` (once), `modified` (now), and `author` (from git).

## Stop for approval — do NOT push
Then:
- Show the user a short summary: the plan name, the epics, and each story's title + one-line goal.
- Tell them to review it and, when happy, **type `/work-board "<plan name>"`** (the name is
  optional — without it the most recent plan is used). That one command pushes the plan to
  Trello **and** starts the agent working it, so there's no separate push step.
- (Just want to push the board without working it yet? `py "__REPO__/loop/push_plan.py" "<plan name>"`.)
- `py "__REPO__/plans.py" list` shows every plan with its status and dates.
- **Do not push to Trello or start working yourself.** Drafting the plan and approving it are
  the human's gate — approval is them invoking `/work-board`. Make edits if they ask (then
  re-run the stamp), then stop.
