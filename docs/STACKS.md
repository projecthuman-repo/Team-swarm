# Stacks: what a repository is checked with, beside and against

How the swarm fits a repository's stack, and how the owner changes each part. All of it is
data: a repository's `.swarm/checks.toml` (format: `conventions/checks-profile.md`) and the
files of this repository named below. No change here needs code.

## The canon: what is built on, and what is not

`conventions/canon.toml` holds one entry for each decision about the stack: what to use, why,
and what not to add. It works twice:

- **The model reads it** beside the other guidance, in every task on a repository with a checks
  profile. The escalation lane's model sees it only through the gate's output.
- **The gate checks it.** The first stage, `canon`, looks at what the change *adds* and is red
  when that is something the canon avoids and the repository has not allowed. It runs in the
  agent's gate, in the sealed gate and in the pull request's check.

What it looks at (`agent/manifests.py`):

| key of `[entry.avoid.<X>]` | read from |
|---|---|
| `npm` | `package.json` (also aliases, repositories and archives as versions), `deno.json` |
| `pypi` | `pyproject.toml` (project, groups, uv, Poetry, PDM, Hatch), `Pipfile`, requirements files, and the files these and setuptools read |
| `go`, `crates` | `go.mod` (not what is marked indirect), `Cargo.toml` |
| `images` | Containerfiles, compose files, Kubernetes manifests, Kustomize, Helm values and templates, workflows, dev containers |
| `charts`, `actions` | Helm dependencies and Argo or Flux applications; `uses` of a workflow |
| `files` | the paths of new files |

A name counts as added when the file did not have it before and no other file of the change
lost it: an upgrade, a rename and a move are not red. Lockfiles are not looked at. A link is read
as the file it leads to, also when only that file changed.

What cannot be read:

| what | the stage |
|---|---|
| a manifest by its name (`package.json`, `compose.yaml`, a workflow, a Containerfile …) that does not parse, is longer than 8 MB (TOML: 1 MB) or is a link out of the repository | red: "cannot be judged" |
| the same, when it could not be read before the change either | named: "not judged" |
| any other YAML or JSON file that is too long or a link out of the repository | named: "not judged" |
| any other JSON file that does not parse | named when it says `apiVersion`; else it is no manifest, and nothing is said |
| a link that leads to no file | nothing is said: it names nothing until there is one |
| any file nested too deep | red, unless it could not be read before either |
| a YAML file that is no YAML (a Helm template), or any without PyYAML | "read line by line": `image`, `repository`, `newName`, `uses` and `docker://` are seen, not `container`, `chart` or a Dockerfile inside it |
| a `FROM` whose image cannot be told: `FROM ${BASE%x}` | red, when the line is new; `FROM node:${V%x}` is `node` |

A manifest that did not parse and is repaired is compared with the words of its old text: what
stood there already is not new. A file that does not parse now, or is read line by line, has lost
nothing, so what it named cannot turn up elsewhere as moved.

Red is therefore also a new file that is broken on purpose: a test's empty `package.json`, a
template of a `pyproject.toml` with `{{ name }}` in it. `allow` does not answer that. The owner can
put the file on the base branch by hand (a later change of it is only named), or have it called
otherwise (`package.json.tmpl`).

An entry without any of these keys is **guidance only**: nothing in a manifest shows it. The
stage's last two lines say which is which, for the canon as that repository has it.

What it cannot see at all:

- a thing that is only imported in code, or fetched by a script;
- an image whose name comes from elsewhere: a build argument, `${IMAGE}` out of `.env`, a Helm
  value under a key of its own (`redisImage: redis:7`);
- a Containerfile whose name does not say so (`dockerfile: docker/cache` in a compose file);
- a package under another name: `"cache": "github:redis/node-redis"` is `cache` and `node-redis`;
- an old text file that only now is included with `-r`: its lines are not new.

A YAML file may also speak of something else than containers. A bare word (`image: redis`, `chart:
redis`) counts only in a file that is a manifest by its name or its top keys (`apiVersion`,
`services`, `jobs`, `steps` …) or, for an image, beside a key of a container (`ports`, `command`
…); with a tag, a registry or a folder it counts everywhere. So a fragment that is nothing but
`image: redis` passes, and a page's data under `services:` with `image: redis` is red: allow it, or
give the picture its suffix.

