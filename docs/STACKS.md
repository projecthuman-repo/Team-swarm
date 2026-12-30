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

- **Off:** `SWARM_CANON=0` leaves out both the guidance and the stage. A repository without a
  checks profile has neither.
