# Lane G — state

Facts of the machine and the running account. What is done is not read from here:
`make lane-g-check` decides it from artifacts.

- start: 2026-12-30T02:14:07Z, 4 processors
- limits: 16 core hours in part one (until 06:14Z), 48 in part two; 40 USD of the owner's
  API credit in both; 10 `login` runs in both
- unit G3b (F-10), asked for by the owner's reviewer session: start 2026-12-30T08:37:00Z, at
  most 8 core hours, which count against part two's 48
- spent: see the last journal entry and the cost column of `evidence.tsv`

## The machine (G0, 2026-12-30)

- a GitHub codespace, Ubuntu 24.04.5 in a container, Linux 6.8.0-1073-azure, x86-64
- processors: 4; memory: 15 GiB, no swap; no GPU (`nvidia-smi` is not there)
- user: `codespace`, uid 1000, in the group `docker`, `sudo` without a password
- disk: `/`, `/workspaces` and `/var/lib/docker` share 32 GB, 18 GB free;
  `/tmp` is a disk of its own, 118 GB, 107 GB free, emptied when the codespace stops
- Docker 29.9.2, Compose 5.6.1, buildx 0.38.1, cgroup v2, overlayfs on a **containerd of
  its own**, whose root (`/var/lib/containerd`) holds the images: both had to move
- port 2222 on every address is the codespace's own `sshd`
- Claude Code 2.1.358; no `codex`; Python 3.14.2, Node 24.22.2; no `uv`, `syft`, `psql`
- `~/.team-swarm/anthropic.key`: there, not empty (never read)
- `packs-local/`: not there; excluded in `.git/info/exclude` all the same

## Docker's data on /tmp

`dockerd` and its `containerd` were stopped and started again with their roots on `/tmp`.
`/tmp` has a default ACL here that takes `x` from others; a root that inherits it gives every
container a `/` its ordinary users cannot enter (Postgres: `stat …docker-entrypoint.sh:
permission denied`). So the two directories are made without it first:

    sudo python3 -c 'import os
    for d in ("/tmp/lane-g-docker", "/tmp/lane-g-containerd"):
        os.mkdir(d)
        for a in os.listxattr(d): os.removexattr(d, a)
        os.chmod(d, 0o711)'
    sudo setsid containerd --config /etc/containerd/config.toml --root /tmp/lane-g-containerd
    sudo setsid dockerd --containerd /run/containerd/containerd.sock --dns 168.63.129.16 \
      --data-root /tmp/lane-g-docker

To begin again: stop both, `sudo umount /tmp/lane-g-docker` (dockerd mounts it onto itself),
then remove the directories. `docker info`: root `/tmp/lane-g-docker`, driver overlayfs.
After a stop of the codespace all of it is gone and the codespace's own daemon runs again:
the lines above, then `make start`.

## Tools for the tests

`python3 -m venv /tmp/lane-g-uv && /tmp/lane-g-uv/bin/pip install uv==0.11.32`, that
directory first on PATH, then `UV_PYTHON=3.12 uv sync --frozen --group agent --group dev
--extra orchestration`; `scripts/finish_tools.sh` brought syft 1.58.0 and percli 0.55.1.
