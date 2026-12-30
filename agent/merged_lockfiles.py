"""Which lockfiles the check of a pull request stands on (lane C, C2).

The gate makes the dependency cache of every lockfile at the base available
(agent/sandbox.py prepare_dependencies): enough for the swarm's own changes, which may not
touch dependencies. The source's commits that `make sync` brings in, or a human's, do:
a lockfile that they delete or move is looked for in vain, and one that they add is never
linked. `make sync` has made an image with the caches of their lockfiles before the check.
"""

from __future__ import annotations

import os


async def after_the_merge(repo: str, env: dict, base: str, head: str, root: str) -> list[str]:
    """The lockfiles at `head`. One that is new there, and that the image `root` belongs to
    has no cache of, is left out only where it comes in addition, so that a pull request
    that brings a first one is judged as before. In the place of one that goes it stays,
    and the check says what is missing."""
    from agent.sandbox import lockfile_key, lockfiles_at

    def has_cache(path: str) -> bool:
        try:
            return os.path.isdir(os.path.join(root, lockfile_key(repo, path)))
        except OSError:  # a link of that name that leads nowhere, or to a folder
            return False

    before = set(await lockfiles_at(repo, env, base))
    after = await lockfiles_at(repo, env, head)
    in_its_place = before - set(after)
    return [p for p in after if p in before or in_its_place or has_cache(p)]
