#!/usr/bin/env python3
"""Read a commit's CI results from GitHub. No extra packages. Needs `gh`, signed in.

Run it from inside the repo whose CI it reads, as `python3 ~/.config/harness/scripts/ci.py`.
It reads GitHub through `gh api`, using the commit's check runs, and never
runs a test itself.

    ci.py checks <commit> [--poll SECONDS]

Waits, with no time limit, until no check run on <commit> is still queued or
in progress, reading again every SECONDS, 30 by default. Then prints one line
per check run, `<result> <name>`, sorted by name, where <result> is:

    pass     the run concluded `success`
    fail     it concluded `failure`, `timed_out`, `cancelled`,
             `action_required` or `startup_failure`
    skipped  it concluded `skipped` or `neutral`

<commit> is anything `git rev-parse` resolves in the current repo, such as
`HEAD` or a short sha, and the script sends GitHub the full sha.

Exit codes:

    0  every check run passed or was skipped
    1  at least one check run failed
    2  bad arguments, or <commit> doesn't resolve. A message goes to stderr.
    3  the commit has no check runs at all. Prints nothing and returns at
       once, without waiting, since a commit CI never ran on has nothing to
       wait for.
    4  a `gh` call failed. Stderr names the call and gh's first error line.

    ci.py tests <commit> <name>... [--poll SECONDS]

Waits as `checks` does, then reads the job log of every check run on <commit>
and prints one line per <name>, in the order given, `<status> <name>`:

    passed   some log line reports the test passing, and none failing
    failed   some log line reports it failing or erroring
    missing  no log line reports a result for it

A skipped or cancelled check run, or one from an app other than GitHub
Actions, has no job log to trust, so none is read for it.

A <name> is the test as its runner names it: a function or method name such
as `test_login`, Go's `TestLogin`, or a Jest or Vitest test's title. It may
carry a `<file>::` prefix, as in `tests/test_auth.py::test_login`, which is
dropped before matching. A name that two runs report, such as the same test
in two jobs of a matrix, is failed when any of them failed. The result lines
it reads are those of:

    unittest -v     `test_login (tests.test_auth.AuthTests.test_login) ... ok`,
                    `... FAIL`, `... ERROR`, `... skipped`
    pytest -v       `tests/test_auth.py::test_login PASSED`, `FAILED`, `ERROR`
    go test -v      `--- PASS: TestLogin`, `--- FAIL: TestLogin`
    Jest, Vitest    `✓ logs in`, `✕ logs in`, `× logs in`

A skipped test is missing, since nothing asserted it. A runner not listed
here leaves every name missing.

Exit codes:

    0  it read the logs and printed a line for every name
    2  bad arguments, no <name>, or <commit> doesn't resolve
    3  the commit has no check runs, as for `checks`. Prints nothing.
    4  a `gh` call failed, as for `checks`

    ci.py failed <commit> [--poll SECONDS]

Waits as `checks` does, then reads the job logs as `tests` does and prints
every test some log line reports failing or erroring, one per line, sorted,
each once. Call it to learn which tests a commit broke without naming them
first. Each line is the test as its runner names it:

    unittest -v     `tests.test_auth.AuthTests.test_login`
    pytest -v       `tests/test_auth.py::test_login`
    go test -v      `TestLogin`
    Jest, Vitest    `logs in`

After the tests, it prints `check: <name>` for each failing check whose own log
reports no failed test, such as a lint job, or that has no log to read, sorted.
A failing check that reports a failed test adds only its tests.

Exit codes:

    0  no test and no check failed. Prints nothing.
    1  at least one test or check failed, and every one is printed
    2  bad arguments, or <commit> doesn't resolve
    3  the commit has no check runs, as for `checks`. Prints nothing.
    4  a `gh` call failed, as for `checks`
"""

import argparse
import json
import re
import subprocess
import sys
import time

REPO = "repos/{owner}/{repo}"  # `gh api` fills these in from the current repo.
SKIPPED = ("skipped", "neutral")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TIMESTAMP = re.compile(r"^﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ")
XDIST_PREFIX = r"(?:\[gw\d+\]\s+\[\s*\d+%\]\s+)?"  # Worker and progress before a pytest-xdist result.
JS_SUITE_PATH = r"(?:.* > )?"  # Vitest's `<suite> > ` before a test's title.
JS_TIMING = r"(?:\s+\(?\d+(?:\.\d+)?\s*m?s\)?)?"  # Jest's `(5 ms)` or Vitest's `3ms` after a title.


