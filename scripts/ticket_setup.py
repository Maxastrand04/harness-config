#!/usr/bin/env python3
"""Put a ticket's remote branch, draft ticket PR and comments in place.

usage: ticket_setup.py <issue> <branch>

Reuses every piece that exists, so a second run creates nothing twice. Never
touches a local branch or the working tree. Exits 0 when every piece is in
place, else prints the command that failed and exits 1.
"""

import json
import subprocess
import sys

_DRAFT_NOTE = ("> *Draft. Development history for this ticket collects in the comments below. "
               "The description is rewritten when the branch is ready.*")
_DECISIONS_HEADING = "## Decisions"
_USAGE = "usage: ticket_setup.py <issue> <branch>"


def _shell(command):
    """Run `command` and return the finished process, output as text."""
    return subprocess.run(command, capture_output=True, text=True)


def _first_line(text):
    return (text.strip().splitlines() or [""])[0]


def setup(issue, branch, run=_shell):
    """Put a ticket's remote branch, start commit, draft ticket PR and both
    comments in place. Reuses every piece that exists, and never touches the
    local checkout.

    Args:
        issue: The ticket's issue number.
        branch: The ticket branch.
        run: Takes a command list and returns a finished process.

    Returns:
        None when every piece is in place, else one line naming the failed
        command and the first line of its stderr.
    """

    def checked(*command):
        proc = run(list(command))
        if proc.returncode:
            name = " ".join(command[:3] if command[0] == "gh" else command[:2])
            raise RuntimeError(f"{name} failed: {_first_line(proc.stderr)}")
        return proc.stdout

    try:
        default = json.loads(checked("gh", "repo", "view", "--json", "defaultBranchRef"))[
            "defaultBranchRef"]["name"]
        _push_start_commit(checked, run, issue, branch, default)
        ticket = json.loads(checked("gh", "issue", "view", str(issue), "--json", "title,comments"))
        url = _open_ticket_pr(checked, issue, branch, default, ticket["title"])

        link = f"Ticket PR: {url}"
        if not any(c["body"].strip() == link for c in ticket["comments"]):
            checked("gh", "issue", "comment", str(issue), "--body", link)

        comments = json.loads(checked("gh", "pr", "view", url, "--json", "comments"))["comments"]
        if not any(c["body"].splitlines()[:1] == [_DECISIONS_HEADING] for c in comments):
            checked("gh", "pr", "comment", url, "--body", _DECISIONS_HEADING)
    except RuntimeError as error:
        return str(error)
    return None


def _push_start_commit(checked, run, issue, branch, default):
    """Give `origin/<branch>` its empty `chore: #<issue> start` commit, unless it holds one.

    Fetches origin with pruning first, so a branch deleted on origin counts as
    missing and the commit lands on `origin/<default>`. Pushes a commit object
    to the remote ref and leaves the local checkout alone.
    """
    checked("git", "fetch", "-q", "--prune", "origin")
    exists = not run(["git", "rev-parse", "--verify", "-q", f"origin/{branch}"]).returncode
    parent = f"origin/{branch}" if exists else f"origin/{default}"
    start = f"chore: #{issue} start"
    if start in checked("git", "log", "--format=%s", f"origin/{default}..{parent}").splitlines():
        return
    commit = checked("git", "commit-tree", f"{parent}^{{tree}}", "-p", parent,
                     "-m", start, "-m", f"Issue: #{issue}").strip()
    checked("git", "push", "-q", "origin", f"{commit}:refs/heads/{branch}")


def _open_ticket_pr(checked, issue, branch, default, title):
    """The URL of `branch`'s open PR, opening a draft ticket PR titled `title` when none is."""
    prs = json.loads(checked("gh", "pr", "list", "--head", branch,
                             "--state", "open", "--json", "number,url"))
    if prs:
        return prs[0]["url"]
    return checked("gh", "pr", "create", "--draft", "--head", branch, "--base", default,
                   "--title", title,
                   "--body", f"{_DRAFT_NOTE}\n\nCloses #{issue}\n").strip().splitlines()[-1]


def main(argv, run=_shell, out=sys.stdout):
    """Run `setup` and print its failure line, if any.

    Args:
        argv: The command-line arguments, `<issue>` and `<branch>`.
        run: Takes a command list and returns a finished process.
        out: Where to print.

    Returns:
        0 when every piece is in place, 1 on a failed command, 2 on a usage error.
    """
    if len(argv) != 2 or not argv[0].isdigit():
        print(_USAGE, file=out)
        return 2
    failure = setup(int(argv[0]), argv[1], run)
    if failure:
        print(failure, file=out)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