### Changing it

- **For every repository:** edit `conventions/canon.toml` (its head explains the form), then
  `make start`, which puts it into the agents' image. The next task is judged by it.
- **For one repository:** answer in its `.swarm/checks.toml`, on the base branch. A change
  cannot allow itself: the profile is read from the base commit.

  ```toml
  [canon]
  allow = ["Express"]        # it may add this

  [[canon.entry]]            # an entry of its own; one with the name of one there replaces it
  name = "cache"
  use = "Redis"
  ```

  `make profile-init` proposes `allow` for what a repository already stands on.
- **A repository added before release 4.5** has a profile that answers nothing. If it is built on
  something the canon avoids, the first change that adds *more* of it (another Redis client, a
  second compose file with the image) is red and says what to do. Add `[canon]` to its profile in
  a pull request of your own, and merge that in Forgejo as `swarm-admin`: only an administrator
  can merge a change of `.swarm/`. `make profile-init TARGET=<checkout>` prints what it would get.
- **Off:** `SWARM_CANON=0` leaves out both the guidance and the stage. A repository without a
  checks profile has neither.

## Toolchains: what the checks can run

`[toolchain]` of a profile names what the repository's target image has beside the agent's own
Python, git and shell. `make add-repo` (or `make target-image TARGET=<checkout>`) builds it;
that is the only time anything is fetched. At task time and in the pull request's check the image
runs without a network.

| in `[toolchain]` | what the image gets |
|---|---|
| `node = "22"` | the `node` binary, and `node_modules` for each `package-lock.json`, `pnpm-lock.yaml` or `yarn.lock`, made by that Node's npm, or by the pnpm or Yarn that `packageManager` names. Those three stay out of the image: a check runs `node node_modules/…` |
| `python = "3.12"` | a virtual environment for each `uv.lock` or `requirements.txt` (`uv_groups`, `uv_extras`) |
| `bun`, `deno`, `poetry` | the tool, and the cache of its lockfiles: `node_modules`, Deno's own cache, a virtual environment |
| `buf`, `protoc`, `opa`, `semgrep`, `supabase`, `wrangler`, `kyverno`, `squawk` | the tool |
| `apt = ["jq"]` | Debian packages |
| `python_skip = ["cupy-cuda12x"]` | locked Python packages that are left out: they need a GPU, which no check has (`uv.lock` and requirements files) |
| `node_writes = [".vite-temp"]` | folders of `node_modules` that a tool writes to. The image is read-only; these lead to a folder under `/tmp` that is empty before every gate. Never name a cache of code there that one gate could read from another (`.vitest-cache`) |
| `ignore = ["examples/**"]` | nothing: lockfiles there are not the project's (test data, examples), so the image has no cache for them and a change to them needs none. A manifest there that a lockfile of the project follows counts as ever |
| `[[toolchain.tools]]` | a further tool by name, version, licence, address and SHA-256 per architecture |
| `containerfile = ".swarm/Containerfile"` | anything else: built on the agent image, with `.swarm/` as its context |

- **A version is a beginning.** `opa = "1"` takes the newest version `deploy/tools.lock` has of
  1; `kyverno = "1.19"` the newest 1.19. That file records each version's files, their
  SHA-256 for amd64 and arm64, and its licence. A file with another checksum ends the build.
  A new version is a new `[[tool]]` there and its number in the tool's row of
  `conventions/licensing.md`; a new tool needs a row of its own.
- **Tools ask nobody.** Update checks and usage reports of the recorded tools are switched off by
  a launcher that sets only what the caller left unset.
