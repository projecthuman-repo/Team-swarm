# Licensing — the three-zone model (Lean & Precise L3.1)

The swarm separates **what it talks to**, **what its code links**, and
**what it ships**. Each zone has its own rule; the license gate
(`.forgejo/scripts/license_gate.py`) enforces B and C on every PR and is
fail-closed for anything that ships.

| zone | what | rule | gate |
|---|---|---|---|
| **A** | network services the swarm calls over a socket, each in its own container (no linking, no redistribution of modified code) | any OSI-approved license | `--zone A` prints the table below, exits 0 |
| **B** | everything linked or imported by swarm code anywhere in the repo (runtime, dev and CI tooling, every lockfile) | no AGPL, SSPL, BUSL/Business Source, Commons Clause | `--zone B` (default path `dir:.`) — denylist |
| **C** | what is distributed: the contents of the images the swarm builds and the code it ships — `agent/ ingest/ relay/ skills/ scripts/`, the Python closure of each image (`uv export` from `uv.lock` for the agent, ingest, headroom and codex images, by name and version) the relay's npm closure (`relay/package-lock.json`) and the Codex lane image's (`deploy/codex/package-lock.json`) | permissive only: MIT, Apache-2.0, BSD-2/3-Clause, MPL-2.0, ISC, 0BSD (+ PostgreSQL, PSF, Python-2.0, CNRI-Python, Unlicense, CC0, BlueOak, MIT-CMU, MIT-0, Zlib); anything else blocks | `--zone C` (default) — fail-closed allowlist |

**Image contents are Zone C.** Every image built from `deploy/Containerfile.*`
(agent, ingest, relay, headroom, codex) ships only Zone C application code and
dependencies. The OS base layers they start from (`python:3.12-slim`,
`node:22-slim` builder, `gcr.io/distroless/nodejs22-debian12`) are
distribution aggregates under their own package licenses (glibc LGPL,
bash/coreutils GPL in Debian slim); they are platform, not swarm code, and
no swarm code links against a GPL library from them.

