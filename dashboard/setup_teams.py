#!/usr/bin/env python3
"""Guided Teams-alert setup — writes dashboard/teams_webhook.txt for you.

The webhook is personal (a flow in your own Microsoft tenant), so you create
it once in the browser. This script opens the page, walks you through it, takes
the URL you paste, and saves it. Leave it unset and Teams alerts are simply off.

    py dashboard/setup_teams.py
"""
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE / "teams_webhook.txt"
FLOW_URL = "https://make.powerautomate.com"

STEPS = """
=== Teams alert setup ===

A browser is opening to Power Automate. Build the flow there (not in the Teams
mini-designer — that one mangles the JSON):

  1. Create -> Instant cloud flow.
  2. Trigger: "When a Teams webhook request is received".
     Open its settings -> set "Who can trigger the flow?" to  Anyone.
  3. Add action: "Post card in a chat or channel"
       Post as:   Flow bot
       Post in:   Chat with Flow bot
       Recipient: your own email
       Adaptive Card: switch the box to expression and paste exactly:
          triggerBody()?['attachments']?[0]?['content']
  4. Save, then copy the trigger's generated HTTP POST URL.
"""


def main():
    print(STEPS)
    try:
        webbrowser.open(FLOW_URL)
    except Exception:
        print("(couldn't open a browser — go to", FLOW_URL, "yourself)")
    url = input("\nPaste the HTTP POST URL here: ").strip()
    if not url:
        print("Nothing pasted — Teams alerts stay off. Re-run any time.")
        return
    if not url.lower().startswith("http"):
        print("That doesn't look like a URL (should start with http). "
              "Nothing written.")
        return
    TARGET.write_text(
        "# Power Automate webhook for AI Project Manager block-alerts.\n"
        "# Written by setup_teams.py. Personal — never commit this file.\n"
        f"{url}\n",
        encoding="utf-8",
    )
    print(f"\nSaved to {TARGET}")
    print("Restart the dashboard server — it will print 'Teams alerts: on'.")


if __name__ == "__main__":
    main()
