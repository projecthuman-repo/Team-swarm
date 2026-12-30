# Checks profile — `.swarm/checks.toml` (code-quality round Q5)

Each repository the swarm writes code for declares how its changes are
judged, in `.swarm/checks.toml` at its root. The gate reads the file from
the task's **base commit** (`git show <base>:.swarm/checks.toml`), never from
the working tree: a change cannot add, relax or delete the checks that judge
it (and from Q6 on the file is read-only to the agent as well). Without a
profile the gate is exactly the one before: `QUALITY_FAST_CHECK` on the
changed Python files, then `QUALITY_CHECKS`, then the task's `verify_cmd`.

`make profile-init TARGET=<checkout>` proposes a profile from the
repository's manifests (pyproject tools; `package.json` scripts for lint,
type-check and test; Go and Cargo equivalents) and prints it. Review it,
commit it to the target repository's base branch.

## Format

Every command is an argv — a TOML list of strings — and runs without a
shell, in the clone's root.

```toml
[[fast]]                         # stage 1: each check on the changed files its globs match
run = ["ruff", "check", "--force-exclude"]
files = ["**/*.py"]              # required for a fast check; a check with no match is skipped

[[fast]]
run = ["npx", "--no-install", "eslint"]
files = ["**/*.ts", "**/*.tsx"]

[[types]]                        # stage 2: type checks
run = ["npx", "--no-install", "tsc", "--noEmit"]

[[full]]                         # stage 3: tests and whole-tree checks
run = ["pytest", "-q"]
ok = [0, 5]                      # exit codes that count as green; default [0]

[tests]
paths = ["tests/**", "**/test_*.py", "**/*.test.*"]   # globs that identify test files
run = ["pytest", "-q"]                                # runs a given list of test files (appended)
also = ["rules/**/*.py"]         # optional: tests that `run` does not run, but a check above
                                 #   (Semgrep's examples, an end-to-end suite); protected
                                 #   like those of `paths`, and never given to `run`

[protected]
paths = [".forgejo/**"]          # never changed by the agent (Q6), beside the tests and this file

[timeouts]                       # seconds per command, by stage; default QUALITY_CHECK_TIMEOUT_S
fast = 120
types = 600
full = 1800

[canon]                          # optional: conventions/canon.toml, answered by this repository
allow = ["Express"]              #   it may add this, which the canon avoids
#[[canon.entry]]                 #   or an entry of its own, in the same form; one with the
#name = "cache"                  #   name of one there replaces it

[services]                       # optional: beside the tests, new for each run: postgres,
nats = {}                        #   valkey, nats, seaweedfs, apicurio, openbao
[services.postgres.env]          #   with settings of your own, or `postgres = {}` for the
DATABASE_URL = "postgresql://{user}:{password}@{host}:{port}/{database}"  # usual ones

[toolchain]                      # what the target image needs (Q8): node, python, and a
node = "22"                      #   tool of deploy/tools.lock by the version it begins with:
buf = "1"                        #   bun deno buf protoc opa semgrep supabase wrangler kyverno
                                 #   squawk poetry (docs/STACKS.md; nothing is fetched later)
uv_groups = ["agent"]            # optional, for the uv.lock nearest the root: groups and
uv_extras = ["postgres"]         #   extras the checks need beside the default ones
apt = ["make", "jq"]             # optional: Debian packages the checks need
python_skip = ["cupy-cuda12x"]   # optional: locked packages not to install (no GPU here)
node_writes = [".vite-temp"]     # optional: folders of node_modules a tool writes to
ignore = ["examples/**"]         # optional: where lockfiles are not this project's
containerfile = ".swarm/Containerfile"   # optional: anything else, on the agent image

[[toolchain.tools]]              # optional: a further tool, by name, version and checksum
name = "squawk"
version = "2.77.0"
license = "Apache-2.0 OR MIT"
url = "https://github.com/sbdchd/squawk/releases/download/v{version}/squawk-linux-{arch}"
arch = { amd64 = "x64", arm64 = "arm64" }        # what {arch} stands for
sha256 = { amd64 = "…", arm64 = "…" }            # of the file; bin = "path" in an archive
```

Globs: `**` is any number of directories (also none), `*` anything within
one path segment, `?` one character; a path is relative to the root.

## How the gate runs it