class _GhError(Exception):
    pass


def _gh_api(*args):
    """Return what `gh api <args>` prints, raising _GhError when it fails."""
    call = " ".join(("gh", "api", *args))
    try:
        proc = subprocess.run(["gh", "api", *args], capture_output=True,
                              encoding="utf-8", errors="replace")
    except OSError as error:
        raise _GhError(f"`{call}` failed: {error}")
    if proc.returncode:
        first = next(iter(proc.stderr.strip().splitlines()), f"exit {proc.returncode}")
        raise _GhError(f"`{call}` failed: {first}")
    return proc.stdout


def _read_check_runs(sha):
    path = f"{REPO}/commits/{sha}/check-runs?per_page=100"
    text = _gh_api("--paginate", path).strip()
    # `--paginate` prints one JSON object per page, back to back.
    decoder, runs, end = json.JSONDecoder(), [], 0
    try:
        while end < len(text):
            page, end = decoder.raw_decode(text, end)
            runs += page["check_runs"]
            while end < len(text) and text[end].isspace():
                end += 1
    except (ValueError, KeyError) as error:
        raise _GhError(f"`gh api {path}` printed something unreadable: {error}")
    return runs


def _finished_check_runs(sha, poll):
    """Read the commit's check runs until every one has completed."""
    while True:
        runs = _read_check_runs(sha)
        if all(run["status"] == "completed" for run in runs):
            return runs
        time.sleep(poll)


def _result_of(run):
    if run["conclusion"] == "success":
        return "pass"
    return "skipped" if run["conclusion"] in SKIPPED else "fail"


def _has_job_log(run):
    app = (run.get("app") or {}).get("slug", "github-actions")
    # A cancelled job may never have started, and has no log then.
    return app == "github-actions" and run["conclusion"] not in ("skipped", "cancelled")


def _log_lines(run):
    # Runners colour their output, and gh refuses to print escape sequences without this flag.
    text = _gh_api("--allow-escape-sequences", f"{REPO}/actions/jobs/{run['id']}/logs")
    return [ANSI.sub("", TIMESTAMP.sub("", line)).rstrip() for line in text.splitlines()]


def _bare_test(name):
    """`name` without its `<file>::` prefix, escaped for a regex."""
    return re.escape(re.sub(r"^[^\s:]+::(?:\w+::)*", "", name))


def _unittest_id(test):
    """unittest -v's id for `test`, `test_login (tests.test_auth.AuthTests.test_login)`."""
    return rf"{test} \([\w.]+\)(?: \(.*\))?"


def _result_patterns(name):
    """Regexes matching a runner's result line for `name`, each capturing the result."""
    test = _bare_test(name)
    pytest_id = rf"[^\s\[]+::{test}(?:\[.*\])?"
    unittest_id = _unittest_id(test)
    return [re.compile(pattern) for pattern in (
        rf"^\s*{unittest_id} \.\.\. (ok|FAIL|ERROR)$",
        rf"^(FAIL|ERROR): {unittest_id}$",
        rf"^{pytest_id}\s+(PASSED|FAILED|ERROR)\b",
        # pytest-xdist and the short summary put the result first.
        rf"^{XDIST_PREFIX}(PASSED|FAILED|ERROR)\s+{pytest_id}(?:\s|$)",
        rf"^\s*--- (PASS|FAIL): {test}(?:\s|$)",
        rf"^\s*([✓✔✕×])\s+{JS_SUITE_PATH}{test}{JS_TIMING}$",
    )]


def _unittest_docstring_results(name, lines):
    """unittest -v splits a documented test: its id on one line, `<docstring> ... ok` on the next."""
    header = re.compile(rf"^\s*{_unittest_id(_bare_test(name))}$")
    for line, following in zip(lines, lines[1:]):
        if header.match(line):
            result = re.search(r" \.\.\. (ok|FAIL|ERROR)$", following)
            if result:
                yield result.group(1)


def _status_of(name, logs):
    patterns = _result_patterns(name)
    results = set()
    for lines in logs:
        results.update(_unittest_docstring_results(name, lines))
        for line in lines:
            results.update(match.group(1) for match in (p.match(line) for p in patterns) if match)
    if results & {"FAIL", "FAILED", "ERROR", "✕", "×"}:
        return "failed"
    return "passed" if results else "missing"


