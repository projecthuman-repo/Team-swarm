"""What the pull request of a pack's prompt is held to (lane B, row B3).

A prompt names the tests and the CI gates its pull request must bring
(conventions/packs.md). They travel with the task, as `Task.pack`, and are looked at
after the repository's own checks are green, wherever those run: every named test is
collected and passes, every named gate is a stage or a check of the profile that ran.
SWARM_ACCEPTANCE=0: the names are part of the task's text only.

  prepare()   before the gate runs any of the change's code: what the names mean at the
              base commit, and which files are the change's
  judge()     after a green gate: runs the named tests' files once more, with a reporter
              of ours (agent/test_runners), and says what became of each name
  ask()       the same of the tip of `integration`, from the local check (agent/ci_checker.py)

A result is a list of {"kind": "test" | "gate", "name", "ok", "said"}.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from agent import checks_profile, named_gates, test_runners
from agent.checks_profile import Profile
from agent.test_runners import Report, Runner, swarm_names

TITLE = "Named tests and gates"  # the section of a pull request
MAX_WORDS = 1500  # what the runner said, in a red text
MAX_LIST = 2200  # its list of names
# all of it with the names of other tests in front: a repair prompt keeps the last 4000
# characters, and which test files were put back is said before all this
MAX_RED = 3400
# what the agents' gate is made of in a repository without a checks profile
SETTINGS = ("SWARM_CHECKS_PROFILE", "QUALITY_FAST_CHECK", "QUALITY_CHECKS")
RULE = (
    "Write every missing test in the named file, under exactly the named name, and make it "
    "pass. A test that is skipped, deselected or marked as an expected failure does not count."
)


class Unavailable(Exception):
    """The local check gave no answer about the names."""


def enabled() -> bool:
    return os.environ.get("SWARM_ACCEPTANCE", "1") != "0"


def wanted(task) -> dict | None:
    """What `task` is held to — {"tests", "gates", "allow_missing_gates"} —, or None: it
    comes from no pack, its prompt names nothing, or the switch is off."""
    pack = getattr(task, "pack", None)
    if pack is None or not enabled() or not (pack.tests or pack.gates):
        return None
    return {"tests": list(pack.tests), "gates": list(pack.gates),
            "allow_missing_gates": list(pack.allow_missing_gates)}  # fmt: skip


def with_agents_gate(names: dict) -> dict:
    """`names` for a sandbox that has not the settings of the agents' gate, with those
    this process was given (deploy/compose.acceptance.yaml)."""
    return {**names, "agents_gate": {k: os.environ[k] for k in SETTINGS if k in os.environ}}


@dataclass
class Held:
    """What prepare() found."""

    tests: list[str]
    gates: list[dict]  # the results known already: they are true when the gate is green
    # every command of the profile that is a runner: two of one runner see other tests
    runners: list[tuple[Runner, list[str]]] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)  # git's files a runner can run -> content
    protected: frozenset[str] = frozenset()  # test files the change cannot touch
    timeout: int = 300
    more: Profile = field(default_factory=Profile)  # checks of the agents' gate that are not here
    changed: list[str] = field(default_factory=list)
    old: frozenset[str] = frozenset()  # files of the named tests that the base commit has


def _digest(path: str) -> str:
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


async def prepare(repo: str, env: dict, base: str, names: dict | None,
                  protected: Iterable[str] = ()) -> Held | None:  # fmt: skip
    """None when `names` is None. All git calls of the stage are here, before the change's
    code runs."""
    from agent import sandbox

    if names is None:
        return None
    try:
        profile = await checks_profile.load(sandbox._run, repo, env, base)
    except checks_profile.ProfileError as err:  # the gate is red too
        said = f"{checks_profile.PATH} at the base commit is invalid: {err}"
        every = [("test", n) for n in names["tests"]] + [("gate", n) for n in names["gates"]]
        return Held([], [{"kind": k, "name": n, "ok": False, "said": said} for k, n in every])
    timeout = profile.timeouts.get("full") if profile else None
    here = profile or named_gates.own_gate(sandbox.QUALITY_FAST_CHECK, sandbox.QUALITY_CHECKS)
    theirs = _agents_gate(names.get("agents_gate") or {}, profile) or here
    more = named_gates.beside(theirs, here)
    changed = await sandbox.changed_files(repo, env, base)
    gates = named_gates.results(names["gates"], names["allow_missing_gates"],
                                named_gates.together(here, more), changed)  # fmt: skip
    held = Held(list(names["tests"]), gates, protected=frozenset(protected),
                timeout=timeout or sandbox.QUALITY_CHECK_TIMEOUT_S, more=more,
                changed=changed)  # fmt: skip
    if not held.tests:
        return held
    for found in [*_runners(here), *_runners(theirs)]:
        if found not in held.runners:
            held.runners.append(found)
    for path in await sandbox._git_paths(["ls-files"], repo, env):
        if _can_run(held, path):
            held.files[path] = _digest(os.path.join(repo, path))
    if named := {file for file, _ in map(swarm_names.split, held.tests) if file in held.files}:
        held.old = frozenset(await sandbox._git_paths(
            ["ls-tree", "-r", "--name-only", base, "--", *sorted(named)], repo, env))  # fmt: skip
    return held


def _agents_gate(settings: dict[str, str], profile: Profile | None) -> Profile | None:
    """The gate the agents had with these settings, or None: the one that runs here. Only
    the local check has them: its sandbox runs a repository without a profile through the
    default checks, and a profile whatever SWARM_CHECKS_PROFILE says."""
    from agent import sandbox

    if not settings or (profile and settings.get("SWARM_CHECKS_PROFILE") != "0"):
        return None
    return named_gates.own_gate(settings.get("QUALITY_FAST_CHECK", sandbox.QUALITY_FAST_CHECK),
                                settings.get("QUALITY_CHECKS", sandbox.QUALITY_CHECKS))  # fmt: skip


def _runners(profile: Profile) -> list[tuple[Runner, list[str]]]:
    from agent import sandbox

    runs = [profile.tests_run, *(check.run for check in profile.full)]
    found = [(runner, run) for run in runs if (runner := test_runners.of(run))]
    if not found and not profile.tests_run:
        return [(test_runners.RUNNERS[0], sandbox.DEFAULT_TESTS_RUN)]
    return found


def _can_run(held: Held, file: str) -> bool:
    """Whether a runner here can run `file`; without one: whether there is a runner."""
    return any(not file or runner.files.search(file) for runner, _ in held.runners)


def _no_verdict(file: str) -> str:
    known = ", ".join(runner.name for runner in test_runners.RUNNERS)
    return (f"no verdict: neither [tests].run nor a check of the full stage is a test runner "
            f"that can be read {f'and runs {file} ' if file else ''}({known})")  # fmt: skip


def hopeless(held: Held | None) -> str | None:
    """Why no change to the code can be accepted, or None: a named gate that does not
    exist, a named test that no known runner can judge."""
    if held is None:
        return None
    results = [r for r in held.gates if not r["ok"]]
    for name in held.tests:
        file, _ = swarm_names.split(name)
        if not _can_run(held, file):
            results.append(_test(name, False, _no_verdict(file)))
    if not results:
        return None
    return (f"the task's prompt names what this repository cannot show: {'; '.join(lines(results))}"
            f". Correct the prompt, or the checks profile ({checks_profile.PATH})")  # fmt: skip


def _test(name: str, ok: bool, said: str) -> dict:
    return {"kind": "test", "name": name, "ok": ok, "said": said}


async def judge(held: Held, repo: str, env: dict, workdir: str) -> tuple[list[dict], str]:
    """(the results, why the change is red or ""), after a green gate."""
    from agent import sandbox

    if why := await _more_checks(held, repo, env):
        return [], why
    results, words, others = (
        await _judge_tests(held, repo, env, workdir) if held.tests else ([], [], "")
    )
    results += held.gates
    for one in results:
        if not one["ok"]:
            sandbox._failed(f"{one['kind']} {one['name']}")
    return results, red(results, words, others)


async def _more_checks(held: Held, repo: str, env: dict) -> str:
    """The checks of the agents' gate that the one here has not run. -> why red, or "" """
    from agent import sandbox, services

    for checks, files in ((held.more.fast, held.changed), (held.more.full, None)):
        if not checks:
            continue
        async with services.beside(env) as with_them:  # lane D
            green, out = await sandbox._stage(checks, repo, with_them,
                                              sandbox.QUALITY_CHECK_TIMEOUT_S, files)  # fmt: skip
        if not green:
            return ("The local check's own checks pass. These the agents' gate has beside them "
                    f"({', '.join(SETTINGS)}), and they do not:\n" + "\n\n".join(out))  # fmt: skip
    return ""


