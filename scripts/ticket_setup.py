#!/usr/bin/env python3
"""Put a ticket's remote branch, draft PR and decisions comment in place.

usage: ticket_setup.py <issue> <branch>

Reuses every piece that exists, so a second run creates nothing twice. Never
touches a local branch or the working tree. Exits 0 when every piece is in
place, else prints the command that failed and exits 1.
"""

import argparse
import json
import subprocess
import sys

DRAFT_NOTE = ("> *Draft. Development history for this ticket collects in the comments below. "
              "The description is rewritten when the branch is ready.*")
DECISIONS_HEADING = "## Decisions"


def run(*command):
    """What `command` prints. Exits 1 naming the command when it fails."""
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode:
        error = (proc.stderr.strip().splitlines() or [""])[0]
        print(f"{' '.join(command[:3])} failed: {error}")
        sys.exit(1)
    return proc.stdout.strip()


def push_start_commit(issue, branch, default):
    """Give the remote branch an empty start commit, since GitHub opens no PR without one.

    Pushes a commit object straight to the remote ref, so nothing local changes.
    """
    run("git", "fetch", "-q", "--prune", "origin")
    exists = run("git", "for-each-ref", f"refs/remotes/origin/{branch}")
    parent = f"origin/{branch}" if exists else f"origin/{default}"
    start = f"chore: #{issue} start"
    if start in run("git", "log", "--format=%s", f"origin/{default}..{parent}").splitlines():
        return
    commit = run("git", "commit-tree", f"{parent}^{{tree}}", "-p", parent,
                 "-m", start, "-m", f"Issue: #{issue}")
    run("git", "push", "-q", "origin", f"{commit}:refs/heads/{branch}")


def open_draft_pr(issue, branch, default):
    """The URL of the branch's open PR, opening a draft when there is none."""
    prs = json.loads(run("gh", "pr", "list", "--head", branch, "--state", "open", "--json", "url"))
    if prs:
        return prs[0]["url"]
    title = json.loads(run("gh", "issue", "view", str(issue), "--json", "title"))["title"]
    return run("gh", "pr", "create", "--draft", "--head", branch, "--base", default,
               "--title", title, "--body", f"{DRAFT_NOTE}\n\nCloses #{issue}\n").splitlines()[-1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("issue", type=int)
    parser.add_argument("branch")
    args = parser.parse_args()

    repo = json.loads(run("gh", "repo", "view", "--json", "defaultBranchRef"))
    default = repo["defaultBranchRef"]["name"]
    push_start_commit(args.issue, args.branch, default)
    url = open_draft_pr(args.issue, args.branch, default)
    comments = json.loads(run("gh", "pr", "view", url, "--json", "comments"))["comments"]
    if not any(c["body"].splitlines()[:1] == [DECISIONS_HEADING] for c in comments):
        run("gh", "pr", "comment", url, "--body", DECISIONS_HEADING)


if __name__ == "__main__":
    main()