- **A Containerfile** begins with `ARG AGENT_IMAGE` and `FROM ${AGENT_IMAGE}`, ends with
  `USER swarm`, and is a file: a link is refused. `scripts/target_base.sh` then checks that the
  image still is one of the agents. It stands on their layers. Its settings are theirs, but for
  labels, more folders on `PATH` that nobody can write to while the checks run, and variables
  not known to steer what the gate runs (`JAVA_HOME` is fine; `LD_…`, `PYTHON…`, `GIT_…`,
  `XDG_…`, `NODE_OPTIONS` or a setting of the swarm's are not). The agent's code and
  environment, Python, git with its templates and system settings, the shells and the accounts
  are unchanged, with nothing added to them, and come first on `PATH`. The gate gives a green
  and a red result in it. This finds mistakes, not malice: the file is yours, and with
  `containerfile` no pull request can change anything in `.swarm/`. System libraries are not
  compared, as `apt-get install` may bring newer ones. A package that writes
  `/etc/gitconfig` is refused; for `git-lfs`, remove that file in the same `RUN`.
- **Deno** gets everything `deno.lock` records (version 4 or 5), also what only a source file
  names. **bun** workspaces are refused: their packages lie in the checkout, where a cache
  cannot point. They need a `containerfile` that has them, and the lockfile's path in `ignore`.
- **Yarn 3 and later** are installed as `node_modules` by the version `packageManager` (or
  `yarnPath`) names, from the public npm registry or the address the lockfile gives a package
  (`__archiveUrl`), without build scripts and plugins. A patch has to lie in `.yarn/patches`.
  Yarn 2, a lockfile whose version nothing names, workspaces and other kinds of packages (`git`,
  `exec:`, `link:`, `portal:`, `file:`) are refused by name; what of them only `package.json`
  names ends the build, for Yarn runs there in a process that can start no other
  (`deploy/target/no_child.cjs`). They need a `containerfile` that has them, and the lockfile's
  path in `ignore`.
- **GPU packages** (`scripts/profile_gpu.py`). What your project wants is installed, GPU library
  or not, as release 4.4 did. `make profile-init` puts into `python_skip` only what jax,
  TensorFlow and XGBoost bring for a GPU in a `uv.lock` (`nvidia-…`, `jax-cuda…`: some GB, and
  they compute without it), and all of that or nothing. Nothing, where that lockfile has another
  library for a GPU (CuPy, RAPIDS, a CUDA build of PyTorch, …), where another package or the
  project itself asks for one of them, where a `.py`, `.pyi`, `.toml`, `.cfg`, `.ini` or `.sh`
  file names one, or where the repository has another `uv.lock`, `requirements.txt` or
  `poetry.lock`: `python_skip` serves them all, and a requirements file does not say what its
  packages bring. Tests marked `gpu` or `cuda` are not run. The profile names what is left out,
  and what a `uv.lock` or a requirements file itself names and is not. Where your checks are
  green without one of those, put it into `python_skip` yourself (Poetry has no such choice):
  `make add-repo` runs them in that image and says so.
- **Kyverno 1.20** no longer runs the `kyverno.io` policies (`ClusterPolicy`), only those of
  `policies.kyverno.io`; 1.19 is recorded beside it for the older ones.
- **The project itself is not installed**, only what its lockfile names. Tests find its code
  through `pythonpath` or an import from the root, and `importlib.metadata.version("<project>")`,
  its console scripts and entry points are not there.
- A profile that names none of this gives the image it gave before.

`make profile-init TARGET=<checkout>` proposes the tools, and the commands that use them, from
the manifests, lockfiles, policies, rules and migrations it finds (`scripts/profile_stack.py`).
What no check here can do, native mobile builds or anything on a GPU, it says in a comment at
the head of the profile. `make add-repo` commits that proposal where a repository has none;
`PROFILE_STACK=0` gives the one of before: no tools, services or answers to the canon.

## Services: what runs beside the tests

`[services]` of a profile names them; each comes with its usual settings, or with those `env`
gives. `make profile-init` proposes them from the packages, the settings' example
(`.env.example`) and the compose files. A connection said in parts (`POSTGRES_SERVER`,
`POSTGRES_PORT`, or `DB_HOST` beside `DB_PORT=5432`) is taken as well as an address.

| name | what | its settings, when the profile gives none |
|---|---|---|
| `postgres` | PostgreSQL 16 with pgvector and Apache AGE | `DATABASE_URL`, `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` |
| `valkey` | Valkey 9 | `VALKEY_URL` |
| `nats` | NATS with JetStream | `NATS_URL` |
| `seaweedfs` | SeaweedFS, over S3 | `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION` |
| `apicurio` | Apicurio Registry 3, in memory | `APICURIO_URL`, `SCHEMA_REGISTRY_URL` |
| `openbao` | OpenBao in dev mode | `BAO_ADDR`, `BAO_TOKEN`, `VAULT_ADDR`, `VAULT_TOKEN` |

```toml
[services]
nats = {}
[services.postgres.env]            # settings of the repository's own names
DB_URL = "postgresql://{user}:{password}@{host}:{port}/{database}?sslmode=disable"
```

- **New for each run.** The full stage has them, and its commands share them in their order: one
  may migrate, the next test. The verify command and each other run of the tests has new, empty
  ones. One run at a time holds a service; another waits its turn.
- **No network.** Each is a container without any network, not even a private one. A gate reaches
  it through a unix socket in a volume it can only read, and finds it on `127.0.0.1`, on the
  usual port or, where that is taken, on another: the settings say which, so tests have to read
  them. The passwords are fixed and in the open: nothing in there is anybody's.
- **Not a run's to change.** The code under test may do as it likes inside a service (through
  Postgres it can start programs there). So the service runs as another user than the process
  that guards it and its socket, and both end with the run. In a repository with services, what
  a command leaves running ends with that command, in every gate: a check that needs a daemon
  of its own starts it itself (`sh -c "…"`), and does not leave it to the next one.
