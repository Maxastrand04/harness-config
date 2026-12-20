#!/usr/bin/env python3
"""Check a ticket from GitHub and git before any model runs.

usage: ticket_gate.py <ticket> [--branch <branch>]

Prints `Level` and `Branch` and exits 0 when the ticket may go ahead.
Otherwise prints one line saying why not and exits 1. Reads GitHub and git,
and changes nothing in either.
"""

import json
import re
import subprocess
import sys
from dataclasses import dataclass

# The leg word a branch's newest commit carries, to the phrase and station reported for it.
_LEG_LABELS = {
    "architect red": ("red", "architect-ticket"),
    "implement green": ("green", "implement-ticket"),
    "refactor": ("refactor", "refactor-ticket"),
    "regression": ("regression", "refactor-ticket"),
    "spec gap": ("spec gap", "refactor-ticket"),
    "module halt": ("module halt", "refactor-ticket"),
    "code break": ("code break", "refactor-ticket"),
    "tidy and fold": ("tidy and fold", "unit-test-ticket"),
    "red": ("red", "execute-ticket"),
    "green": ("green", "execute-ticket"),
    "work before review": ("work before review", "review-diff"),
    "smells and records": ("smells and records", "review-diff"),
    "spec drift": ("spec drift", "review-diff"),
}


@dataclass(frozen=True)
class Gate:
    """What the gate found about one ticket. `stop` is None when it may go ahead,
    else the one line to print, and `level` and `branch` may then be empty."""

    issue: int
    level: str  # "minor", "medium" or "major"
    branch: str  # "<N>-<slug>"
    stop: str | None


def _shell(command):
    """Run `command` and return the finished process, output as text."""
    return subprocess.run(command, capture_output=True, text=True)


def _first_line(text):
    return (text.strip().splitlines() or [""])[0]


def _ticket_number(ticket):
    match = re.fullmatch(r"#?(\d+)", ticket) or re.fullmatch(
        r"https://github\.com/[^/]+/[^/]+/issues/(\d+)/?", ticket)
    return int(match.group(1)) if match else None


def _branch_from_ticket(body, title, number):
    section = re.search(r"^## Branch\s*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    code = section and re.search(r"`([^`]+)`", section.group(1))
    if code:
        return re.sub(r"<[^>]*>", str(number), code.group(1), count=1)
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\w+:\s*", "", title).lower()).strip("-")
    return f"{number}-{slug}"


def gate(ticket, branch=None, run=_shell):
    """Check a ticket from GitHub and git before any model runs, so one that
    can't go ahead stops at no cost. Reads only, and changes nothing.

    Args:
        ticket: `42`, `#42` or a GitHub issue URL.
        branch: The branch the caller named, or None to take the ticket's own.
        run: Takes a command list and returns a finished process.

    Returns:
        A Gate with the level and branch, its `stop` the line to print when the
        ticket can't go ahead.
    """
    number = _ticket_number(ticket)
    if number is None:
        return Gate(0, "", "", f"not an issue reference: {ticket!r}")

    def stopped(line):
        return Gate(number, "", "", line)

    def failed(command, proc):
        name = " ".join(command[:3] if command[0] == "gh" else command[:2])
        return stopped(f"{name} failed: {_first_line(proc.stderr)}")

    command = ["gh", "issue", "view", str(number), "--json", "number,title,body,labels"]
    proc = run(command)
    if proc.returncode:
        return failed(command, proc)
    issue = json.loads(proc.stdout)
    body, title = issue.get("body") or "", issue.get("title") or ""
    efforts = [label["name"].split(":", 1)[1] for label in issue.get("labels", [])
               if label["name"].startswith("effort:")]
    if "trivial" in efforts:
        return stopped("This ticket is labelled trivial because no test covers it. "
                       "Run a supervised session instead.")
    level = next((e for e in efforts if e in ("minor", "medium", "major")), "")
    if not level:
        return stopped(f"#{number} has no effort label. Label it per ticket-shapes.md and start again.")
    if re.search(r"^## Question\b", body, re.M) and not re.search(r"^## Spec\b", body, re.M):
        return stopped(f"#{number} is a question ticket. Nothing to implement.")

    if branch is None:
        branch = _branch_from_ticket(body, title, number)
    command = ["gh", "pr", "list", "--head", branch, "--state", "all", "--json", "number,state,url"]
    proc = run(command)
    if proc.returncode:
        return failed(command, proc)
    prs = json.loads(proc.stdout)
    if not any(pr["state"] == "OPEN" for pr in prs):
        for pr in prs:
            if pr["state"] == "MERGED":
                return stopped(f"The PR for {branch} merged as #{pr['number']}. "
                               "More work needs a new ticket and branch.")
        for pr in prs:
            if pr["state"] == "CLOSED":
                return stopped(f"The PR for {branch} was closed as #{pr['number']}. "
                               "Reopen it or start a new ticket branch.")

    command = ["git", "fetch", "-q", "origin"]
    proc = run(command)
    if proc.returncode:
        return failed(command, proc)
    if run(["git", "rev-parse", "--verify", "-q", f"origin/{branch}"]).returncode:
        return Gate(number, level, branch, None)
    command = ["git", "log", "--format=%s", f"origin/{branch}"]
    proc = run(command)
    if proc.returncode:
        return failed(command, proc)
    subjects = proc.stdout.splitlines()
    start = f"chore: #{number} start"
    if start in subjects and subjects.index(start) > 0:
        match = re.match(rf"\w+: #{number} (.+)$", subjects[0])
        label = _LEG_LABELS.get(match.group(1)) if match else None
        leg = f"{label[0]}, by `{label[1]}`" if label else "an unknown leg"
        return stopped(f"#{number}'s branch already reached {leg}. "
                       "tdd-ticket doesn't resume an interrupted run.")
    return Gate(number, level, branch, None)


def main(argv, run=_shell, out=sys.stdout):
    """Print the gate's verdict to `out`, the level and branch or one line saying
    why the ticket can't go ahead.

    Args:
        argv: The command-line arguments, `<ticket>` and optionally `--branch <branch>`.
        run: Takes a command list and returns a finished process.
        out: Where to print.

    Returns:
        0 when the ticket may go ahead, 1 when it may not, 2 on a usage error.
    """
    branch = None
    args = list(argv)
    if "--branch" in args:
        at = args.index("--branch")
        if at + 1 >= len(args):
            print("usage: ticket_gate.py <ticket> [--branch <branch>]", file=out)
            return 2
        branch = args[at + 1]
        del args[at:at + 2]
    if len(args) != 1:
        print("usage: ticket_gate.py <ticket> [--branch <branch>]", file=out)
        return 2
    result = gate(args[0], branch, run)
    if result.stop:
        print(result.stop, file=out)
        return 1
    print(f"Level     {result.level}", file=out)
    print(f"Branch    {result.branch}", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
