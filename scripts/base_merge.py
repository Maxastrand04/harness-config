#!/usr/bin/env python3
"""Merge the ticket PR's base branch into the current ticket branch and push it.

usage: base_merge.py

A station's session runs it from its checkout once its work is pushed. The
issue number comes from the branch name, and the base is the open PR's base
branch, else the default branch.

Exits 0 when the branch already holds the base, or after merging and pushing.
Exits 1 with one line saying why on uncommitted or unpushed work, or a failed
command. On a conflict it leaves the merge in progress, prints the conflicting
files and exits 1. Resolve them, `git add` them, then run it again to commit
the merge and push.
"""

import json
import re
import subprocess
import sys


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def run(*command):
    """What `command` prints. Exits 1 naming the command when it fails."""
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode:
        stop(f"{' '.join(command[:3])} failed: {first_line(proc.stderr)}")
    return proc.stdout.strip()


def first_line(text):
    return (text.strip().splitlines() or [""])[0]


def stop(line):
    print(line)
    sys.exit(1)


def base_branch(branch):
    """The open ticket PR's base, else the repo's default branch."""
    prs = json.loads(run("gh", "pr", "list", "--head", branch, "--state", "open",
                         "--json", "baseRefName"))
    if prs:
        return prs[0]["baseRefName"]
    repo = json.loads(run("gh", "repo", "view", "--json", "defaultBranchRef"))
    return repo["defaultBranchRef"]["name"]


def conflicted_files():
    return run("git", "diff", "--name-only", "--diff-filter=U").splitlines()


def push(branch):
    run("git", "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
    print(f"merged and pushed {branch}")


def finish_merge(branch):
    """Commit and push a merge the session has resolved."""
    files = conflicted_files()
    if files:
        stop_on_conflict(files)
    run("git", "commit", "-q", "--no-edit")
    push(branch)


def stop_on_conflict(files):
    print("the merge conflicts in these files. Resolve them, `git add` them, "
          "then run base_merge.py again:")
    print("\n".join(files))
    sys.exit(1)


def main():
    if len(sys.argv) != 1:
        stop("usage: base_merge.py")
    branch = run("git", "rev-parse", "--abbrev-ref", "HEAD")
    number = re.match(r"\d+", branch)
    if not number:
        stop(f"branch {branch!r} doesn't start with an issue number")

    if git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0:
        finish_merge(branch)
        return

    run("git", "fetch", "-q", "origin")
    if run("git", "status", "--porcelain", "--untracked-files=no"):
        stop("uncommitted changes. Commit and push them first")
    remote = git("rev-parse", "-q", "--verify", f"origin/{branch}").stdout.strip()
    if not remote:
        stop(f"origin/{branch} doesn't exist. Push the branch first")
    if run("git", "rev-parse", "HEAD") != remote:
        stop(f"HEAD is not origin/{branch}. Push or pull first")

    base = base_branch(branch)
    behind = git("merge-base", "--is-ancestor", f"origin/{base}", "HEAD")
    if behind.returncode == 0:
        print(f"{branch} already holds {base}")
        return
    if behind.returncode != 1:
        stop(f"git merge-base failed: {first_line(behind.stderr)}")

    merge = git("merge", "--no-ff", "-m", f"chore: #{number.group()} merge {base}", f"origin/{base}")
    if merge.returncode:
        files = conflicted_files()
        if files:
            stop_on_conflict(files)
        git("merge", "--abort")
        stop(f"git merge failed: {first_line(merge.stderr or merge.stdout)}")
    push(branch)


if __name__ == "__main__":
    main()