UNITTEST_TEST = r"(\w+) \(([\w.]+)\)(?: (?:\[.*\]|\(.*\)))*"  # Method, dotted id, any subtest.
PYTEST_TEST = r"([^\s\[]+::[^\s\[]+)(?:\[.*\])?"  # Node id, any parameters.
FAILED_LINES = [re.compile(pattern) for pattern in (
    rf"^{PYTEST_TEST}\s+(?:FAILED|ERROR)\b",
    rf"^{XDIST_PREFIX}(?:FAILED|ERROR)\s+{PYTEST_TEST}(?:\s|$)",
    r"^\s*--- FAIL: ([^\s/]+)",  # A Go subtest counts as its test.
    rf"^\s*[✕×]\s+{JS_SUITE_PATH}(.+?){JS_TIMING}$",
)]


def _unittest_failure(line, following):
    """unittest -v's failure match for `line`, whose documented test's result sits on `following`."""
    return (re.match(rf"^\s*{UNITTEST_TEST} \.\.\. (?:FAIL|ERROR)$", line)
            or re.match(rf"^(?:FAIL|ERROR): {UNITTEST_TEST}$", line)
            or (re.search(r" \.\.\. (?:FAIL|ERROR)$", following)
                and re.match(rf"^\s*{UNITTEST_TEST}$", line)))


def _unittest_name(failure):
    """The dotted id in `failure`, adding the method unittest before Python 3.11 leaves out."""
    method, dotted = failure.group(1, 2)
    return dotted if dotted.endswith(f".{method}") else f"{dotted}.{method}"


def _failed_tests(lines):
    """Every test `lines` reports failing or erroring, as its runner names it."""
    for line, following in zip(lines, [*lines[1:], ""]):
        failure = _unittest_failure(line, following)
        if failure:
            yield _unittest_name(failure)
        for match in (pattern.match(line) for pattern in FAILED_LINES):
            if match:
                yield match.group(1)


def _failures(runs):
    """Every failed test in the runs' logs, sorted, then `check: <name>` for each failing run naming none."""
    tests, checks = set(), set()
    for run in runs:
        named = set(_failed_tests(_log_lines(run))) if _has_job_log(run) else set()
        tests |= named
        if _result_of(run) == "fail" and not named:
            checks.add(run["name"])
    return [*sorted(tests), *(f"check: {name}" for name in sorted(checks))]


def _seconds(text):
    value = float(text)
    if value < 0:
        raise ValueError(text)
    return value


def _parse_args(argv):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("commit")
    parser = argparse.ArgumentParser(prog="ci.py", description="Read a commit's CI results.")
    commands = parser.add_subparsers(dest="command", required=True)
    checks = commands.add_parser("checks", parents=[common], help="Result of each check run")
    tests = commands.add_parser("tests", parents=[common], help="Result of each named test")
    tests.add_argument("names", nargs="+", metavar="name")
    failed = commands.add_parser("failed", parents=[common], help="Every test the logs report failing")
    for command in (checks, tests, failed):
        command.add_argument("--poll", type=_seconds, default=30, metavar="SECONDS")
    return parser.parse_args(argv)


def main(argv=None):
    """Run the command line above on `argv`, `sys.argv[1:]` when None, and return its exit code."""
    try:
        args = _parse_args(argv)
    except SystemExit as exit_:
        return exit_.code
    resolved = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "--end-of-options", f"{args.commit}^{{commit}}"],
        capture_output=True, text=True)
    if resolved.returncode:
        print(f"error: {args.commit} doesn't resolve to a commit", file=sys.stderr)
        return 2
    try:
        runs = _finished_check_runs(resolved.stdout.strip(), args.poll)
        if not runs:
            return 3
        if args.command == "checks":
            for run in sorted(runs, key=lambda run: run["name"]):
                print(_result_of(run), run["name"])
            return 1 if any(_result_of(run) == "fail" for run in runs) else 0
        if args.command == "failed":
            failures = _failures(runs)
            for failure in failures:
                print(failure)
            return 1 if failures else 0
        logs = [_log_lines(run) for run in runs if _has_job_log(run)]
        for name in args.names:
            print(_status_of(name, logs), name)
        return 0
    except _GhError as error:
        print(f"error: {error}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