- **No verdict without them.** A service that is not there, or that ends before the run does,
  makes the agent's task try again, leaves a pull request without a verdict, stops the
  escalation lane's push with that reason, and makes `make add-repo` say what is missing. So does
  a time limit that was spent on waiting for other runs, and a test that shuts a service down.
- **Which run:** `make add-repo` writes `CHECK_SERVICES` into `deploy/.env` from the profile on
  `integration`, builds and starts those, and takes the others away. `make check-services` does
  it by hand (`CHECK_SERVICES=postgres,nats`, or `DOWN=1`). A profile that names another service
  later needs `make add-repo` again. `CHECK_SERVICES_MEM_LIMIT` and `CHECK_SERVICES_TMPFS_SIZE`
  are the limits of each.
- **On Kubernetes** there are none yet: the sockets are this compose project's volumes. A profile
  that names services is not judged there.

**A further service, or another version:** a table in `deploy/services/services.toml` (its head
explains each key), a stage of the same name in `deploy/Containerfile.services` with its image
in `deploy/images.lock` and its licence in `conventions/licensing.md`, and `check-<name>` in
`deploy/compose.services.yaml`. `tests/test_lane_d_services.py` says what is missing.

## The shapes: eight projects that show it

`tests/fixtures/stacks/<name>` holds a small project of each kind, as somebody would bring it,
without a profile. Beside each, under `_with/<name>/`, are the profile `make profile-init`
proposes for it, unedited, and two changes: `green.patch`, and `failing.patch`, whose test
fails. `worker-supabase` has a third, `unsafe.patch`: a migration that squawk refuses.

| shape | what it is | what runs in the gate |
|---|---|---|
| `nest-postgres-buf` | NestJS on Node 22, Protobuf with buf, an outbox from Postgres to NATS | oxlint, tsc, buf, Vitest and its end-to-end suite beside PostgreSQL and JetStream |
| `fastapi-pgvector` | FastAPI on Python 3.12, search by vectors | ruff, mypy, pytest beside PostgreSQL with pgvector |
| `vite-react-bun` | Vite, React 19, TypeScript, Tailwind, bun | eslint, tsc for each project, Vitest, the build |
| `worker-supabase` | a Cloudflare Worker and Supabase migrations | squawk on the change's migrations, tsc, Vitest inside workerd, `wrangler deploy --dry-run` |
| `express-jsonschema` | an Express service with JSON Schema | eslint, Node's own test runner |
| `expo-jest` | an Expo app | eslint, tsc, Jest. Native builds need Xcode or the Android SDK: they are not run, and the profile says so |
| `python-scientific` | numpy, scipy, pandas, and JAX for a GPU | ruff, mypy, pytest without the tests marked `gpu`. JAX is installed; what it brings for CUDA is left out, and the profile lists it |
| `policy-opa-semgrep` | OPA policies, Semgrep rules, a Kyverno policy | `opa check`, `opa test`, Semgrep's rules and their examples, `kyverno test` |

