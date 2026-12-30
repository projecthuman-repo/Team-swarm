"""How a session with a hosted engine ends when it does not end with an answer."""

from __future__ import annotations


class Refused(Exception):
    """The engine may not run here as things are set: nothing was started. The message
    says in one sentence what is wrong and what to do."""


class Trouble(Exception):
    """The engine cannot work now, and no task is to blame: a rate limit, an overloaded
    service, no network, a login that ran out. The task waits."""


class NoMoney(Trouble):
    """HOSTED_BUDGET_USD has no room for this run. `lasting`: not even when the runs that
    are going on have ended."""

    def __init__(self, message: str, lasting: bool) -> None:
        super().__init__(message)
        self.lasting = lasting
