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

This repository's own profile is `.swarm/checks.toml`: the gate as it is,
plus `mypy` over the agent modules that pass it cleanly today.