- `./scripts/lane_d_proofs.sh shape <name>` proposes, builds and judges one without a server.
- `./scripts/lane_d_shapes.sh <name>` brings one to the running swarm with `make add-repo` and
  opens the two changes as pull requests: the failing one stays open until the script closes it at
  its end, the other is merged. The copy is the active repository afterwards.

**A further shape, or a change of one:** the project in `tests/fixtures/stacks/<name>`; its
profile, as `make profile-init TARGET=<a copy of it>` writes it, and the two changes in
`_with/<name>/`. The first line of `failing.patch` is `Fails: <the name of the test>`, which has
to be in the red gate's output. An `unsafe.patch`, if there is one, begins with what the check
before the tests says (`Fails: …`) and what the change does (`It …`). Then its row in the table
above; `tests/test_lane_d_stacks.py` finds it by its folder.

What the proposals do not reach:

- `[tests] run` is one command. In a repository with several kinds of tests (OPA and Semgrep) it
  is the first one's; the others' files are under `also`, protected like the rest, and run by
  the full stage. A bug fix has to bring a test that `run` runs.
- **A further suite** (`"test:e2e": "vitest run --config …"`) becomes a check of its own, and its
  files go under `also` where the usual command surely does not run them. What it cannot take
  over (`playwright test`, `turbo run test`, a script with more in it than the runner and its
  words) and projects of their own below the root are named at the head of the profile.
- Generated code is not compared with what `buf generate` gives today.
- A linter of JavaScript is asked about the files of a change, not about the whole repository.
- No check runs Supabase's migrations: squawk reads them. A repository's own settings
  (`.squawk.toml`) have the say over the one rule the proposal leaves out.
- A package installed after the image was built is not in it: a change of dependencies needs
  `make add-repo` again (`docs/RUNBOOK.md`).
- A browser, a simulator, a GPU, Cloudflare's or Supabase's own servers: none of them is there.

## The local Forgejo: which version, and whose data

The local git server is the current long-term release of Forgejo, 15, which its makers support
until July 2027. The series before it, 11, has had no fixes since July 2026 and can still be
chosen: `FORGEJO_SERIES=11 make start` (the setting is kept in `deploy/.env`;
`FORGEJO_SERIES=15 make start` goes back). The runner of the local check has versions of its
own; the one in `deploy/images.lock` works with both.

- **The first start on 15** keeps a whole copy of the data 11 had, then carries the data over:
  repositories, accounts, tokens, pull requests and rules are there as before. People sign in
  again, once. Afterwards `make start` registers the runner with the new server.
- **Each series has its own data.** Chosen again, it goes on where it was left; what was made on
  the other stays with the other and is never mixed in or deleted. `make start` and `make
  forgejo-provision` say whose data the server has. A series that never ran here begins with
  the data of the one before, or empty when it is the older one.
- **The accounts belong to the data**, and so do their passwords: `<name>.password` in
  `deploy/.secrets` is the one of the server that runs, `<name>.password.<series>` keeps each.
- **The copies** are in the volume `forgejo-kept`, one folder for each series, as large as the
  data. Without room for it and for the way back the server does not start and says so; nothing is
  changed then.
  When 11 is no longer wanted: `docker run --rm --user 0 -v deploy_forgejo-kept:/kept
  swarm-agent:dev rm -rf /kept/11`. It takes 11's data with it for good.
- **To carry 11's data over once more**, in place of what 15 has, rename `/kept/15` in that volume
  while 11 runs, then choose 15.

**A newer Forgejo:** its image in `deploy/compose.yaml` (with `SERIES`) and in `deploy/images.lock`;
a file `deploy/forgejo/series-<n>.yaml` like that of 11 for each series that can still be chosen;
the number in `mk/lane-d.mk`. `tests/test_lane_d_forgejo.py` holds these together, and
`./scripts/lane_d_proofs.sh carried` and `eleven` show the data's way.
