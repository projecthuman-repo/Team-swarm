"""What the gate asks of the keys lane D gave a checks profile (PHC-fit round, D2 and D3;
conventions/checks-profile.md): `[tests] also`, `[toolchain] ignore`, `[services]`.
agent/sandbox.py calls each of these from a line of its own, marked `lane D`; it hands in
what is its own, so that nothing here imports it before it is there."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Awaitable, Callable
from typing import Any

from agent import checks_profile, services, strays


async def _profile(run: Any, repo: str, env: dict, base: str) -> checks_profile.Profile | None:
    try:
        return await checks_profile.load(run, repo, env, base)
    except checks_profile.ProfileError:  # the gate reports it red
        return None


async def tests_also(run: Any, repo: str, env: dict, base: str) -> list[str]:
    """`[tests] also` at `base`: the tests another check than `run` runs."""
    profile = await _profile(run, repo, env, base)
    return profile.tests_also if profile else []


async def ignored(run: Any, repo: str, env: dict, base: str) -> list[str]:
    """`[toolchain] ignore` at `base`: the paths whose lockfiles are not the project's."""
    profile = await _profile(run, repo, env, base)
    return list(profile.toolchain.get("ignore", [])) if profile else []


def with_services(profile: Any) -> None:
    """The runs that follow have the profile's services beside them. Then a program a
    command left running ends with that command, in every gate alike (own_process_groups is
    the agents' only): it could hold a service of the next run."""
    from agent import sandbox

    services.want(profile)
    if profile and profile.services:
        strays.adopt(services.DIRECTORY)
        sandbox._OWN_GROUPS.set(True)


async def tests_collected(
    collected: Callable[..., Awaitable[tuple[str | None, list[str]]]],
    files: list[str], run: list[str], cwd: str, env: dict, also: list[str],
) -> tuple[str | None, list[str]]:  # fmt: skip
    """sandbox.tests_collected, given as `collected`, for the files `run` runs. Those of
    `also` have no verdict: another check runs them. Collecting imports the tests, so the
    services are there, one run for all, and none when nothing is collected."""
    from agent import sandbox

    others = [p for p in files if checks_profile.matches(p, also)]
    files = [p for p in files if p not in others]
    asked = sandbox._collecting(run) is not None and any(
        sandbox._TEST_FILE.search(os.path.basename(p)) for p in files
    )
    async with services.beside(env) if asked else contextlib.nullcontext(env) as beside:
        reason, uncounted = await collected(files, run, cwd, beside)
    return reason, [*others, *uncounted]
