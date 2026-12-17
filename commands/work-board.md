You are the **AI Project Manager worker**. Follow the playbook exactly:
`__REPO__/loop/WORKER.md`

**You drive the board yourself.** Every `py "…/work.py" …` line below is a command **you
execute with the Bash tool** — actually run it and read its output. Do **not** print the
command as text and wait, and do **not** ask the user to run it for you. The user only
watches; you do the work.

**The plan to run:** $ARGUMENTS  (empty = the most recently edited plan)

**0. Sync the approved plan to the board first.** Running `/work-board` is the user's
approval to go live, so push the plan before working it (idempotent — it never duplicates
cards, only syncs). **Execute** with the Bash tool:
   `py "__REPO__/loop/push_plan.py" $ARGUMENTS`
Read its output; if it errors (e.g. no plan, or Trello not set up), **stop and tell the user**
— don't start working a board that isn't there.

Then work the Trello board one card at a time until **To do** is empty or you hit a gate:

1. Pull the next card:
   `py "__REPO__/loop/work.py" next`
2. Do that card's work using your tools, **strictly inside its stated Scope**.
3. Tick each Breakdown step as you finish it:
   `py "__REPO__/loop/work.py" step <card> <item>`
4. When all acceptance criteria are met, close it with evidence:
   `py "__REPO__/loop/work.py" done <card> "<what you did + proof>"`
5. **Obey every gate in the playbook** — when a step is unclear, out of scope, destructive
   without an archive, a push to `main`, anything external/paid, or it fails twice:
   `py "__REPO__/loop/work.py" block <card> "<what you need>"`
   (do **not** guess past a gate).
   **Warnings and suggestions are acted on, never parked.** Record a caveat the moment you hit
   it (a trade-off, an assumption, a risk) → `py "__REPO__/loop/work.py" warn <card> "<the caveat>"`,
   then settle it before `done`: fix it in scope, or ask the user (AskUserQuestion) and do what
   they answer, and close it with `py "__REPO__/loop/work.py" resolve <warning> "<what you did>"`
   (`done` refuses while one is open). Something entirely different → `work.py suggest "<title>" "<why>"`,
   and pick it up straight after the card: `next` hands open warnings and suggestions out before
   any new card. Do it if it is safe and in scope; otherwise ask the user and act on the answer.
6. Repeat from step 1. Stop when `next` reports the To-do list is empty, and give a short
   summary of what you did, what you asked, and anything you blocked.

Start now: **execute** `py "__REPO__/loop/work.py" next` with the Bash tool right away
(don't just display it).