**Bundled runtime libraries.** The same reasoning covers one more case, and
only when it is written down: a third-party wheel that ships an unmodified
shared library of the GCC runtime inside it (numpy and scipy bundle
`libgfortran` and `libquadmath`). Such a wheel passes Zone C only with a
version-pinned row per library in
[Bundled-runtime acknowledgements](#bundled-runtime-acknowledgements), and
a row may carry only `GPL-3.0-or-later WITH GCC-exception-3.1` or
`LGPL-2.1-or-later`. A row clears only the family of its own license (GPL,
LGPL): if the same text also names AGPL, EPL, CDDL, EUPL, SSPL, a
proprietary or non-commercial term or Creative Commons, the package still
blocks, and the message names the family the rows do not cover. Before the
scan the gate removes five verbatim sentences of the standard GPL-3.0 text
and of the GCC Runtime Library Exception — section 13 ("Use with the GNU
Affero General Public License") among them — because a publisher who
reproduces those license texts would otherwise appear to be under the
families they merely mention. The gate prints the acknowledged packages,
and the families found in their text, on every run.

**Where the verdict comes from.** For Python, from the publisher: the gate
reads pypi.org's metadata for the exact version in `uv.lock` (cached in
`.cache/license-gate/`) and takes, in this order, the SPDX
`license_expression`; else the `license` field when it is a short SPDX
expression; else the `License ::` trove classifiers through a fixed map
("BSD License" → `BSD-2-Clause OR BSD-3-Clause`, …). Packages in an image
closure are judged by the allowlist. Lock entries in no image — the opt-in
extras and the dev tools — are not distributed and are judged by the
Zone B denylist. `license_gate.py --zone C --python-only` runs this part
without syft; `make ci-local` runs it on every change. The code directories
and the npm lock are scanned by syft. A `node_modules` that `npm install` made
there is left out while git tracks none: it is in no image (`.dockerignore`), and
the lock is a scan path of its own. Zone B leaves out nothing.

**Zone C is fail-closed in both directions.** A license outside the
allowlist blocks, and so does a package with *no* declared license — unless
it has a row in [License overrides](#license-overrides), which is judged by
the same allowlist. A row can never launder a license: when the publisher
gives no SPDX expression and the license text or the classifiers name a
copyleft or proprietary family (GPL, LGPL, AGPL, EPL, CDDL, EUPL, SSPL,
proprietary, non-commercial, Creative Commons), the package blocks whatever
its row says; the same holds for free text syft reports as `LicenseRef-…`.
A metadata fetch that fails, a failed `uv export`, a failed scan, a scan
that finds nothing or a lockfile that yields no package is exit 2: the gate
needs pypi.org (or a warm cache) and fails, rather than passes, without it.

## Services (Zone A)

Every compose service and Kubernetes image the swarm runs but does not build. The
image cells are the references themselves: `make images-update` rewrites them.

| service | image | license | zone | notes |
|---|---|---|---|---|
| NATS JetStream | `nats:2.12.15@sha256:0764f1952d72e92e35ad8b152da0f9652a49cb1186b6445fdd45131d81ad6d7e` | Apache-2.0 | A | message bus |
| Postgres + pgvector | `pgvector/pgvector:1.0.0-pg16@sha256:e6d8e5e37ceb25639628e11ca011b90ff6f2b7beb9c2698b2575f3b0038a4c30` | PostgreSQL | A | source of truth, vector memory |
| Apicurio Registry | `apicurio/apicurio-registry:3.3.1@sha256:8d9e4b255197cb7e31fdf407b333c36490d1e9da4065e0e1b57296b076372096` | Apache-2.0 | A | Protobuf schema registry |
| Valkey | `valkey/valkey:9.0.9@sha256:81b77c3a752eb99f0f7dcf8a3d02597417746bda602a8ecf07d0f156c956b1fa` | BSD-3-Clause | A | locks, budgets, hand-off |
| SeaweedFS | `chrislusf/seaweedfs:4.59@sha256:99e4fa17c0e5e449e75faa67957a6216b4c342f9c5ab868474c25d5f028c3aef` | Apache-2.0 | A | artifact store |
| OpenBao | `openbao/openbao:2.5.0@sha256:d24890f589bc57658a43c18faab2afc4fbedaadad3806d5a638e1adaed2dff8d` | MPL-2.0 | A | leased secrets |
| Ollama | `ollama/ollama:0.40.25@sha256:d77166071334b4e4f1047054cbf9492e444b2d34dcd4b4dea571ef3aeeed896d` | MIT | A | Tier A inference |
| Model forwarder | `python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76` | PSF-2.0 (Python), Debian packages' licences | A | `MODEL_SERVER=host` only: runs `deploy/model_forward.py` |
| Tunnel to a model server | `swarm-tunnel:dev` | PSF-2.0 (Python), BSD (OpenSSH), Debian packages' licences | A | `MODEL_SERVER=remote` only (PHC-fit round, A2): built on this machine by `deploy/Containerfile.tunnel`; an unmodified SSH client and `deploy/model_tunnel.py`, reached over a socket, never distributed |
| vLLM | `vllm/vllm-openai:v0.36.0@sha256:690e6f539ad5745f0637f6eb0aff180733778e80c3a15fbed66952b131456aa2` | Apache-2.0 | A | `--profile vllm`, Tier B |
| LiteLLM | `ghcr.io/berriai/litellm:v1.115.1@sha256:77a5829661ef3bcf03ba661ce9e59668ceaab6e1d1dc6dc52b14811209c43110` | MIT | A | `--profile litellm`; core only, `enterprise/` unused |
| Qdrant | `qdrant/qdrant:v1.21.0@sha256:2cbc4543e574deb7df55e41eea0acfe577765ed5c3eebd850e9b6000466aeb23` | Apache-2.0 | A | `--profile qdrant` |
| Forgejo | `data.forgejo.org/forgejo/forgejo:15.0.15@sha256:bdd1a2a2f684d323e865dfcfa0344ce2c84a9b2a0565b7721d18b1ca79080749` | GPL-3.0-or-later | A | `--profile forgejo`; isolated service, API over HTTP only |
| Forgejo 11 | `data.forgejo.org/forgejo/forgejo:11.0.16@sha256:946243edbab116d5bb78b73ea68af6f3d69229ba1b1ed958dd82c3481167f3e0` | GPL-3.0-or-later | A | `FORGEJO_SERIES=11` only; isolated service, API over HTTP only |
| Forgejo runner | `data.forgejo.org/forgejo/runner:13.3.0@sha256:99467ac759767c1e47088d766dc452d70a64cd737b077e9a374cf97927c2f015` | GPL-3.0-or-later | A | `--profile gates` (P2); the unmodified image, isolated: never copied into an image of the swarm |
| Gate checker | `swarm-agent:dev` | the swarm's own image (Zone C) | A | `--profile gates`; listed because compose names it |
| Gate sandbox | `${AGENT_IMAGE:-swarm-agent:dev}` | the swarm's own image, or the target's | A | `--profile gates`; the same |
| Apache AGE | `apache/age:release_PG16_1.6.0@sha256:16aa423d20a31aed36a3313244bf7aa00731325862f20ed584510e381f2feaed` | Apache-2.0 | A | its extension's three files, copied into the service image `check-postgres` (below) |
| Services beside the checks | `swarm-check-postgres:dev`, `swarm-check-valkey:dev`, `swarm-check-nats:dev`, `swarm-check-seaweedfs:dev`, `swarm-check-apicurio:dev`, `swarm-check-openbao:dev` | the services' own, above; Python (PSF-2.0) and the swarm's `deploy/services/serve.py`; Apicurio's Java is GPL-2.0-only WITH Classpath-exception-2.0 | A | `CHECK_SERVICES` (PHC-fit round, D2): built on this machine by `deploy/Containerfile.services` from the images of this table, unmodified programs, reached over a socket, never distributed |
| OpenSearch | `opensearchproject/opensearch:2.19.9@sha256:a18d1ba5245830372a50c159074e35caefbd9bf8300a3183815a5b6bae181b43` | Apache-2.0 | A | `--profile observability` (logs) |
| Langfuse | `langfuse/langfuse:2.95.11@sha256:85c278dcab96c15db94191a5c1664f85aba2d7fb6771a00e99681c902c4b7015` | MIT | A | `--profile observability` (LLM traces); `ee/` unused |
| Jaeger | `jaegertracing/jaeger:2.22.0` | Apache-2.0 | A | `--profile observability` (traces, L3.2) |
| Prometheus | `prom/prometheus:v3.15.1` | Apache-2.0 | A | `--profile observability` (metrics, L3.2) |
| Perses | `persesdev/perses:v0.55.1` | Apache-2.0 | A | `--profile observability` (canonical dashboards, L3.2) |
| OpenObserve | `public.ecr.aws/zinclabs/openobserve:v1.3.0@sha256:8a7a4e2ea1b7e5ca8b38291e16921ac6c141c2f7370ce45b00e0eb8225c048b9` | AGPL-3.0 | A | `--profile openobserve`; optional swap, unmodified, over HTTP |
| Grafana | `grafana/grafana` (operator-run) | AGPL-3.0 | A | option: import `deploy/observability/grafana-sla.json`; unmodified, over HTTP |
| Strix sandbox | `ghcr.io/usestrix/strix-sandbox:1.3.0` | Apache-2.0 (Strix) + the licenses of the security tools inside the image | A | started by the Strix CLI on the security-lane host (`make strix`, `STRIX_IMAGE`; v4.2 T8, review R10) — the tag is the default the locked strix-agent 1.7.0 declares. Pulled and run unmodified, never built or redistributed by the swarm, in no compose file |
| k3s | `rancher/k3s:v1.36.8-k3s1@sha256:be6b5f16c4979560eb7a6450470bff646e84e7c1f00d6cfc473c6c0894b2a834` | Apache-2.0 | A | Tier B (lane D, D6): the node of `scripts/k8s_node.sh`; a machine with systemd gets the same version by k3s's own installer |
| Helm | `alpine/helm:4.3.3@sha256:7a67b35df96f2ebc295072d4748a82853224c8ea70eed5aaddc107482d0589ba` | Apache-2.0 (Helm), MIT (the image's recipe) | A | `scripts/k8s_node.sh` copies the program out of it; it runs on the machine, in no pod |
| Istio's control plane | `istio/pilot:1.32.2-distroless@sha256:7cb5829019fb2deca57842492375d535e8b1167a2885e9de56c63b061f7d1e5c` | Apache-2.0 | A | Tier B: the ambient mesh; the tag follows the version of its chart |
| Istio's CNI | `istio/install-cni:1.32.2-distroless@sha256:b0bd3cd19a21eddb8c776d7a7f79d00eec00c71a78e4b996d7f6147f4e01e419` | Apache-2.0 | A | the same, on every node |
| Istio's ztunnel | `istio/ztunnel:1.32.2@sha256:eb7b0c68a2697bf5f95736e3a08271b26d56469e6116f47ebd3a4c4b85b5d114` | Apache-2.0 | A | the same: what encrypts between pods, on every node |
| OpenBao's injector | `hashicorp/vault-k8s:1.7.6@sha256:55e27b080c9b0469fd420dfb3631243488c6319504b779423caa46c529a95490` | MPL-2.0 | A | Tier B: the one OpenBao's chart brings; Vault itself, under the BUSL, is not used |
| NATS config reloader | `natsio/nats-server-config-reloader:0.25.0@sha256:24bacde6b844f8875f93424ed153d33b3d9e9367fcccc14b683eb71fab3a4d8c` | Apache-2.0 | A | Tier B with more than one NATS server |
| nats-box | `natsio/nats-box:0.20.2@sha256:5162fca0f56ebe6f78e612e1ded143ce978e088393476033020e6251358dba6f` | Apache-2.0 | A | Tier B: the `nats` program of the Job that makes the streams (`deploy/k8s/streams.yaml`) |
| OpenSearch, Tier B | `opensearchproject/opensearch:3.10.1@sha256:e4376b22e50c281676aba06a35eefcb28c6481d956ac751c71f2a4551eb4a108` | Apache-2.0 | A | the version of its chart (3.11.0); not with `SINGLE_NODE=1` |

k3s starts pods of its own, whose versions it chooses by tag (no digest): CoreDNS,
`rancher/local-path-provisioner`, Kubernetes' pause and metrics-server, each Apache-2.0.
The Helm charts of `deploy/k8s/install.sh` are fetched at the version on their line and put
into no image: Istio's, NATS's, OpenSearch's and Bitnami's are Apache-2.0, OpenBao's MPL-2.0.

## Built images (Zone C contents)

| image | built from | contents rule |
|---|---|---|
| swarm-agent | `deploy/Containerfile.agent` | Zone C — `uv.lock` agent + gate group closure + `agent/ ingest/ skills/ scripts/ conventions/` |
| swarm-ingest | `deploy/Containerfile.ingest` | Zone C — `uv.lock` ingest group closure + `ingest/` |
| swarm-relay | `deploy/Containerfile.relay` | Zone C — esbuild bundle of `relay/` + `relay/package-lock.json` closure |
| swarm-codex | `deploy/Containerfile.codex` | Zone C — the agent image's closure (`uv.lock` agent + gate groups) + the npm closure of `deploy/codex/package-lock.json`: the Codex CLI launcher and its platform package with the native binary (`@openai/codex` 0.167.0, Apache-2.0), installed with `npm ci` + the `node` binary it needs (Node.js, MIT), copied from `node:22.24.0-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e`. npm (Artistic-2.0) and corepack, which that image carries in its global `node_modules`, are **not** copied. The Codex platform package declares Apache-2.0 but, per upstream's packaging at this tag, also carries a bundled bubblewrap (LGPL-2.0-or-later), a GStreamer/GLib runtime for voice input (LGPL-2.1) and ripgrep (Unlicense OR MIT): the build removes the first two — this lane uses neither — and fails if any of it is left; ripgrep stays (v4.2 T7.3; review of R7). The package's contents could not be listed in the session: the removal is by upstream's documented paths, the build-time check is by file name |
| swarm-headroom | `deploy/Containerfile.headroom` | Zone C — `uv.lock` headroom-proxy group closure (headroom-ai[proxy] 0.31.0, Apache-2.0) |
| swarm-engine-mini | `deploy/Containerfile.engine` (`make engine-image ENGINE=mini`) | Zone C — the agent image + the `uv.lock` engine-mini group closure (mini-swe-agent 2.4.6, MIT) in its own environment `/opt/engines/mini` (code-quality round Q12) |

`deploy/Containerfile.codex-target` (`make eval-images`) copies the Codex CLI and its node
binary from swarm-codex onto a repository's target image, for the comparison of the engines
on the owner's machine: nothing that is not in one of the two, and never shipped.

## Engine images (code-quality round Q12)

Two engines were added to compare (`AGENT_ENGINE`), each locked alone in its
own dependency group, in conflict with every other group:

- **mini-swe-agent 2.4.6** (MIT; `engine-mini`): its closure, 82 pins, passes
  the Zone C allowlist (the gate's image map has `engine`, the image built from `deploy/Containerfile.engine`). Built into
  `swarm-engine-mini`.
- **OpenHands** — `openhands-sdk` and `openhands-tools` 1.65.0 (MIT per the
  project; `engine-openhands`): the Zone C gate **refuses** its closure, so it
  is built into no image and is not evaluable here: `func-timeout` 4.3.5
  (LGPL, required by openhands-tools — no override row can clear it),
  `lmnr-claude-code-proxy` 0.2.0 (`LicenseRef-Proprietary`, via lmnr, required
  by openhands-sdk), and no license metadata on pypi.org for openhands-sdk,
  openhands-tools, agent-client-protocol, lupa and uritemplate. The group and
  its adapter (`agent/engines/openhands_run.py`) stay; its lock entries are in
  no image and pass the Zone B denylist. This round adds no override or
  acknowledgement rows; `docs/loop/OWNER_STOP.md` lists the engine.

Relocking with the two groups left every image closure and the CI
environment exactly as they were; the plain developer `uv sync` moves
filelock 3.32.7 → 4.3.2 (via virtualenv; no image).

## Target images (code-quality round Q8)

`make target-image TARGET=<checkout>` (`deploy/Containerfile.target`)
builds, on the owner's host, an image for one repository the swarm writes
code for: the agent image above, plus what that repository's checks
profile names under `[toolchain]` and a dependency cache per lockfile it
tracks. What the final image contains:

- the agent image, unchanged (Zone C, as above);
- for `node`: the `node` binary only (Node.js, MIT), copied from
  `node:<version>-slim` — never npm (Artistic-2.0) or corepack, which stay in
  the builder stages that run `npm ci` / pnpm / yarn, exactly as in the Codex
  lane image; the profile's commands run tools with `node` itself;
- the Debian packages the profile names under `apt`, from the image's own
  distribution and under their own licenses: like the dependencies below, the
  target's checks run them, nothing of the swarm links them;
- `/opt/swarm-deps/<sha256 of the lockfile>/node_modules` or `…/venv`: the
  **target repository's own dependencies**, installed from its own lockfile,
  under their own licenses. They are the target's, not the swarm's: the
  swarm's code does not link them, and they run only as the target's checks.

A target image is a local build artifact for that repository's checks. It
is not distributed and is in no image map of the license gate; whoever
builds one for a repository takes on that repository's dependency licenses,
as they would by running its tests. The swarm's own Zone C rule is unchanged
for everything the swarm ships.

### Tools a profile can name (PHC-fit round, D1)

`deploy/tools.lock` records these. One is in a target image only when that
repository's profile names it: fetched while the image is built, compared with
its recorded checksum, installed as its publisher ships it. It is a program the
repository's checks start; nothing of the swarm links it, and no image the swarm
ships has it. A tool of the profile's own (`[[toolchain.tools]]`) states its
licence there.

| tool | version | license | what is in it |
|---|---|---|---|
| `bun` | `1.5.0` | MIT | links JavaScriptCore/WebKit (LGPL-2.0-or-later) and tinycc (LGPL-2.1) statically, by its LICENSE.md |
| `deno` | `2.9.10` | MIT | links cssparser (MPL-2.0) |
| `buf` | `1.76.0` | Apache-2.0 | |
| `protoc` | `37.1` | BSD-3-Clause | |
| `opa` | `1.23.3` | Apache-2.0 | |
| `semgrep` | `1.190.0` | LGPL-2.1-or-later | from PyPI with its locked dependencies, in an environment of its own; the rules are the repository's: none of Semgrep's registry is fetched |
| `supabase` | `3.8.0` | MIT | compiled with Bun: the same statically linked parts |
| `wrangler` | `4.177.0` | MIT OR Apache-2.0 | from npm with its locked dependencies: workerd (Apache-2.0), esbuild (MIT), sharp (Apache-2.0) with libvips (LGPL-3.0-or-later) |
| `kyverno` | `1.20.0`, `1.19.2` | Apache-2.0 | 13 MPL-2.0 packages, by its NOTICE |
| `squawk` | `2.77.0` | Apache-2.0 OR MIT | |
| `poetry` | `2.5.4` | MIT | from PyPI with its locked dependencies, in an environment of its own |
| `pnpm` | the one the repository's `packageManager` names | MIT | in the builder stage only, through corepack: no image keeps it |
| `yarn` | the same | BSD-2-Clause | the same |

## Dependencies added by Lean & Precise v4.1.1

Direct additions only — the gate judges the full closure: every Python
lock entry from its publisher's pypi.org metadata (allowlist for what is in
an image closure, denylist for the rest — "Where the verdict comes from"
above) and `relay/package-lock.json` with syft. The zone column says which
of the two applies to the row today. Licences read from the installed package
metadata unless noted.

| dependency | version | license | zone | where |
|---|---|---|---|---|
| fastembed | 0.9.1 | Apache-2.0 | B — in no image | extra `embeddings` (L2.3): an option an operator installs, not in an image closure |
| ↳ onnxruntime | 1.31.1 | MIT | C | fastembed runtime; also in the headroom image closure |
| ↳ tokenizers | (lock) | Apache-2.0 | C | fastembed runtime; also in every Python image closure |
| ↳ mmh3 / loguru | (lock) | MIT | B — in no image | fastembed runtime |
| ↳ py-rust-stemmers | 0.1.8 | MIT (the wheel ships the MIT `LICENSE` file; its PyPI metadata declares nothing) | B — in no image | fastembed runtime. It has no override row: the denylist needs none. Putting it into an image closure would block until a reviewed row exists |
| tree-sitter-language-pack | 0.13.0 | MIT OR Apache-2.0 | C | already in the agent closure via aider; used by L2.4 |
| prometheus-client | 0.26.0 | Apache-2.0 AND BSD-2-Clause | C | base deps, `/metrics` (L3.2) |
| ruff / pytest | (lock) | MIT / MIT | C | group `gate` — the agent image runs the quality gate with them (Phase-3 review) |
| headroom-ai[proxy] → magika / sqlite-vec / watchdog | 1.0.3 / 0.1.9 / 7.1.0 | Apache-2.0 / MIT OR Apache-2.0 / Apache-2.0 | C | group `headroom-proxy` — the three packages the `proxy` extra adds to the lock (review R1) |
| claude-agent-sdk | 0.2.180 | MIT (the SDK). **Its wheel bundles the Claude Code CLI binary, which is under Anthropic's Commercial Terms, not MIT** | B — in no image | extra `escalation` (v4.2 T7.7): the hosted-fallback lane, opt-in and off by default (INV-027). Installing the extra accepts those terms; the gate reads only the MIT metadata. The lane is the host-run worker `make escalation` (`conventions/escalation.md`): **no image closure may contain this package** — `tests/test_r11_flow.py` asserts it on the real `uv export` of every image |
| strix-agent | 1.7.0 | Apache-2.0; its closure includes `cvss` 3.6 (LGPL-3.0-or-later) and `caido-server-auth` 0.1.3 (no license metadata; MIT per the caido-community/sdk-py repository) | B — in no image | group `security` (v4.2 T8): the advisory security workflow and `make strix-scan`. Must stay out of every image — Zone C would block `cvss` |
| langgraph-checkpoint-postgres | 3.2.1 | MIT | B — in no image | extra `orchestration` (review R18): durable checkpoints of `make graph` (`GRAPH_CHECKPOINT=postgres`, v4.1 T3.3) |
| mypy, mypy-extensions, librt, ast-serialize | 2.4.1, 1.2.0, 0.17.0, 0.13.1 | MIT (each: `License-Expression`) | C — agent image (`gate` group) | code-quality round Q5: the `types` stage of a checks profile (`.swarm/checks.toml`) for Python targets and this repository |
| ↳ psycopg / psycopg-binary / psycopg-pool | 3.3.9 / 3.3.9 / 3.3.3 | LGPL-3.0-only (each, by its PyPI metadata); `psycopg-binary` also bundles libpq and the libraries it links | B — in no image | extra `orchestration` (review R18): host-run orchestration only, imported unmodified as a library. Zone B refuses AGPL, SSPL, BUSL and Commons Clause, not LGPL; Zone C covers what is distributed and the `orchestration` extra is in no image — `tests/test_r11_flow.py` asserts no image closure contains them. `psycopg[binary]` brings its own libpq, so `make graph` needs nothing from the host |
| @openai/codex | 0.167.0 | Apache-2.0 | C | npm, installed in the Codex lane image only (v4.2 T7.3) |
| esbuild | ^0.25.12 | MIT | B | relay builder stage only — not in the runtime image (L1.4) |
| pre-commit | 4.x | MIT | B | dev group (L1.3) |
| packaging | 26.0 | Apache-2.0 OR BSD-2-Clause | B | dev group — SPDX parsing in the license gate (R2); also in the agent image through pytest |
| pre-commit hooks: ruff-pre-commit, uv-pre-commit, pre-commit-hooks | v0.17.3 / 0.11.32 / v6.0.0 | MIT / MIT OR Apache-2.0 / MIT | B | developer machines only |
| uv | 0.11 (`ghcr.io/astral-sh/uv:0.11.33@sha256:77280f2f771df71f90786c314fe1bbc1e023feac652969bbf139c280babf2eb7`) | MIT OR Apache-2.0 | B | builder stages only — copied out of the runtime images |
| `gcr.io/distroless/nodejs22-debian12:nonroot@sha256:13593b7570658e8477de39e2f4a1dd25db2f836d68a0ba771251572d23bb4f8e` | — | Apache-2.0 (distroless) + Debian package licenses | base layer | relay runtime base (L1.4) |
| `node:22.24.0-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e` | — | MIT (Node.js) + Debian package licenses | base layer | relay builder; source of the Node runtime in the Codex lane image |
| `nvidia/cuda:12.4.0-runtime-ubuntu22.04@sha256:af8bd179ed3bf69d4b63b19a763662a6141f0f62ef099283f68d0b14b4bab0e3` | — | NVIDIA's container license (proprietary; terms not checked in this session) + Ubuntu package licenses | off-swarm base layer | `deploy/antidoom/compose.yaml` only — the offline Antidoom training host (v4.2 T9). Never started by the swarm, not on its networks, not built into or redistributed with any swarm image |

Adding a service: give it a row above with its SPDX license and zone. A
service under AGPL/SSPL/BUSL stays Zone A only while it runs unmodified in
its own container and nothing in the repo imports its client library under
that license (Zone B catches that).

## License overrides

Reviewed licenses for packages **in an image** whose publisher declares
none the gate can read: no SPDX `license_expression`, a `license` field
that is not an SPDX expression, and no mapped classifier. The gate
consults a row only then, judges the license in it by the allowlist, and
ignores it when the publisher's text names a copyleft or proprietary
family. Add a row only with evidence you checked.

| package | license | evidence |
|---|---|---|
| fsspec | BSD-3-Clause | publisher declares nothing on PyPI; `LICENSE` in fsspec/filesystem_spec is the "BSD 3-Clause License" |
| multidict | Apache-2.0 | PyPI license field "Apache License 2.0", no classifier |
| protobuf | BSD-3-Clause | PyPI license field "3-Clause BSD License", no classifier |
| sqlite-vec | MIT OR Apache-2.0 | PyPI license field "MIT License, Apache License, Version 2.0"; asg017/sqlite-vec ships `LICENSE-MIT` and `LICENSE-APACHE` |
| tiktoken | MIT | PyPI license field is the MIT text ("MIT License Copyright (c) 2022 OpenAI, Shantanu Jain"), no classifier |
| transformers | Apache-2.0 | PyPI license field "Apache 2.0 License", no classifier |

Until review R2 this table had 87 rows, because the gate then judged the
whole lock through syft, which never reads classifiers. The gate now reads
the classifiers itself and judges only what ships, so the other rows are
no longer consulted; their evidence was the publisher's own classifier or
license field, which is what the gate reads directly today.

## Bundled-runtime acknowledgements

An unmodified GCC runtime library shipped inside a third-party wheel. One
row per package version and library; the gate accepts only the two licenses
below, and a new version of the package needs new rows. Evidence is the
publisher's own license text on PyPI plus the files in the installed wheel.

| package | version | bundled library | license | evidence |
|---|---|---|---|---|
| numpy | 1.26.4 | libgfortran (GCC runtime library) | GPL-3.0-or-later WITH GCC-exception-3.1 | publisher: "Name: GCC runtime library Files: numpy/.dylibs/libgfortran*, numpy/.dylibs/libgcc* Description: dynamically linked to files compiled with gcc … License: GPL-3.0-with-GCC-exception"; wheel: `numpy.libs/libgfortran-040039e1.so.5.0.0` |
| numpy | 1.26.4 | libquadmath | LGPL-2.1-or-later | publisher: "Name: libquadmath Files: numpy/.dylibs/libquadmath*.so Description: dynamically linked to files compiled with gcc … License: LGPL-2.1-or-later"; wheel: `numpy.libs/libquadmath-96973f99.so.0.0.0` |
| scipy | 1.15.3 | libgfortran (GCC runtime library) | GPL-3.0-or-later WITH GCC-exception-3.1 | publisher: "Name: GCC runtime library Files: scipy/.dylibs/libgfortran*, scipy/.dylibs/libgcc* Description: dynamically linked to files compiled with gcc … License: GPL-3.0-with-GCC-exception"; wheel: `scipy.libs/libgfortran-040039e1.so.5.0.0` |
| scipy | 1.15.3 | libquadmath | LGPL-2.1-or-later | publisher: "Name: libquadmath Files: scipy/.dylibs/libquadmath*.so Description: dynamically linked to files compiled with gcc … License: LGPL-2.1-or-later"; wheel: `scipy.libs/libquadmath-96973f99.so.0.0.0` |

Both packages are in the agent image (aider's closure). Their own code is
BSD-3-Clause; the publisher's license text also reproduces the licenses of
everything bundled in the wheel, the GPL included, which is why the gate
stops on it until these rows exist. With the standard GPL-3.0 sentences
removed, the only refused families left in either text are GPL and LGPL —
exactly what the four rows declare.

## What the Zone C gate shows

**Python — run for real** (`license_gate.py --zone C --python-only`,
2026-12-01, after code-quality round Q12, publisher metadata for all 618 registry packages in `uv.lock`):
exit 0.

| image | pins | SPDX `license_expression` | SPDX id in `license` | classifiers | override row |
|---|---:|---:|---:|---:|---:|
| agent | 124 | 47 | 35 | 39 | 3 |
| ingest | 69 | 33 | 20 | 13 | 3 |
| headroom | 92 | 46 | 24 | 17 | 5 |
| codex (v4.2 lane) | 124 | 47 | 35 | 39 | 3 |
| engine (Q12, mini-swe-agent) | 82 | 38 | 26 | 16 | 2 |

- 410 lock entries are in no image (opt-in extras, the `security` and
  `engine-openhands` groups, dev tools, the other resolution forks) and pass
  the Zone B denylist. Among
  them are the 16 proprietary NVIDIA CUDA wheels the torch extras pull in,
  torch itself, pypdfium2, from v4.2 `cvss` (LGPL-3.0-or-later, via
  strix-agent) and claude-agent-sdk, and from review R18 psycopg
  (LGPL-3.0-only, the durable checkpoints of `make graph`). They are not distributed; an operator
  who installs an extra or the security group takes on its licenses.
  `make torch-cpu-lock` still removes the NVIDIA wheels from the lock. The
  lock then holds `torch <version>+cpu` from PyTorch's own index
  (`https://download.pytorch.org/whl/cpu`), which pypi.org does not list:
  the gate judges it by the pypi.org metadata of the public version and
  prints `alternate index: torch …` on every run.
- **What the gate cannot judge is exit 2.** A lock entry must be a pin from
  pypi.org or from an index in the gate's `ALTERNATE_INDEXES` (today: the
  PyTorch CPU index). A git, URL or path source, any other registry, an
  image closure line that is not a `name==version` pin, or a shipped pin
  with no lock metadata stops the gate — it never passes unjudged.
- numpy 1.26.4 and scipy 1.15.3 pass on their acknowledgement rows; the gate
  prints them on every run.
- Allowlist ids that only this run made necessary: `MIT-CMU` (pillow) and
  `CNRI-Python` (regex) in the agent image, `MIT-0` (cffi 2.1.1) and `Zlib`
  (numpy 2.5.4) in the headroom image (DECISIONS D-036).

**With syft** (1.58.0, first run 2026-12-22; both pass; again in
`make verify-integration`): the syft scan of
`agent/ ingest/ relay/ skills/ scripts/`, `relay/package-lock.json` and
`deploy/codex/package-lock.json` for Zone C, and of the whole repository for Zone B. The
relay's npm lock carries a `license` field per package, so a
package there that syft reports without an SPDX id will need a row above.