async def _judge_tests(held: Held, repo: str, env: dict,
                       workdir: str) -> tuple[list[dict], list[str], str]:  # fmt: skip
    """Every command that is a runner runs once for the names without a file, which mean
    every test that has them, and once for the files that no command before it passed: a
    repository can have a command for each of its parts, and which one is a file's own only
    the runners know."""
    from agent import services

    moved = _moved(held, repo)
    split = {name: swarm_names.split(name) for name in held.tests}
    reports: dict[str, list[Report]] = {name: [] for name in held.tests}
    bare = [name for name, (file, _) in split.items() if not file]
    for runner, run in held.runners:
        named = [
            name for name, (file, rest) in split.items()
            if file in held.files and runner.files.search(file)
            and not (reports[name] and _verdict(file, rest, reports[name], moved, held)[0])
        ]  # fmt: skip
        files = sorted({split[name][0] for name in named})
        for names, wants, tests in ((named, files, []), (bare, [], bare)):
            if names:
                async with services.beside(env) as with_them:  # lane D
                    got = await test_runners.report(runner, run, wants, tests, repo, with_them,
                                                    held.timeout, workdir)  # fmt: skip
                for name in names:
                    reports[name].append(got)
    moved |= _moved(held, repo)  # the reporters' own runs are runs of the change's code too
    results, words = [], []
    for name, (file, rest) in split.items():
        if not _can_run(held, file):
            results.append(_test(name, False, _no_verdict(file)))
        elif file and file not in held.files:
            there = os.path.exists(os.path.join(repo, file))
            results.append(_test(name, False, "its file is not part of the change: git does not "
                                 "track it" if there else "there is no such file"))  # fmt: skip
        else:
            ok, said, told = _verdict(file, rest, reports[name], moved, held)
            results.append(_test(name, ok, said))
            words += told
    others = _other_names(held, split, reports, results)
    return results, list(dict.fromkeys(words)), others


