"""A stateful stand-in for the `git` and `gh` calls the ticket scripts make."""

import json
import subprocess

DRAFT_NOTE = ("> *Draft. Development history for this ticket collects in the comments below. "
              "The description is rewritten when the branch is ready.*")


class FakeGitHub:
    """Answers each command from its own state and records every call in `calls`.

    `branch_subjects` is the newest-first list of commit subjects on
    `origin/<branch>`, or None when that branch does not exist.
    """

    def __init__(self, number=7, title="feat: Add thing", body="", labels=("effort:minor",),
                 issue_comments=(), prs=(), branch="7-add-thing", branch_subjects=None,
                 default="main", fail=None):
        self.number = number
        self.title = title
        self.body = body
        self.labels = list(labels)
        self.issue_comments = list(issue_comments)
        self.prs = [dict(pr) for pr in prs]
        self.pr_comments = []
        self.branch = branch
        self.branch_subjects = None if branch_subjects is None else list(branch_subjects)
        self.default = default
        self.fail = fail  # a command prefix, as a tuple, that exits 1
        self.calls = []

    def __call__(self, command):
        self.calls.append(list(command))
        if self.fail and tuple(command[:len(self.fail)]) == tuple(self.fail):
            return self._done(1, "", f"{' '.join(self.fail)} exploded\nmore detail")
        handler = self._handlers().get(tuple(command[:3])) or self._handlers().get(tuple(command[:2]))
        if handler is None:
            return self._done(1, "", f"unexpected command {command}")
        return handler(command)

    def _handlers(self):
        return {
            ("gh", "issue", "view"): self._issue_view,
            ("gh", "issue", "comment"): self._issue_comment,
            ("gh", "pr", "list"): self._pr_list,
            ("gh", "pr", "create"): self._pr_create,
            ("gh", "pr", "view"): self._pr_view,
            ("gh", "pr", "comment"): self._pr_comment,
            ("gh", "repo", "view"): lambda c: self._done(0, json.dumps({"defaultBranchRef": {"name": self.default}})),
            ("git", "fetch"): lambda c: self._done(0),
            ("git", "rev-parse"): self._rev_parse,
            ("git", "log"): self._log,
            ("git", "commit-tree"): lambda c: self._done(0, "abc123\n"),
            ("git", "push"): self._push,
        }

    @staticmethod
    def _done(code, out="", err=""):
        return subprocess.CompletedProcess([], code, out, err)

    def _issue_view(self, command):
        data = {"number": self.number, "title": self.title, "body": self.body,
                "labels": [{"name": name} for name in self.labels],
                "comments": [{"body": body} for body in self.issue_comments]}
        return self._done(0, json.dumps(data))

    def _issue_comment(self, command):
        self.issue_comments.append(command[command.index("--body") + 1])
        return self._done(0)

    def _pr_list(self, command):
        return self._done(0, json.dumps([pr for pr in self.prs if self._wanted(command, pr)]))

    @staticmethod
    def _wanted(command, pr):
        state = command[command.index("--state") + 1]
        return state == "all" or pr["state"].lower() == state

    def _pr_create(self, command):
        url = f"https://github.com/o/r/pull/{len(self.prs) + 1}"
        self.prs.append({"number": len(self.prs) + 1, "state": "OPEN", "url": url,
                         "body": command[command.index("--body") + 1],
                         "title": command[command.index("--title") + 1]})
        return self._done(0, f"{url}\n")

    def _pr_view(self, command):
        return self._done(0, json.dumps({"comments": [{"body": b} for b in self.pr_comments]}))

    def _pr_comment(self, command):
        self.pr_comments.append(command[command.index("--body") + 1])
        return self._done(0)

    def _rev_parse(self, command):
        exists = self.branch_subjects is not None and command[-1] == f"origin/{self.branch}"
        return self._done(0 if exists or command[-1] == f"origin/{self.default}" else 1)

    def _log(self, command):
        if self.branch_subjects is None:
            # A range off the default branch has no commits to list. A bare branch is missing.
            return self._done(0) if ".." in command[-1] else self._done(1, "", "bad revision")
        return self._done(0, "\n".join(self.branch_subjects))

    def _push(self, command):
        self.branch_subjects = [f"chore: #{self.number} start"]
        return self._done(0)
