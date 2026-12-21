#!/usr/bin/env python3
"""A Claude Code PreToolUse hook that keeps a station off the project's records.

usage: records_guard.py [--allow-new-adr]

Reads the tool call as JSON on stdin. Blocks, by exiting 2 with the reason on
stderr, any Edit or Write that changes an existing file under docs/adr/ or
docs/pcr/, or creates a PCR. Creating an ADR is blocked too, unless the
station's hook was set up with --allow-new-adr. Bash commands that name either
folder and look like they write to it are blocked as well. That check is a
best guess, and pr-ticket's reviewer warning catches what slips past it.
Every other call passes silently with exit 0.
"""

import json
import os
import re
import subprocess
import sys

BLOCKED = 2
RECORDS = ("docs/adr/", "docs/pcr/")
FILE_TOOLS = ("Edit", "MultiEdit", "Write")
# A records folder named in a Bash command, with or without a trailing slash.
RECORDS_IN_COMMAND = re.compile(r"\bdocs/(adr|pcr)\b")
# A Bash command that names a records folder and does any of these may write to it.
BASH_WRITES = re.compile(
    r"\b(rm|mv|cp|tee|truncate|touch|ln|install|patch)\b|\bsed\s+-i|\bperl\s+-\w*i"
    r"|\bgit\s+(rm|mv|checkout|restore|apply|reset|stash)\b|>\s*\S*docs/(adr|pcr)\b")
# What a blocked station may still do, by whether it may add an ADR.
RULE = ("You may not add, delete or change ADRs or PCRs. They belong to the user. "
        "Put any disagreement with one in your result instead.")
RULE_NEW_ADR = ("You may add a new ADR with the Write tool, marked with the found status. "
                "You may not delete or change an existing ADR, or touch PCRs. They belong "
                "to the user. Put any disagreement with one in your result instead.")
BASH_HINT = ("If this command doesn't touch docs/adr/ or docs/pcr/, it is a false "
             "positive. Run it again as separate commands, one per call, and don't batch "
             "it with commands that name those folders.")


def block(reason, allow_new_adr, hint=""):
    rule = RULE_NEW_ADR if allow_new_adr else RULE
    print(" ".join(filter(None, (reason, rule, hint))), file=sys.stderr)
    sys.exit(BLOCKED)


def project_root(cwd):
    """$CLAUDE_PROJECT_DIR, else the git repo holding `cwd`, else `cwd`."""
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        return os.environ["CLAUDE_PROJECT_DIR"]
    top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True)
    return top.stdout.strip() if top.returncode == 0 else cwd


def record_path(path, cwd, root):
    """`path` relative to `root` when it lies under a records folder, else None."""
    full = os.path.realpath(os.path.join(cwd, path))
    relative = os.path.relpath(full, os.path.realpath(root)).replace(os.sep, "/")
    return relative if relative.startswith(RECORDS) else None


def check_file(call, cwd, allow_new_adr):
    path = call.get("tool_input", {}).get("file_path", "")
    root = project_root(cwd)
    record = record_path(path, cwd, root)
    if not record:
        return
    if os.path.exists(os.path.join(root, record)):
        block(f"{record} already exists.", allow_new_adr)
    if record.startswith("docs/pcr/"):
        block(f"{record} would be a new PCR.", allow_new_adr)
    if not allow_new_adr:
        block(f"{record} would be a new ADR.", allow_new_adr)


def check_bash(call, allow_new_adr):
    command = call.get("tool_input", {}).get("command", "")
    if RECORDS_IN_COMMAND.search(command) and BASH_WRITES.search(command):
        block("This command looks like it writes to docs/adr/ or docs/pcr/.", allow_new_adr,
              BASH_HINT)


def main():
    allow_new_adr = sys.argv[1:] == ["--allow-new-adr"]
    if sys.argv[1:] not in ([], ["--allow-new-adr"]):
        print("usage: records_guard.py [--allow-new-adr]", file=sys.stderr)
        sys.exit(1)
    call = json.load(sys.stdin)
    cwd = call.get("cwd") or os.getcwd()
    tool = call.get("tool_name")
    if tool in FILE_TOOLS:
        check_file(call, cwd, allow_new_adr)
    elif tool == "Bash":
        check_bash(call, allow_new_adr)


if __name__ == "__main__":
    main()
