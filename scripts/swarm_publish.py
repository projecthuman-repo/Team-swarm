#!/usr/bin/env python3
"""The text of the pull request that `make publish` opens at a repository's home (lane C,
C3): what the swarm merged, task by task, with what the checks said. Runs in the agent
image, on the swarm's network, with the bot's token from OpenBao; reads only.

    swarm_publish.py <home>     on standard input, parted by 0x1D: the commits that are on no
                                branch of the home; those that are on none but the one that is
                                published; those a human made of a conflict; and every commit
                                that its default branch does not have, each
                                `<sha> <its parents> 0x1F <the committer's address> 0x1F
                                <message>`, parted by NUL, which no message can hold

`<home>` is the repository's name there, owner/name: a task that came from one of its
issues closes that issue when the pull request is merged. The first line it prints is how
many commits are neither the swarm's nor at the home, then comes a line for each, then the
title, then the text. Or it prints `nothing`: no work was merged yet.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from dataclasses import dataclass

import asyncpg

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from scripts.forgejo_admin import CHECKER  # noqa: E402
from scripts.plain_text import outside, plain  # noqa: E402
from scripts.swarm_status import DATABASE_URL, Forgejo, merged_pulls  # noqa: E402

SYNC = ("sync/", "settle/")  # the source's own commits, which `make sync` brought in
OURS = re.compile(r"@(swarm|swarm\.local|noreply\.localhost)$")  # scripts/source_lib.sh
# git's own words, and those of the button on a commit's page in Forgejo
REVERTS = re.compile(r"^This reverts commit ([0-9a-f]{40})\b", re.MULTILINE)
BUTTON = re.compile(r"revert:? ([0-9a-f]{40})\b", re.IGNORECASE)
MOST = 60  # tasks written out; GitHub ends a text at 65,536 characters
# what closes an issue once it is in a default branch (GitHub, "Linking a pull request to an
# issue"): a commit is the swarm's word for word, so its message is named, not changed
CLOSING = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+"
                     r"(?:(?:[\w.-]+/[\w.-]+)?#\d+|GH-\d+|https?://\S+/issues/\d+)",
                     re.IGNORECASE)  # fmt: skip


def branch_of(pull: dict) -> str:
    """`ref` is `refs/pull/<n>/head` once the branch is deleted; `label` keeps the name."""
    return pull["head"].get("label") or pull["head"]["ref"]


def gate(row, review: str) -> str:
    """The check that let it in, then how the agent got there."""
    said = [plain(outside(review))] if review else []
    if row is not None:
        ran = [f"{name} {row[key] / 1000:.0f} s" for name, key in
               (("fast", "gate_stage1_ms"), ("types", "gate_types_ms"), ("full", "gate_stage2_ms"))
               if row[key] is not None]  # fmt: skip
        if row["first_pass_green"] is not None:
            said.append(f"in the agent's own gate the first try was "
                        f"{'green' if row['first_pass_green'] else 'red'}"
                        f"{' (' + ', '.join(ran) + ')' if ran else ''}, "
                        f"{row['repair_cycles'] or 0} repair(s)")  # fmt: skip
        if row["changed_files"] is not None:
            said.append(f"{row['changed_files']} file(s), {row['changed_lines']} line(s)")
    return "; ".join(said) or "no summary was kept"


@dataclass
class Commit:
    sha: str
    parents: list[str]
    by: str
    message: str

    def __str__(self) -> str:
        """For the terminal, and for the text."""
        return f"{self.sha[:9]} {plain(outside(self.message.split(chr(10))[0]))}"


def read(given: str) -> tuple[list[set[str]], list[Commit]]:
    *lists, commits = given.split("\x1d", 3)
    found = []
    for one in commits.split("\0"):
        if one:
            head, by, message = one.split("\x1f", 2)
            sha, *parents = head.split()
            found.append(Commit(sha, parents, by, message.strip("\n")))
    return [set(words.split()) for words in lists], found


def older(commits: dict[str, Commit], tip: str) -> set[str]:
    """`tip` and all before it, of these commits."""
    found, ahead = set(), [tip]
    while ahead:
        sha = ahead.pop()
        if sha in commits and sha not in found:
            found.add(sha)
            ahead += commits[sha].parents
    return found


def brought(commits: dict[str, Commit], merge: str) -> set[str]:
    """What a merge added to the branch it went into."""
    if merge not in commits:
        return set()
    before = commits[merge].parents[:1]
    return older(commits, merge) - (older(commits, before[0]) if before else set())


def reverts(message: str) -> list[str]:
    """Whom a commit takes back, by git's own message or by that of Forgejo's button: that one
    has the whole message of the other below its first line, with what it had taken back."""
    button = BUTTON.match(message)
    return [button[1].lower()] if button else REVERTS.findall(message)


def taken_back(commits: dict[str, Commit], within: set[str] | None = None) -> set[str]:
    """The commits that others undo, and are not undone themselves: by name, or with the merge
    that brought them. `within`: whose word counts."""
    by: dict[str, list[str]] = {}
    for c in commits.values():
        if within is None or c.sha in within:
            for sha in reverts(c.message):
                by.setdefault(sha, []).append(c.sha)
    came = {sha: brought(commits, sha) for sha in by
            if sha in commits and len(commits[sha].parents) > 1}  # fmt: skip

    def undone(sha: str, seen: frozenset[str] = frozenset()) -> bool:
        with_it = [sha, *(merge for merge, all_of_it in came.items() if sha in all_of_it)]
        return any(not undone(x, seen | {sha})
                   for one in with_it for x in by.get(one, []) if x not in seen)  # fmt: skip

    return {sha for sha in {*commits, *by} if undone(sha)}


def undone_merges(commits: dict[str, Commit], merges: list[str]) -> tuple[set[str], set[str]]:
    """The merges whose work was taken back later, whole and in part: the merge itself was, or
    the commits that it brought. What a task's own branch tried and took back is neither."""
    back, whole, part = taken_back(commits), set(), set()
    for merge in set(merges):
        its = brought(commits, merge)
        if not {merge, *its} & back:
            continue
        tried = taken_back(commits, within=its)
        work = {sha for sha in its - tried if len(commits[sha].parents) < 2
                and not set(reverts(commits[sha].message)) & its}  # fmt: skip
        if merge in back or (work and work <= back):
            whole.add(merge)
        elif work & back:
            part.add(merge)
    return whole, part


