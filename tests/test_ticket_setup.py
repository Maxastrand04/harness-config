import io
import unittest

from scripts import ticket_setup
from tests.fakes import DRAFT_NOTE, FakeGitHub

BRANCH = "7-add-thing"


def fresh(**kwargs):
    return FakeGitHub(number=7, branch=BRANCH, **kwargs)


class SetupPutsPiecesInPlaceTest(unittest.TestCase):
    def test_pushes_a_start_commit_to_a_missing_remote_branch(self):
        """A branch origin lacks gets an empty start commit pushed to it."""
        fake = fresh()
        self.assertIsNone(ticket_setup.setup(7, BRANCH, fake))
        self.assertEqual(["chore: #7 start"], fake.branch_subjects)
        pushes = [c for c in fake.calls if c[:2] == ["git", "push"]]
        self.assertEqual(["abc123:refs/heads/" + BRANCH], [c[-1] for c in pushes])

    def test_opens_a_draft_ticket_pr_when_none_is_open(self):
        """A branch with no open PR gets a draft PR that closes the issue."""
        fake = fresh()
        ticket_setup.setup(7, BRANCH, fake)
        creates = [c for c in fake.calls if c[:3] == ["gh", "pr", "create"]]
        self.assertEqual(1, len(creates))
        create = creates[0]
        self.assertIn("--draft", create)
        self.assertEqual("feat: Add thing", create[create.index("--title") + 1])
        self.assertEqual(f"{DRAFT_NOTE}\n\nCloses #7\n", create[create.index("--body") + 1])

    def test_links_the_pr_on_the_issue(self):
        """The issue gets one `Ticket PR:` comment holding the PR's URL."""
        fake = fresh()
        ticket_setup.setup(7, BRANCH, fake)
        self.assertEqual(["Ticket PR: https://github.com/o/r/pull/1"], fake.issue_comments)

    def test_posts_the_decisions_comment_on_the_pr(self):
        """The ticket PR gets a comment whose first line is `## Decisions`."""
        fake = fresh()
        ticket_setup.setup(7, BRANCH, fake)
        self.assertEqual(["## Decisions"], fake.pr_comments)

    def test_reuses_an_open_pr_and_adds_only_what_is_missing(self):
        """An open PR is reused, and only the missing comments are added."""
        pr = {"number": 1, "state": "OPEN", "url": "https://github.com/o/r/pull/1"}
        fake = fresh(prs=[pr], branch_subjects=["chore: #7 start"])
        ticket_setup.setup(7, BRANCH, fake)
        self.assertFalse([c for c in fake.calls if c[:3] == ["gh", "pr", "create"]])
        self.assertEqual(["Ticket PR: https://github.com/o/r/pull/1"], fake.issue_comments)
        self.assertEqual(["## Decisions"], fake.pr_comments)


class SetupRepeatsSafelyTest(unittest.TestCase):
    def test_a_second_run_creates_nothing(self):
        """Running setup twice pushes, opens and comments once."""
        fake = fresh()
        ticket_setup.setup(7, BRANCH, fake)
        ticket_setup.setup(7, BRANCH, fake)
        creating = [c for c in fake.calls
                    if c[:2] == ["git", "push"] or c[:3] in (["gh", "pr", "create"],
                                                              ["gh", "pr", "comment"],
                                                              ["gh", "issue", "comment"])]
        self.assertEqual(4, len(creating))
        self.assertEqual(1, len(fake.prs))
        self.assertEqual(1, len(fake.issue_comments))
        self.assertEqual(1, len(fake.pr_comments))


class SetupLeavesTheCheckoutAloneTest(unittest.TestCase):
    def test_runs_no_command_that_touches_a_local_branch_or_the_tree(self):
        """Setup never checks out, switches, commits, resets or branches locally."""
        fake = fresh()
        ticket_setup.setup(7, BRANCH, fake)
        banned = {"checkout", "switch", "commit", "reset", "branch", "merge", "rebase", "add", "stash"}
        for call in fake.calls:
            if call[0] == "git":
                self.assertNotIn(call[1], banned)
        pushes = [c for c in fake.calls if c[:2] == ["git", "push"]]
        self.assertTrue(pushes)
        for push in pushes:
            self.assertIn("refs/heads/", push[-1])


class SetupFailureTest(unittest.TestCase):
    def test_names_the_failed_command_and_stops(self):
        """A failing command comes back as one line naming it, with nothing after."""
        fake = fresh(fail=("gh", "pr", "create"))
        line = ticket_setup.setup(7, BRANCH, fake)
        self.assertIn("gh pr create", line)
        self.assertNotIn("\n", line)
        self.assertEqual([], fake.issue_comments)

    def test_main_prints_the_failed_command_and_exits_nonzero(self):
        """The command line prints the failure and exits non-zero."""
        out = io.StringIO()
        code = ticket_setup.main(["7", BRANCH], fresh(fail=("git", "push")), out)
        self.assertNotEqual(0, code)
        self.assertIn("git push", out.getvalue())

    def test_main_exits_zero_with_nothing_to_say_when_all_is_in_place(self):
        """A clean run exits zero."""
        code = ticket_setup.main(["7", BRANCH], fresh(), io.StringIO())
        self.assertEqual(0, code)


if __name__ == "__main__":
    unittest.main()
