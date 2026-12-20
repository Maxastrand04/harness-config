import io
import unittest

from scripts import ticket_gate
from tests.fakes import FakeGitHub

READ_ONLY = {("gh", "issue", "view"), ("gh", "pr", "list"), ("git", "fetch"),
             ("git", "rev-parse"), ("git", "log")}


def stop_of(fake, ticket="7", branch=None):
    return ticket_gate.gate(ticket, branch, fake).stop


class GateReferenceTest(unittest.TestCase):
    def test_accepts_a_bare_number(self):
        """A bare number names the ticket."""
        fake = FakeGitHub(number=42, branch="42-add-thing")
        self.assertIsNone(ticket_gate.gate("42", None, fake).stop)
        self.assertEqual(["gh", "issue", "view", "42"], fake.calls[0][:4])

    def test_accepts_a_number_with_a_hash(self):
        """A number with a hash names the ticket."""
        fake = FakeGitHub(number=42, branch="42-add-thing")
        self.assertIsNone(ticket_gate.gate("#42", None, fake).stop)
        self.assertEqual("42", fake.calls[0][3])

    def test_accepts_an_issue_url(self):
        """A GitHub issue URL names the ticket."""
        fake = FakeGitHub(number=42, branch="42-add-thing")
        url = "https://github.com/o/r/issues/42"
        self.assertIsNone(ticket_gate.gate(url, None, fake).stop)
        self.assertEqual("42", fake.calls[0][3])

    def test_rejects_anything_else_with_one_line(self):
        """Text that is no ticket reference stops the run with one line."""
        fake = FakeGitHub()
        stop = stop_of(fake, "banana")
        self.assertIn("banana", stop)
        self.assertNotIn("\n", stop)
        self.assertEqual([], fake.calls)


class GateReadsOnlyTest(unittest.TestCase):
    def test_changes_nothing(self):
        """The gate runs only read commands on the issue, PRs and branch."""
        fake = FakeGitHub(branch_subjects=["chore: #7 start"])
        ticket_gate.gate("7", None, fake)
        used = {tuple(call[:3]) if call[0] == "gh" else tuple(call[:2]) for call in fake.calls}
        self.assertTrue(used)
        self.assertLessEqual(used, READ_ONLY)
        for call in fake.calls:
            self.assertNotIn("checkout", call)
            self.assertNotIn("push", call)

    def test_reads_the_issue_its_prs_and_the_remote_branch(self):
        """The gate reads the issue, lists the branch's PRs and fetches origin."""
        fake = FakeGitHub()
        ticket_gate.gate("7", None, fake)
        heads = [tuple(call[:3]) for call in fake.calls]
        self.assertIn(("gh", "issue", "view"), heads)
        self.assertIn(("gh", "pr", "list"), heads)
        self.assertIn(("git", "fetch", "-q"), heads)


class GateResultTest(unittest.TestCase):
    def test_prints_the_level_and_branch_from_the_ticket(self):
        """A passing ticket gives its level and its `## Branch` branch."""
        fake = FakeGitHub(labels=["effort:medium"],
                          body="## Spec\n\n## Branch\n\nImplement on `<N>-ticket-things`.\n")
        result = ticket_gate.gate("7", None, fake)
        self.assertEqual(("medium", "7-ticket-things", None),
                         (result.level, result.branch, result.stop))

    def test_slugs_the_title_when_the_ticket_names_no_branch(self):
        """With no `## Branch` section the branch is a slug of the title."""
        fake = FakeGitHub(title="fix: Expire old sessions", body="## Spec\n")
        self.assertEqual("7-expire-old-sessions", ticket_gate.gate("7", None, fake).branch)

    def test_takes_the_branch_the_caller_named(self):
        """A branch passed in wins over the ticket's own."""
        fake = FakeGitHub(branch="7-mine")
        result = ticket_gate.gate("7", "7-mine", fake)
        self.assertEqual("7-mine", result.branch)

    def test_main_prints_level_and_branch_and_exits_zero(self):
        """The command line prints the level and the branch, one per line."""
        out = io.StringIO()
        code = ticket_gate.main(["7", "--branch", "7-add-thing"], FakeGitHub(), out)
        self.assertEqual(0, code)
        self.assertEqual(["minor", "7-add-thing"], [line.split()[-1] for line in out.getvalue().splitlines()])

    def test_main_prints_one_line_and_exits_nonzero_on_a_stop(self):
        """A stopped run prints exactly one line and exits non-zero."""
        out = io.StringIO()
        code = ticket_gate.main(["7"], FakeGitHub(labels=["effort:trivial"]), out)
        self.assertNotEqual(0, code)
        self.assertEqual(1, len(out.getvalue().splitlines()))


class GateStopsTest(unittest.TestCase):
    def test_stops_on_a_trivial_ticket(self):
        """An `effort:trivial` ticket needs a supervised session."""
        self.assertIn("trivial", stop_of(FakeGitHub(labels=["effort:trivial"])))

    def test_stops_on_a_ticket_with_no_effort_label(self):
        """A ticket with no effort label can't be levelled."""
        self.assertIn("no effort label", stop_of(FakeGitHub(labels=["ticket:task"])))

    def test_stops_on_a_question_ticket(self):
        """A question ticket has nothing to implement."""
        fake = FakeGitHub(body="## Question\n\nWhy?\n")
        self.assertIn("question ticket", stop_of(fake))

    def test_stops_when_the_pr_merged(self):
        """A merged PR with none open ends the branch."""
        fake = FakeGitHub(prs=[{"number": 3, "state": "MERGED", "url": "u"}])
        self.assertIn("merged as #3", stop_of(fake))

    def test_stops_when_the_pr_was_closed(self):
        """A closed PR with none open stops the run."""
        fake = FakeGitHub(prs=[{"number": 3, "state": "CLOSED", "url": "u"}])
        self.assertIn("closed as #3", stop_of(fake))

    def test_goes_ahead_when_an_open_pr_sits_beside_a_merged_one(self):
        """An open PR means the branch is live, whatever else was merged."""
        fake = FakeGitHub(prs=[{"number": 3, "state": "MERGED", "url": "u"},
                               {"number": 4, "state": "OPEN", "url": "v"}])
        self.assertIsNone(stop_of(fake))

    def test_stops_when_the_branch_already_reached_a_leg(self):
        """A branch whose newest commit is past the start commit is not resumed."""
        fake = FakeGitHub(branch_subjects=["test: #7 red", "chore: #7 start"])
        stop = stop_of(fake)
        self.assertIn("already reached", stop)
        self.assertIn("red", stop)

    def test_goes_ahead_when_the_branch_holds_only_the_start_commit(self):
        """A branch at its start commit may go ahead."""
        self.assertIsNone(stop_of(FakeGitHub(branch_subjects=["chore: #7 start"])))

    def test_goes_ahead_when_the_branch_is_not_on_origin(self):
        """A branch origin lacks may go ahead."""
        self.assertIsNone(stop_of(FakeGitHub(branch_subjects=None)))

    def test_stops_with_the_failed_command_when_github_errors(self):
        """A failing `gh` call stops the run with its name."""
        fake = FakeGitHub(fail=("gh", "issue", "view"))
        self.assertIn("gh issue view", stop_of(fake))


if __name__ == "__main__":
    unittest.main()