canon → fast → types → full → `verify_cmd`. The first asks what the change adds: red when a
manifest, a container file or a CI file names something `conventions/canon.toml` avoids and
`[canon]` does not allow, or when such a file cannot be read any more; what was there before is
no matter. `SWARM_CANON=0` leaves it out
(PHC-fit round, D4; docs/STACKS.md). Within a stage every check runs; a red
stage returns at once with only its own output, so the repair prompt
carries only what failed. A tool that is not installed is red ("gate tool
<name> is not installed"), never skipped. A profile that does not parse is
red. Timings: `tasks.gate_stage1_ms` (fast), `tasks.gate_types_ms`,
`tasks.gate_stage2_ms` (full + `verify_cmd`). The escalation lane's sealed
gate (R15) reads the same file from the same base commit inside its
container. `SWARM_CHECKS_PROFILE=0` ignores the file: the gate before Q5.

The services of `[services]` are there for the full stage, `verify_cmd` and every other run
of the tests, not for fast and types: containers without a network, reached through a
socket on 127.0.0.1, one run at a time, with the settings `env` names (PHC-fit round, D2;
docs/STACKS.md). The commands of the full stage share them, in their order, so one can
prepare what the next uses; `verify_cmd` and each other run begins with new, empty ones.
`make add-repo` starts those the profile on `integration` names. A service that is not
there is never green: the task is tried again, a pull request has no verdict.

`tests.run` with pytest: a bug fix's new test files (only the Python ones)
must fail on the base with exit 1 — a collection or usage error is not a
failure (Q7, D-079); and when a change touches a file that can change
collection, every test that passes on the base must still pass, read from a
`--junitxml` report (Q6, D-079). Another runner keeps "any exit but 0 and 5
fails" and has no pass-to-pass check.

After a green gate `tests.run` is also asked what it collects from each test
file the change added or edited: a file in `tests.paths` that is no data file,
`__init__.py` or `conftest.py`. One that holds no test is red (P3). pytest
(`--collect-only`) and Python 3.12's `python -m unittest` can say it of files named
`test_*.py` and `*_test.py` (to them a `.py` of another name is a helper); tests that are skipped or deselected here count as
tests. For any other runner (`unittest discover` too) or name there is no verdict,
and the pull request lists the file as not counted.
`TESTS_MUST_COLLECT=0`: the gate before.

## The tests and gates a pack's prompt names

A task made from a prompt of a pack (`conventions/packs.md`) is held to the names in its
Acceptance as well, after everything above is green: in the agents, in the escalation lane
and in the local check of its pull request, which reads the names from the database. What is
missing goes to the repair like any red check; the pull request and the check's review list
every name with its result. `SWARM_ACCEPTANCE=0`: the gate before.

**A gate** is looked up, whatever its case, in this order:

1. a stage that has a check: `fast`, `types`, `full`
2. a check by its command as it stands here: `ruff check .`
3. the checks that run this program, whatever starts it: `pytest` is `uv run pytest -q` and
   `python -m pytest`, `ruff` is `uvx ruff check .`, `ruff format` is `ruff format --check .`,
   `lint` is `npm run lint` and `make lint`; `coverage run -m pytest` is `coverage` and `pytest`

What a shell is told to run (`sh -c "…"`) is not looked into: name the command, or its stage.
Several matches are all meant. The gate is green, so types and full ran; a fast check ran when
the change has a file it applies to, and the result says so when not. A name that is none of
these does not exist here: red, unless the pack lists it under `allow_missing_gates`. Without a
profile the names are looked up in `QUALITY_FAST_CHECK` and `QUALITY_CHECKS`. The profile is the
base commit's, so a change cannot add the gate it is asked for.

The local check's own gate knows the profile, or the defaults of those two. When `deploy/.env`
gives the agents others (or `SWARM_CHECKS_PROFILE=0`), a pull request that is held to names goes
through the checks that only the agents' gate has as well, and its names mean what they meant to
the agents; `make start` hands the settings over. All other pull requests are checked as before,
and no check is left out. A lane that runs on this machine (`make escalation`) has these settings,
and `SWARM_ACCEPTANCE`, from the shell that starts it.

**A test** passes when the runner finds it and it passes. A name can mean several: the cases of
a parametrised test, the tests of a class, a bare name that stands in two files. Then all must
pass. Skipped, deselected and marked as an expected failure is not passed. A file passes when at
least one of its tests does and none fails; the result counts those left out. The file must be
part of the change or of the base: what the checks themselves write does not count.

The runners are `tests.run` and every check of the full stage that is one of these. A named file
goes to each of them, one after the other, until one passes what is named in it; a name without a
file means every test that has it, in all of them. So a repository can have a command for each of
its parts, and a command can work in another directory (`uv run --directory backend pytest`): the
files are named from the root of the repository all the same.

| runner | recognised as | proven with |
|---|---|---|
| pytest | `pytest` | 7.0.1, 9.2.0; with xdist and rerunfailures |
| unittest | `python -m unittest`, `… discover` | Python 3.12, 3.13 |
| vitest | `vitest` | 1.6.1, 2.1.9, 3.2.7, 4.1.12, 5.1.2 |
| jest | `jest` | 29.7.0, 30.5.2 |
| `node --test` | `node … --test` | Node 22, 24 |
| go test | `go test`, `go -C <directory> test`; one module or several | Go 1.27.5 |

`npm test` and `make test` hide the runner: name it in `tests.run`. For any other runner there is
no verdict, and that is red with a sentence saying so. A name nothing could satisfy — a gate that
does not exist, a test without a known runner — fails the task before the engine runs. The files of
the named tests run once more, with a reporter of the swarm's (`agent/test_runners/`) that writes to
a new directory outside the repository; names without a file run the whole suite. Another runner is
one more entry of `RUNNERS` there. jest before 30 does not say which tests are `test.failing`: the
call is looked for in the test's file, by its title.

## This repository

This repository's own profile is `.swarm/checks.toml`: the gate as it is,
plus `mypy` over the agent modules that pass it cleanly today.
