#!/usr/bin/env python3
"""Check that a ticket can be worked on, and name its branch.

usage: ticket_gate.py <ticket> [--branch <branch>]

<ticket> is `42`, `#42` or a GitHub issue URL. Prints the branch and exits 0
when the ticket may go ahead. Otherwise prints one line saying why not and
exits 1. Changes nothing.
"""

import argparse
import json
import re
import subprocess
import sys


def gh(*args):
    """The parsed JSON a `gh` command prints. Exits 1 with its error when it fails."""
    proc = subprocess.run(["gh", *args], capture_output=True, text=True)
    if proc.returncode:
        error = (proc.stderr.strip().splitlines() or [""])[0]
        stop(f"gh {' '.join(args[:2])} failed: {error}")
    return json.loads(proc.stdout)


def stop(line):
    print(line)
    sys.exit(1)


def branch_from_ticket(body, title, number):
    """The branch named under the ticket's `## Branch`, else one made from its title."""
    section = re.search(r"^## Branch\s*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    code = section and re.search(r"`([^`]+)`", section.group(1))
    if code:
        return re.sub(r"<[^>]*>", str(number), code.group(1), count=1)
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\w+:\s*", "", title).lower()).strip("-")
    return f"{number}-{slug}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ticket")
    parser.add_argument("--branch")
    args = parser.parse_args()

    match = re.fullmatch(r"(?:#|https://github\.com/[^/]+/[^/]+/issues/)?(\d+)/?", args.ticket)
    if not match:
        stop(f"not an issue reference: {args.ticket!r}")
    number = int(match.group(1))

    issue = gh("issue", "view", str(number), "--json", "title,body")
    body = issue["body"]
    if re.search(r"^## Question\b", body, re.M) and not re.search(r"^## Spec\b", body, re.M):
        stop(f"#{number} is a question ticket. Nothing to implement.")

    branch = args.branch or branch_from_ticket(body, issue["title"], number)
    prs = gh("pr", "list", "--head", branch, "--state", "all", "--json", "number,state")
    by_state = {pr["state"]: pr["number"] for pr in prs}
    if "OPEN" not in by_state:
        if "MERGED" in by_state:
            stop(f"The PR for {branch} merged as #{by_state['MERGED']}. "
                 "More work needs a new ticket and branch.")
        if "CLOSED" in by_state:
            stop(f"The PR for {branch} was closed as #{by_state['CLOSED']}. "
                 "Reopen it or start a new ticket branch.")
    print(branch)


if __name__ == "__main__":
    main()