def _moved(held: Held, repo: str) -> set[str]:
    return {path for path, was in held.files.items() if _digest(os.path.join(repo, path)) != was}


def _verdict(file: str, rest: str, reports: list[Report], moved: set[str],
             held: Held) -> tuple[bool, str, list[str]]:  # fmt: skip
    """(passed, in words, what the runner said of it). One command that passes what is
    named in a file is enough; else what all of them say together counts."""
    for asked in [[report] for report in reports] if file else []:
        said = _together(file, rest, asked, moved, held)
        if said[0]:
            return said
    return _together(file, rest, reports, moved, held)


# of one test in several reports the first of these counts: a command that leaves a test out,
# or cannot run it, says nothing against the one that is there for it
_BEST = ("passed", "failed", "xfailed", "skipped", "deselected", "not run")


def _found(file: str, rest: str, reports: list[Report]) -> list[dict]:
    """Every test that is meant, once."""
    best: dict[tuple, dict] = {}
    for report in reports:
        seen: Counter = Counter()  # two tests of one file can have the same name
        for test in report.tests:
            one = (test["file"], *test["path"])
            seen[one] += 1
            if (not file or test["file"] == file) and swarm_names.means(
                rest, test["path"], test["file"] or "", bool(file) and report.ids
            ):
                known = best.setdefault((*one, seen[one]), test)
                if _BEST.index(test["outcome"]) < _BEST.index(known["outcome"]):
                    best[*one, seen[one]] = test
    return list(best.values())


def _together(file: str, rest: str, reports: list[Report], moved: set[str],
              held: Held) -> tuple[bool, str, list[str]]:  # fmt: skip
    found = _found(file, rest, reports)
    if not found:
        return False, *_missing(file, rest, reports, held)
    for test in found:
        if test["file"] not in held.files:
            return False, f"its file {test['file']} is not part of the change", []
        if test["file"] in moved:
            return False, f"its file {test['file']} changed while the checks ran", []
    errors = [said for r in reports if not rest and _found(file, rest, [r])
              for said in _errors(r, file)]  # fmt: skip
    count = {kind: sum(t["outcome"] == kind for t in found) for kind in test_runners.OUTCOMES}
    bad = [t for t in found if t["outcome"] in ("failed", "not run")]
    # of a file, some tests may be left out; of what is named itself, none
    bad += [t for t in found if t["outcome"] not in ("passed", "failed", "not run")
            and (rest or not count["passed"])]  # fmt: skip
    if bad:
        said = [t["said"] for t in bad if t["outcome"] == "failed"]
        return False, _not_passed(bad, len(found)), said + errors
    if errors:
        return False, "its tests pass, and the file fails outside them", errors
    left = [f"{n} {kind}" for kind, n in sorted(count.items()) if n and kind != "passed"]
    many = f" ({count['passed']} tests{', ' + ', '.join(left) if left else ''})"
    return True, "passed" + (many if len(found) > 1 else ""), []