def text(home: str, entries: list[tuple[dict, dict | None, str]], closing: list[str] = (),
         others: list[Commit] = (), undone: set[str] = frozenset(),
         partly: set[str] = frozenset()) -> str:  # fmt: skip
    """`entries`: (pull request, its task or None, the checker's words), in their order;
    `others`: the commits that are not the swarm's; `undone`, `partly`: the merges that were
    taken back since."""
    tasks = {row["task_id"] for _, row, _ in entries if row is not None}
    title = f"The swarm's merged work: {len(tasks)} task{'' if len(tasks) == 1 else 's'}"
    lines = [title, "", "What was merged into the swarm's `integration`, with what its checks "
             "said. This branch is that branch, commit for commit.", ""]  # fmt: skip
    if len(entries) > MOST:
        lines.append(f"- {len(entries) - MOST} more, before these")
    for pull, row, review in entries[-MOST:]:
        by = (pull.get("merged_by") or {}).get("login")
        what = "no task" + (f", merged by {'the local check' if by == CHECKER else 'a human'}"
                            if by else "")  # fmt: skip
        what = f"task {str(row['task_id'])[:8]}" if row is not None else what
        merge = pull.get("merge_commit_sha")
        back = ", taken back later" if merge in undone else ""
        back = ", partly taken back later" if merge in partly else back
        lines += [f"- **{plain(outside(pull['title']))}** ({what}, {pull['merged_at'][:10]}{back})",
                  f"  - checks: {gate(row, review)}"]  # fmt: skip
    if not entries:
        lines.append("- no pull request of the swarm's")
    if others:
        lines += ["", f"With it come {len(others)} commit(s) that were on no branch here and are "
                  "not the swarm's:", "", *(f"- {c}" for c in others[:20])]  # fmt: skip
        lines += [f"- and {len(others) - 20} more"] if len(others) > 20 else []
    if closing:
        lines += ["", "Merged here, these close an issue by its number, which may have been "
                  "another issue where they were written:", *closing]  # fmt: skip
    closes = []
    for pull, row, _ in entries:
        came = re.fullmatch(r"github:(.+)#(\d+)", (row["ext_id"] if row is not None else "") or "")
        if came and came[1].lower() == home.lower() and pull.get("merge_commit_sha") not in {
            *undone, *partly}:  # fmt: skip
            closes.append(f"Closes #{came[2]}")
    lines += ["", *dict.fromkeys(closes)] if closes else []
    lines += ["", "`.swarm/checks.toml` says which checks those are. "
              "`.forgejo/workflows/swarm-gates.yaml`, where it is new here, belongs to the "
              "swarm's own server and does nothing on this one. Merge this with a merge commit: "
              "squashed, the same work would be listed again by the next one."]  # fmt: skip
    return "\n".join(lines)


