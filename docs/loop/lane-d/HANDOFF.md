LANE-D: READY

# Lane D — handoff

The charter is `CHARTER.md`; the verdict is `make lane-d-check`, whose last line is the
first line here. The machine comes back with `make finish-up` (traps: `../HANDOFF.md`).

**Now:** D0 to D7 are done. Every row of `evidence.tsv` was recorded on one commit, `e66261e`, against
the running swarm where the row needs one. What each row brought is in `docs/STACKS.md` and
`docs/RUNBOOK.md` §14, why it is so in `DECISIONS.md`, what changed in `LEDGER.md`.

**For lane A, when it folds this in:**

- `docs/USER_GUIDE.md`, "Removing everything": `./scripts/services.sh down` comes first, and the
  volumes `deploy_check-*` and `deploy_forgejo-kept` belong to what is removed.
- Release note: a repository added under 4.4 has a profile without `[canon]`. Built on something the
  canon avoids, it is red when a change adds more of it, until its owner allows it
  (`docs/STACKS.md`, "Changing it"). `SWARM_CANON=0` turns the canon off.
- Release note: the local Forgejo is 15; `FORGEJO_SERIES=11 make start` is the one of before.
- Release note: `deploy/k8s/install.sh` gives a k3s that it installs the node ports 32766 and 32767
  alone (`docs/RUNBOOK.md` §14); one that is there is left as it is.
- `make help` shows the targets of every `mk/*.mk`.
- A merge that touches what a row's proof runs through makes that row stale, and `make lane-d-check`
  names it. To record it again: the row's command is the sixth column of `evidence.tsv`, given to
  `./scripts/finish_record.sh docs/loop/lane-d/evidence.tsv "<name>" -- <command>` with everything
  committed and `make start` run on that commit. D5's rows on the running server want the sandbox
  as the active repository, `make ci-local` wants the machine for itself, and the check wants
  `git fetch origin feature/stack:refs/remotes/origin/feature/stack` in a clone of one branch.

**Not verified here**, and why:

- arm64, and models that write the changes on the eight shapes: lane M's machine. The good and the
  failing change of each shape are made by hand, D6's task has a scripted model.
- macOS and podman for the scripts of D2, D5 and D6 (Linux and Docker here; bash 3.2 by its rules and
  in parts); an administrator of Forgejo with a second factor.
- The Kubernetes path on more than one node, under systemd with k3s's own installer (the node here is
  a container), with a GPU and vLLM, with a registry, with Kata, with IPv6, with helm 3; its
  LiteLLM, embeddings and headroom; a real pull of a model there. The default mode, not
  `SINGLE_NODE=1`, came to its end once and has seen no task.
- A skill under gVisor ran once by hand, with gVisor's own way of setting the OOM score turned off for
  this machine. It can ping (`docs/RUNBOOK.md` §14), and `network = "none"` was not tried.
- jax, TensorFlow and XGBoost without their CUDA libraries were installed and compute; no image with
  CUDA libraries was built, and no GPU was there.