def _errors(report: Report, file: str) -> list[str]:
    return [e["said"] for e in report.errors if e["file"] == file]


_NO_NAME = "the test runner finds no test of this name"
_LEFT_OUT = {
    "failed": "fails",
    "not run": "did not run",
    "skipped": "is skipped",
    "deselected": "is deselected by the runner's settings",
    "xfailed": "is marked as an expected failure",
}


def _not_passed(bad: list[dict], of: int) -> str:
    first = bad[0]
    why = _span(first["said"]) if first["outcome"] == "skipped" and first["said"] else ""
    if of == 1:
        return _LEFT_OUT[first["outcome"]] + (f": {why}" if why else "")
    names = " > ".join(first["path"]) or first["file"] or "?"
    return (f"{len(bad)} of its {of} tests do not pass: {_span(names)} "
            f"{_LEFT_OUT[first['outcome']]}{f': {why}' if why else ''}")  # fmt: skip


def _missing(file: str, rest: str, reports: list[Report],
             held: Held) -> tuple[str, list[str]]:  # fmt: skip
    """No test of this name was reported: (why, what the runner said)."""
    heard = [r for r in reports if not r.why]
    if not heard:
        return f"no verdict: {_span(reports[0].why)}", [reports[0].out]
    tests = [t for r in heard for t in r.tests if not file or t["file"] == file]
    skipped = [t for t in tests if not t["path"]]  # pytest: the file skips itself
    if skipped:
        return f"its file is skipped: {_span(skipped[0]['said'])}", []
    # an error without a file: a package, or a module, that could not be loaded
    errors = [[*(_errors(r, file) if file else []), *(e["said"] for e in r.errors if not e["file"])]
              for r in heard]  # fmt: skip
    if file and not tests and all(errors):
        return "its file cannot be run", [said for found in errors for said in found]
    said = _NO_NAME if rest else "it holds no test"
    near = [t for t in tests if swarm_names.means(rest, t["path"], t["file"] or "")]
    if near:
        said += f", only {_span('::'.join([near[0]['file'], *near[0]['path']]))}"
    if file in held.protected:
        said += (f"; {file} is an existing test file, and what a change does to one is put back "
                 "unless its task has the label swarm-tests-change")  # fmt: skip
    return said, [] if file else [said for found in errors for said in found]


def _other_names(held: Held, split: dict[str, tuple[str, str]],
                 reports: dict[str, list[Report]], results: list[dict]) -> str:  # fmt: skip
    """One line for each new file that lacks a named test and holds others: a small model
    writes six good ones, none under the name it was given, and does not see why that is red."""
    told = []
    for file in sorted({split[r["name"]][0] for r in results if r["said"] == _NO_NAME}):
        if not file or file in held.old:  # what an old one lacks is no question of names
            continue
        heard = [r for name in held.tests if split[name][0] == file for r in reports[name]]
        there = [(t, r) for r in heard if not r.why for t in r.tests if t["file"] == file]
        around = {tuple(t["path"][:n]) for t, _ in there for n in range(1, len(t["path"]))}
        names = [" > ".join(t["path"]) for t, r in there
                 if t["path"] and tuple(t["path"]) not in around
                 and not any(swarm_names.means(rest, t["path"], file, bool(of) and r.ids)
                             or swarm_names.begins(t["path"], rest)
                             for of, rest in split.values() if of in ("", file))]  # fmt: skip
        if names := list(dict.fromkeys(names)):
            more = f" and {len(names) - 8} more" if len(names) > 8 else ""
            told.append(f"In {_span(file)} the test runner reports tests that the task does not "
                        f"name: {', '.join(_span(n, 80) for n in names[:8])}{more}. A missing test "
                        "has to be called exactly as the task names it.")  # fmt: skip
    return "\n".join(told)