def closing_words(commits: list[Commit]) -> list[str]:
    """Of the swarm's own commits: in the others the number is the home's."""
    found = [(c.sha, m[0]) for c in commits for m in CLOSING.finditer(c.message)]
    lines = [f"- in the message of {sha[:9]}: {plain(outside(said))}" for sha, said in found[:20]]
    return lines + ([f"- and {len(found) - 20} more"] if len(found) > 20 else [])


async def main(home: str) -> int:
    (nowhere, but_here, by_hand), commits = read(sys.stdin.buffer.read().decode("utf-8", "replace"))
    known, forgejo = {c.sha: c for c in commits}, Forgejo()
    pulls = [p for p in merged_pulls(forgejo)
             if p.get("merge_commit_sha") in known
             and not branch_of(p).startswith(SYNC)]  # fmt: skip
    merged = set().union(*(brought(known, p["merge_commit_sha"]) for p in pulls))
    others = [c for c in commits if c.sha not in merged and not OURS.search(c.by)]
    unsaid = [c for c in others if c.sha in nowhere and c.sha not in by_hand]
    theirs = {c.sha for c in others}
    closing = closing_words([c for c in commits if c.sha not in theirs])
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        entries = []
        for pull in sorted(pulls, key=lambda p: p["merged_at"]):
            row = await conn.fetchrow(
                "SELECT task_id, ext_id, first_pass_green, repair_cycles, changed_files, "
                "changed_lines, gate_stage1_ms, gate_types_ms, gate_stage2_ms "
                "FROM tasks WHERE branch=$1", branch_of(pull))  # fmt: skip
            if row is None:  # who merged it, only the pull request alone tells, not the list
                pull = forgejo.get(f"/pulls/{pull['number']}") or pull
            # the checker's own last word; a human's remark is not for the home
            said = [r for r in forgejo.get(f"/pulls/{pull['number']}/reviews") or []
                    if (r.get("user") or {}).get("login") == CHECKER and not r.get("dismissed")
                    and r["state"] in ("APPROVED", "REQUEST_CHANGES")]  # fmt: skip
            last = max(said, key=lambda r: r["id"], default={})
            entries.append((pull, row, (last.get("body") or "").strip().split("\n")[0]))
    finally:
        await conn.close()
    if not entries and not others:
        print("nothing")
        return 0
    print(len(unsaid), *unsaid, sep="\n")
    back = undone_merges(known, [p["merge_commit_sha"] for p in pulls])
    print(text(home, entries, closing, [c for c in others if c.sha in but_here], *back))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(asyncio.run(main(sys.argv[1])))
