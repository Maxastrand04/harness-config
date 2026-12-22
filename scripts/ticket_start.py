#!/usr/bin/env python3
"""Get a ticket ready for a run and check out its branch.

usage: ticket_start.py <ticket> [--branch <branch>]

<ticket> is `42`, `#42` or a GitHub issue URL. Runs ticket_gate.py and
ticket_setup.py, then checks the branch out and brings it up to date with
origin. Safe to run again. Prints the branch and exits 0. Otherwise prints why
not and exits non-zero. Stops before changing anything when tracked files have
uncommitted changes.
"""

import argparse
import pathlib
import re
import subprocess
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parent


def run(*command):
    """What `command` prints. Exits 1 naming the command when it fails."""
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode:
        error = (proc.stderr.strip().splitlines() or [""])[0]
        print(f"{' '.join(command[:3])} failed: {error}")
        sys.exit(1)
    return proc.stdout.strip()


def run_script(name, *args):
    """What a script beside this one prints. Exits with its output and code when it fails."""
    proc = subprocess.run([sys.executable, str(SCRIPTS / name), *args],
                          capture_output=True, text=True)
    if proc.returncode:
        print((proc.stdout + proc.stderr).strip())
        sys.exit(proc.returncode)
    return proc.stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("ticket")
    parser.add_argument("--branch")
    args = parser.parse_args()

    if run("git", "status", "--porcelain", "--untracked-files=no"):
        print("uncommitted changes. Commit or stash them first")
        sys.exit(1)

    named = ["--branch", args.branch] if args.branch else []
    branch = run_script("ticket_gate.py", args.ticket, *named)
    number = re.search(r"(\d+)/?$", args.ticket).group(1)
    run_script("ticket_setup.py", number, branch)

    run("git", "checkout", "-q", branch)
    run("git", "merge", "-q", "--ff-only", f"origin/{branch}")
    print(branch)


if __name__ == "__main__":
    main()