def _span(text: str, limit: int = 160) -> str:
    """Foreign words as code in one line: no Markdown, no mention."""
    text = " ".join(str(text).replace("`", "'").split())
    return f"`{text if len(text) <= limit else text[: limit - 1] + '…'}`"


def lines(results: list[dict]) -> list[str]:
    """One line a name, for a pull request, a review and a red text."""
    return [f"{r['kind']} {_span(r['name'], 400)}: {r['said']}" for r in results]


def red(results: list[dict], words: list[str], others: str = "") -> str:
    """What is missing, for the model that repairs it; "" when nothing is. The names come
    last: whoever keeps an end of this text, or its last line, keeps those. `others` comes
    first, and only where all of it fits: it takes no room from what a runner said."""
    missing = lines([r for r in results if not r["ok"]])
    if not missing:
        return ""
    shown: list[str] = []
    size = 0
    for line in missing:
        size += len(line)
        if shown and size > MAX_LIST:
            break
        shown.append(line)
    few = f", the first {len(shown)} of {len(missing)}" if len(shown) < len(missing) else ""
    told = "\n\n".join(w.strip()[-MAX_WORDS:] for w in words if w.strip())[-MAX_WORDS:]
    text = f"{told}\n\n" if told else ""
    text += ("The repository's own checks pass. The task also names tests and gates that must "
             f"be there and pass. {RULE} Not there or not passing{few}:\n")  # fmt: skip
    text += "\n".join(f"- {line}" for line in shown)
    return f"{others}\n\n{text}" if others and len(others) + len(text) < MAX_RED else text


async def after_gate(held: Held, repo: str, env: dict, workdir: str, result) -> str:
    """judge() for a run whose pull request says what was found. -> why it is red, or "" """
    results, why = await judge(held, repo, env, workdir)
    section(result, results)
    return why


def section(result, results: list[dict]) -> None:
    """The results, as a section of the pull request of `result`."""
    if results:
        result.extra.setdefault("pr_sections", {})[TITLE] = lines(results)


def checked(results, names: dict) -> list[dict]:
    """`results` as another process sent them; ValueError unless they answer `names`."""
    if not isinstance(results, list) or not all(
        isinstance(r, dict) and r.get("kind") in ("test", "gate") and isinstance(r.get("ok"), bool)
        and isinstance(r.get("name"), str) and isinstance(r.get("said"), str) for r in results
    ):  # fmt: skip
        raise ValueError("no list of results")
    answered = {(r["kind"], r["name"]) for r in results}
    asked = {("test", n) for n in names["tests"]} | {("gate", n) for n in names["gates"]}
    if answered != asked:
        raise ValueError(f"{len(asked ^ answered)} named tests or gates without an answer")
    return [{k: r[k] for k in ("kind", "name", "ok", "said")} for r in results]


def ask(names: dict, since: str | None, say: Callable[[str], object] = print) -> dict:
    """What the local check says of the tip of `integration`: {"green", "stage",
    "acceptance", "commit"}. `since`: the commit before the work, whose changed files the
    fast stage looks at. `say` gets the output, line by line."""
    import requests

    from agent import repos

    url = (os.environ.get("GATE_CHECKER_URL") or repos.checker_url()).rstrip("/")
    if not enabled():
        raise Unavailable("SWARM_ACCEPTANCE=0: named tests and gates are not looked at")
    body = {k: list(names.get(k) or []) for k in ("tests", "gates", "allow_missing_gates")}
    last = ""
    try:
        with requests.post(f"{url}/accept", json={**body, "since": since}, stream=True,
                           timeout=(10, 300)) as resp:  # fmt: skip
            if resp.status_code != 200:
                why = " ".join(resp.text.split())[:300]
                raise Unavailable(f"the local check at {url}: HTTP {resp.status_code} {why}")
            for raw in resp.iter_lines():
                last = raw.decode(errors="replace")
                if not last.startswith("result: "):
                    say(last.removeprefix("| "))
    except requests.RequestException as err:
        raise Unavailable(f"the local check at {url} does not answer ({err}): make start") from err
    try:
        result = json.loads(last.removeprefix("result: "))
        if not last.startswith("result: ") or not isinstance(result["green"], bool):
            raise ValueError("no result")
        if result["green"]:
            checked(result["acceptance"], body)
        return result
    except (ValueError, KeyError, TypeError) as err:
        raise Unavailable(f"the local check gave no verdict: {last.removeprefix('| ')[:300]}") \
            from err  # fmt: skip
