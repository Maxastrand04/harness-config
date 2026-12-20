"""Gate script stub. Implemented in the green commits."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Gate:
    issue: int
    level: str
    branch: str
    stop: str | None


def gate(ticket, branch=None, run=None):
    return Gate(issue=0, level="", branch="", stop="not implemented")


def main(argv, run=None, out=None):
    return 1
