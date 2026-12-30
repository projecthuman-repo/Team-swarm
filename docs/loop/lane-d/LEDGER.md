# Lane D — ledger

Every file, command, variable or default this lane touched. Nothing is removed.

| item | status (kept / extended / new) | row, and the switch where a default is new |
|---|---|---|
| `make lane-d-check`, `scripts/lane_d_check.sh`, `mk/lane-d.mk` | new | D0 |
| `Makefile` | extended | D0 — its last line includes `mk/*.mk`; every target is what it was |
| `scripts/finish_record.sh` | extended | D0 — for this lane's table everything but documents and reports is code, as for the product round's, and a row ends with its command; the other tables as before |
| `conventions/extensions.d/lane-d.toml` | new | D0 |
| `tests/test_lane_d_check.py` | new | D0 |
| `docs/loop/lane-d/` | new | D0 |
| `conventions/canon.toml`, `agent/canon.py`, `agent/manifests.py`, `tests/test_lane_d_canon.py`, `docs/STACKS.md` | new | D4 |
| the gate's stage `canon`, before fast | new | D4 — **on by default for a repository with a checks profile; `SWARM_CANON=0` leaves out the stage and the guidance** |
| `SWARM_CANON` | new | D4 — `deploy/agent-settings.toml`, `.env.example`; read by the agents, the gate's sandbox and the sealed gate |
| `.swarm/checks.toml` | extended | D4 — `[canon]` (`allow`, `[[canon.entry]]`); a profile without it means what it did |
| the guidance the model reads | extended | D4 — the canon beside AGENTS.md, only with a checks profile |
| `agent/sandbox.py`, `agent/ci_sandbox.py`, `agent/sealed_gate.py`, `agent/checks_profile.py` | extended | D4 — marked lines that call `agent/canon.py`; a red canon is the pull request's stage `canon` |
| `scripts/lane_d_proofs.sh` | new | D4 — `canon` |
| `docs/RUNBOOK.md`, `conventions/checks-profile.md` | extended | D4 |
| `deploy/tools.lock`, `deploy/tools/`, `deploy/target/place_tools.py`, `deploy/target/no_child.cjs`, `agent/toolchain.py` | new | D1 — the tools a profile can name, each with its version, its addresses for both architectures and their checksums |
| `.swarm/checks.toml` | extended | D1 — `[toolchain]` reads bun, deno, poetry, buf, protoc, opa, semgrep, kyverno, supabase, wrangler, squawk; `[[toolchain.tools]]` for further ones; `containerfile`; `python_skip`. A profile without them builds the image it built (proof `unchanged`) |
| `deploy/Containerfile.target`, `scripts/target_image.py`, `scripts/target_build.sh` | extended | D1 — `TARGET_BASE`: the agent image, or the stage with the profile's tools |
| `scripts/target_base.sh`, `scripts/target_conformance.py` | new | D1 — a repository's own Containerfile, and what its image must still be |
| `scripts/profile_stack.py`, `scripts/profile_gpu.py`; one marked line in `scripts/profile_init.py` | new | D1 — what `make profile-init` proposes for these tools, and `make add-repo` commits in a repository without a profile; **`PROFILE_STACK=0` is the proposal of before** |
| `PROFILE_STACK` | new | D1 — `.env.example`; read by `scripts/profile_init.py`, handed on by `scripts/add_repo.sh` and `mk/lane-d.mk` |
| `yarn.lock` of Yarn 3 and later | new | D1 — it ended the build before (`--frozen-lockfile` is Yarn 1's); Yarn 1's is installed as it was |
| `[protected]` of this repository's `.swarm/checks.toml` | extended | D1, D4 — `deploy/tools/**` and `conventions/canon.toml`: a person changes them |
| `deploy/Containerfile.agent`, `deploy/Containerfile.codex`, `.dockerignore` | extended | D1, D2 — the lock, the services' settings and the modules travel in the images that judge |
| `conventions/licensing.md` | extended | D1 — one row for each tool that ends in an image |
| `tests/test_lane_d_toolchain.py`, `tests/fixtures/toolchains/`, `tests/fixtures/conftest.py` | new | D1 |
| `.swarm/checks.toml` | extended | D2 — `[services]`; a profile without it is judged as before (proof `alone`) |
| `deploy/services/services.toml`, `deploy/services/serve.py`, `deploy/Containerfile.services`, `deploy/compose.services.yaml`, `scripts/services.sh`, `scripts/services_lib.sh`, `agent/services.py` | new | D2 — PostgreSQL 16 with pgvector and Apache AGE, Valkey, NATS, SeaweedFS, Apicurio, OpenBao beside the checks; the images are `swarm-check-*:dev`, made on this machine |
| `CHECK_SERVICES` | new | D2 — which of them run; `make add-repo` writes it from the profile; **unset = none, as before** |
| `CHECK_SERVICES_MEM_LIMIT`, `CHECK_SERVICES_TMPFS_SIZE` | new | D2 — the limits of each |
| `make check-services` | new | D2 — start or refresh them by hand; `DOWN=1` takes them away |
| `agent/strays.py` | new | D2 — a program a command left running ends with it; **only where a profile names services**, elsewhere as before |
| `scripts/add_repo.sh`, `scripts/escalation_lane.sh`, `scripts/forgejo_gates.sh`, `scripts/triage_lessons.py` | extended | D2 — a marked line each: start the services, hand their sockets on, pass over a run that was no verdict (`triage_lessons.py`: one word of a comment only) |
| `agent/sandbox.py`, `agent/candidates.py`, `agent/ci_sandbox.py`, `agent/ci_checker.py`, `agent/gate_entry.py`, `agent/sealed_gate.py`, `agent/pull_requests.py` | extended | D2 — every run of a profile's tests has the services beside it; without them there is no verdict |
| `deploy/images.lock`, `conventions/licensing.md` | extended | D2 — Apache AGE; the services' rows |
| `tests/test_lane_d_services.py`, `tests/test_lane_d_strays.py`, `tests/fixtures/services/` | new | D2 |
| the local Forgejo | **new default** | D5 — 15 (the LTS) in place of 11; **`FORGEJO_SERIES=11` is the one of before**, with its own data |
| `FORGEJO_SERIES` | new | D5 — read by `mk/lane-d.mk` from the shell or `deploy/.env`; `make start` keeps it |
| `deploy/forgejo/series.sh`, `deploy/forgejo/series-11.yaml`, the volume `forgejo-kept` | new | D5 — each series has its own data; what is there is kept before another starts |
| `deploy/compose.yaml`, `deploy/images.lock`, `conventions/licensing.md` | extended | D5 — Forgejo 15.0.15 beside 11.0.16; the runner stays 13.3.0 |
| `scripts/forgejo_provision.sh`, `scripts/forgejo_gates.sh`, `scripts/start.sh` | extended | D5 — says whose data the server has; `<name>.password` is the running server's, and `<name>.password.<series>` keeps each; `--secret-stdin=true`; the runner starts again with a new server; the setting is kept |
| `docs/STACKS.md`, `docs/TROUBLESHOOTING.md` | extended | D5 |
| `tests/test_lane_d_forgejo.py`, `tests/fixtures/forgejo/` | new | D5 |
| `tests/fixtures/stacks/<name>/`, `tests/fixtures/stacks/_with/<name>/`, `tests/test_lane_d_stacks.py` | new | D3 — eight small projects, the profile proposed for each, a good change and a failing one |
| `scripts/lane_d_shapes.sh`, `scripts/lane_d_proofs.sh shape <name>` | new | D3 — one shape on the running swarm; one without a server |
| `scripts/profile_stack.py` | extended | D3 — proposes further runners, suites, linters, services said in parts, GPU packages and markers; `make profile-init` only proposes |
| `[toolchain] node_writes`, `[toolchain] ignore`, `[tests] also` | new | D3 — **unset = as before** |
| `agent/toolchain.py`, `agent/checks_profile.py`, `agent/sandbox.py`, `scripts/target_image.py`, `deploy/Containerfile.target` | extended | D3 — the three keys |
| `.swarm/checks.toml` | extended | D3 — `ignore`: the lockfiles of the fixtures and of `deploy/tools/` are not this repository's own |
| `docs/STACKS.md`, `conventions/checks-profile.md` | extended | D3 |
| `agent/stack_gate.py` | new | D7 — what lane D asks in `agent/sandbox.py` and `agent/candidates.py`, moved into a module of its own behind marked lines |
| `scripts/help.sh` | extended | D7 — `make help` shows the targets of `mk/*.mk` too |
| `scripts/escalation_lane.sh` | extended | D7 — `SWARM_CANON` of `deploy/.env` reaches the escalation lane's gate |
| `scripts/lane_d_proofs.sh on15`, `rights`; `tests/fixtures/toolchains/{managers,older}/`, `tests/fixtures/toolchains/tools/yarn4/`, `tests/fixtures/stacks/_with/worker-supabase/unsafe.patch`, `tests/fixtures/canon/shipped.toml`, `lane_d_proofs.sh suite` | new | D7 — what the completeness reading missed |
| `scripts/product_lib.sh`, `scripts/forgejo_setup.sh` | repaired | D7 — `put_setting` writes an empty value with quotes (`NAME= # …` is the value `# …` for compose); the labels are read until a page comes again, not only until an empty one |
| `docs/REFERENCE.md`, `docs/TROUBLESHOOTING.md` | extended | D7 — the three switches; `./scripts/services.sh down` before the project is taken away |
| `deploy/k8s/install.sh` | extended | D6 — it had never run. Every chart and image fixed, k3s's installer by checksum; it can run again; `KUBECONFIG=<file>` takes a cluster that is there. Its steps for a cluster of several machines are the default as before |
| `SINGLE_NODE=1`, `IPV6=0` (of `install.sh`) | new | D6 — one machine; a kernel without IPv6. **Unset = as before** |
| `deploy/k8s/values/`, `deploy/k8s/single-node/`, `deploy/k8s/openbao.sh`, `deploy/k8s/streams.yaml`, `deploy/k8s/networkpolicy-apiserver.yaml`, `deploy/k8s/node/` | new | D6 |
| `deploy/k8s/networkpolicy-default-deny.yaml`, `deploy/k8s/coredns-custom.yaml`, `deploy/k8s/swarm-dns.yaml` | extended, new | D6 — the namespace's pods ask a name server that knows the cluster's names alone; the policy named the cluster's own before. **There is no switch: agents have no way out.** `install.sh` refuses a cluster whose CoreDNS is not k3s's |
| `deploy/k8s/embeddings.yaml`, `embeddings-model-pull.yaml`, `embeddings-model-pull-dns.yaml` | extended, new | D6 — the one-time pull of the model needs the registry's name too |
| `deploy/k8s/no_way_out.sh` and the ConfigMap `no-way-out`; `NO_WAY_OUT_LIMIT` (seconds), `NO_WAY_OUT_NEIGHBOUR` (who has to answer), `NO_WAY_OUT_NAMES` (who must not, beside the API server; all three in the script) | new | D6 — the first container of the agents', PostgreSQL's and a skill's pods: nothing of them starts before the network policy holds. **There is no switch, for the same reason** |
| `deploy/k8s/skill-runner.yaml` | extended | D6 — that container, and no ping |
| k3s's range of node ports, 32766 and 32767 in a k3s that `install.sh` makes (30000 to 32767 before) | changed | D6 — a policy does not close them. It stands in `/etc/rancher/k3s/config.yaml.d/00-swarm.yaml` (`deploy/k8s/node/k3s.yaml`): **another range there, and a restart of the machine, change it back**; where the owner's settings name a range already, or a k3s is there, nothing is written |
| `deploy/k8s/agent-backend.yaml`, `agent-roles.yaml`, `litellm.yaml` | extended | D6 — the injector's annotations (`vault.hashicorp.com/*`), a key for the client of a local model, `FORGEJO_URL`, dead processes are reaped |
| `scripts/k8s_node.sh`, `scripts/k8s_forward.py`, `scripts/k8s_task.sh`, `scripts/k8s_ways_out.py`; `make k8s-node`, `make k8s-task`; `K8S_NEED_DISK` | new | D6 — a node in a container, and one task through it |
| `deploy/images.lock`, `conventions/licensing.md` | extended | D6 — the images of the cluster |
| `docs/RUNBOOK.md` (§7, §14), `docs/REFERENCE.md`, `docs/TROUBLESHOOTING.md` | extended | D6 |
| `tests/test_lane_d_k8s.py` | new | D6 |
