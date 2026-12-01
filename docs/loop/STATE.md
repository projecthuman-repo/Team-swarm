# Lean & Precise (v4.1 → v4.2.0) — loop state

Resume: re-paste the build-loop prompt; it continues from the first row
whose status is not `DONE` / `DONE-DEFERRED-INTEGRATION`.

## Environment (recorded on first run, 2026-11-03)

| item | value |
|---|---|
| base branch | `main` (no `integration` branch exists) |
| working branch | `feature/lean-precise` |
| `uv --version` | `uv 0.11.32` → Containerfiles use `ghcr.io/astral-sh/uv:0.11` |
| Python | 3.12.13 via `uv python install 3.12` (`UV_PYTHON=3.12`) |
| node / npm | v22.23.4 / 10.9.9 |
| container runtime | docker CLI present, daemon **not running**; podman absent → image builds deferred |
| psql | 16.15 (client only; no server running) |
| syft | absent — remote installer blocked by session policy → license-gate runs deferred |
| percli | absent (Go release binary, same policy) → `percli lint` deferred |
| buf | absent → `buf lint` deferred (CI `proto-compat` job runs it) |
| pre-commit | 4.7.0 via `uv tool install pre-commit` |

## Tasks

| id | task | status | evidence / deferred command |
|---|---|---|---|
| L0.1 | Baseline + verify-integration target | DONE | `make footprint` printed the wheel table in-session (routing 3,213.9 MB, embeddings 3,083.6 MB, agent 131.2 MB/113 pkgs — matches §3); committed as `docs/footprint-baseline.md`. Image/disk/SLA lines run in `make verify-integration`. |
| L0.2 | Headroom isolation | DONE | `uv pip compile` (py3.12/manylinux_2_28): agent set `requirements.txt`+`requirements-elevation.txt` resolves (114 pins, aider-chat 0.86.2, litellm 1.81.10, no headroom-ai); `requirements-ingest.txt` resolves (68 pins, headroom-ai 0.31.0, litellm 1.106.6); the old aider+headroom-ai co-install is unsatisfiable. `make tools` installed `headroom, version 0.31.0` at `~/.local/bin/headroom`; agent env cannot `import headroom`. `test_learn_*` 3/3 pass. Image build deferred: `make ingest-container` (in `verify-integration` via L1.4). |
| L0.3 | Cross-process hand-off via Valkey | DONE | `tests/test_handoff.py` (5 tests): a bundle written by one interpreter through the real valkey-py client into an in-test RESP server is read by a fresh `python -m agent.verifier task-42`, which returns PASS from all three lenses (the fake model passes only when the bundle reached the request); missing bundle reported; unreachable Valkey degrades to memory with a warning; `VERIFIER_API_BASE` defaults verified. Existing verifier tests pass. |
| L0.4 | Relay build hygiene | DONE | Every `COPY` source exists; `npm ci --omit=optional` on a clean copy of exactly the build context installed 24 packages; `tsc --noEmit` passes for `relay.ts` + `relay_cdc.ts`. Image build runs in `verify-integration` (L1.4). |
| L1.1 | uv is the source of truth | DONE-DEFERRED-INTEGRATION | `uv lock` resolves 344 pkgs; `uv sync --frozen --group agent --group dev` installs; `uv lock --check` passes; a second `make lock` changes nothing (checksums); `uv sync --group agent --group ingest` → `error: Groups agent and ingest are incompatible`; agent closure has 0 torch (`uv export --no-dev --group agent`, D-014); ruff + 73 tests pass in the synced env. **Deferred:** `make torch-cpu-lock` (needs download.pytorch.org — D-011). |
| L1.2 | Locked CI with cache | DONE | `make ci-local` passed end to end in-session: locked sync + `uv lock --check`, generated files match a fresh `make lock`, ruff, pytest (73, coverage 28.5% ≥ 20%), bandit medium+, diff-size, headroom gate in an isolated venv (PASS), license gate DEFERRED (no syft — in `verify-integration`). `proto-compat` job unchanged. Found two pre-existing gate defects on the way (bandit B310 → fixed in the Phase-0 fix commit; diff-size crash → D-013). |
| L1.3 | pre-commit for developer machines | DONE | `pre-commit run --all-files`: pass 1 reformatted 29 files (all 28 changed `.py` files AST-identical to before — formatting only) and added a final newline to `.forgejo/fixtures/tool_output.json`; pass 2 exit 0 on every hook. 73 tests pass; headroom gate PASS and its negative test still fails. `make hooks` installed `.git/hooks/pre-commit`; `make ci-local` (with the new pre-commit step) passes. |
| L1.4 | `.dockerignore` and image split | DONE-DEFERRED-INTEGRATION | `npm run build` produced `dist/relay.js` (720 KB) + `dist/relay_cdc.js` (848 KB); both load with **no node_modules** and fail only at the NATS connect. Builder stages simulated locally with the exact uv flags + strip: agent venv 507 MB apparent, imports agent/ingest modules and runs `aider 0.86.2`; ingest venv 236 MB with the four skipped packages, imports ingest with only the copied files. `tests/test_containerfiles.py` (6) checks keywords, COPY sources vs `.dockerignore`, `--from` stages, relay CMD vs esbuild outputs. **Deferred:** `./scripts/image_sizes.sh` in `verify-integration`. **Forecast:** agent ≈ 785 MB (first estimate ≈ 670, corrected to ≈ 755 in D-028, +28 MB for the gate tools in D-033) — over the original 700 MB target; since review R6 the targets are agent ≤ 850, ingest ≤ 450, relay ≤ 160, headroom ≤ 760 MB (D-040); ingest venv alone 236 MB → image likely OVER 300 MB (D-017); relay ≈ distroless base + 1.6 MB. |
| L1.5 | Lite spine and disk hygiene | DONE-DEFERRED-INTEGRATION | `deploy/compose.lite.yaml` parses and each of its four services is identical to its `deploy/compose.yaml` definition (networks + volumes too) — `tests/test_compose_lite.py` (4). `bootstrap.sh --dry-run` exits 0 in lite mode (no apicurio/seaweedfs → "would SKIP Protobuf schema registration") and in full mode, with fake runtimes. `make -n` shows `up-lite`/`down-lite`/`ollama`/`clean`/`disk-usage`; `forgejo` now names its service (D-020). README "Lite path" block. **Deferred:** `./scripts/lite_smoke.sh` in `verify-integration` (boot lite, bootstrap, ollama+forgejo+relay+agent, inject one task, assert `done`). |
| L1.6 | Sandbox workspace policy | DONE | `tests/test_sandbox_workspace.py` (6): an aged fake `task-*` orphan (mtime 1801 s > 1800) is removed while a fresh one, a non-task dir and a symlinked `task-link` target survive; defaults come from `SANDBOX_WORKDIR`/`TASK_TIMEOUT_S`; a heartbeat keeps a live dir; `agent_worker.main` reaps before connecting; compose tmpfs `/tmp:size=${SANDBOX_TMPFS_SIZE:-4g}` + `/home/swarm:size=1g`; k8s emptyDir `tmp` 4Gi / `home` 1Gi in every agent Deployment. 89 tests pass. |
| L2.1 | Two-stage quality gate | DONE | `tests/test_quality_loop.py` (+5, real git repos + real ruff/pytest through a recording `_run` spy): a syntax error yields a stage-1 red whose output is the `ruff check app.py` run only, the repair prompt carries it, and the recorded command list has **no pytest**; a green change runs `ruff check test_app.py` then `ruff check .` + `pytest -q`, both timings ints; no `.py` change skips stage 1; `verify_cmd` runs in stage 2. `tests/test_gate_timing.py` (3): `handle_task` writes `gate_stage1_ms/gate_stage2_ms`; migration + schema carry the columns; SLA line. **Real Postgres 16 + pgvector 0.6 in-session:** `db/schema.sql` + migrations 002–006 apply cleanly and `scripts/sla_report.py` printed `gate median s1 / s2 : 1.5s / 40.0s` over synthetic rows. 97 tests pass. |
| L2.2 | Hybrid retrieval | DONE | `tests/test_lessons.py` (+4): with an embedding, `search_lessons` calls `match_lessons_hybrid($1, $2, $3, $4)` with the tag; without one, only `fts @@ websearch_to_tsquery('simple', $1)` (no `<=>`); a Qdrant mirror keeps its dense path untagged and tagged queries go to Postgres. **Pure-SQL test ran in-session on real Postgres 16 + pgvector 0.6** (new `tests/conftest.py` `pg` fixture, throwaway schema with `db/schema.sql` applied): dense alone ranks the "near" lesson first, the hybrid query ranks the exact `parse_outbox_row` lesson first and respects the tag; the text-only path returns it alone. 007 applies twice cleanly (idempotent) and via `db/schema.sql`. 101 tests pass. Also in `verify-integration` with `REQUIRE_POSTGRES=1` (skip → failure) against the spine image. |
| L2.3 | fastembed default | DONE-DEFERRED-INTEGRATION | `EMBEDDING_BACKEND` (fastembed default, sentence-transformers kept) with `BAAI/bge-small-en-v1.5`/384; bge-m3 served through fastembed from its ONNX export. `tests/test_embeddings.py` (7): defaults per backend (fresh interpreter); fastembed path returns a normalized 384-vector (stubbed model); **without fastembed → `embed()` is None, text-only as before**; ST path intact; unknown backend errors; bge-m3 registers through the **real installed fastembed 0.9.1 API** (dim 1024, idempotent); `shadow_eval --require-not-worse` exits 1 only when the candidate is worse. Torch-free check `scripts/check_torch_free.sh` → 0 torch entries for `embeddings` (negative control: 16 for `embeddings-torch`), now a CI + `ci-local` step. README options rows + RUNBOOK §2 (mandatory `--reembed`) + `.env.example`. **Deferred:** real `embed("hello")` → 384 (HuggingFace is 403 by this session's egress policy — the model cannot download here) and `scripts/embeddings_shadow.sh` (re-embed + golden pack per embedder; fastembed green rate ≥ baseline) in `verify-integration`. |
| L2.4 | Multi-language incremental signature index | DONE | `tests/test_codex_index.py` (8): indexing this repository yields `source: relay/relay.ts` (`async function relayOnce(nc: NatsConnection): Promise<number>`) and `relay/relay_cdc.ts` records, no bodies, no node_modules/dist/gen; real tree-sitter for Go/Rust/Java/TSX/MJS; regex fallback noted in the record when tree-sitter is absent. **Real Postgres:** temp repo → 2 inserted (+1 legacy source-less row deleted), re-run 2 unchanged, edited function → 1 replaced **in place (same lesson_id), zero duplicates**, deleted file → its row gone. End-to-end on the local Postgres: `--index-repo .` → 54 new, then 54 unchanged (54 rows / 54 distinct sources); `--query relayOnce` ranks relay/relay.ts first (L2.2 sparse path). Migration 008 idempotent; v4.1 `schema.sql` → current `schema.sql` → migrations 002–008 applies with ON_ERROR_STOP. 116 tests pass. |
| L2.5 | Storage hygiene in the morning routine | DONE | `tests/test_db_maintenance.py` (4): fake connection — the DELETE (published only, `make_interval(days => $1)` with 7), then `VACUUM (ANALYZE)` outbox/lessons/tasks, every statement outside a transaction, a connection inside one is refused before any statement; routine step 5/5 + `.env.example`. **Real Postgres:** old published row deleted, recent published + unpublished kept, second run deletes 0 (idempotent). `scripts/db_maintenance.py` ran twice against the local database (VACUUM succeeded on the real autocommit asyncpg connection); `sla_report.py` prints `outbox rows : 0 (0 unpublished)`. 120 tests pass. |
| L3.1 | Three-zone license gate | DONE-DEFERRED-INTEGRATION | `tests/test_license_gate.py` (+7, 12 total): AGPL fails C and B; GPL-3.0 fails C, passes B; SSPL/BUSL/Commons-Clause fail B, Boost BSL-1.0 / LGPL / unknown pass B (denylist); Zone C default unchanged; `--zone A` exits 0 and lists Forgejo GPL-3.0-or-later, OpenObserve AGPL-3.0, Grafana AGPL-3.0, all zone A; every compose image has a Zone A row; `--paths` scans one syft source per path (`dir:` dirs, `file:` files), merges and de-dupes, and a missing path fails closed (exit 2); every default Zone C path exists. Without syft the gate itself exits 2 (fail-closed), observed in-session. `conventions/licensing.md` (zones, services, built images, dependencies added in v4.1.1); README rule 9, AGENTS.md rule 4, guardrails.md 9 reworded, fail-closed kept for everything that ships; CI + `ci-local` + `make gate` run C and B. **Deferred:** real syft scans of both zones in `verify-integration`. 127 tests pass. |
| L3.2 | Jaeger + Prometheus + Perses | DONE-DEFERRED-INTEGRATION | `tests/test_observability.py` (7): `/metrics` served over real HTTP (uvicorn) renders all nine gauges with the values computed from a fake pool + Headroom stats, NaN before the first refresh and for missing data; **`sla_metrics.collect()` on real Postgres** (throwaway schema) gives the expected ratio/median/tokens/DLQ/snowball/outbox values; `emit_trace` now also posts an OTLP span whose trace id is the task id (it previously only sent logs, which Jaeger does not ingest; `emit_span` had no caller); compose pins jaeger 2.22.0 / prometheus v3.15.1 / perses v0.55.1 in the observability profile with existing mount sources; agents default `OTEL_EXPORTER_OTLP_ENDPOINT` to `http://jaeger:4318`; prometheus.yml parses with the four agent targets + relay:9464; perses-sla.json covers every gauge with the 0.7 and 600 s thresholds and resolvable layout refs. `sla_report.py` now imports the queries; it ran against the local Postgres. Relay `/metrics` typechecks and builds (no NATS here to start it). **Deferred:** `scripts/observability_smoke.sh` (gauges scraped by Prometheus, task span in Jaeger API, Perses dashboard) and `percli lint` — running the downloaded Perses release binary was blocked by this session's permission policy. 134 passed, 1 skipped. |
| L3.3 | Golden pack to ten | DONE-DEFERRED-INTEGRATION | `eval/golden/` now holds ten tasks: backend 4, frontend 2, review 2, triage 2; two labelled swarm-hard (009 triage, 010 backend). `tests/test_golden_pack.py` (17): pack shape; **every new verify command executed** against a correct workspace (exit 0) and against a wrong and an empty one (non-zero) — seven tasks × both directions; `shadow_eval.py --dry-run` lists ten tasks with roles, labels and verify commands (`per role: backend=4, frontend=2, review=2, triage=2`); per-role deltas in the report, including for older saved runs. **Deferred:** the full run — `scripts/embeddings_shadow.sh` in `verify-integration` replays the whole pack once per embedder and prints the per-role report. 157 tests pass. |
| L3.4 | Docs and version | DONE | `tests/test_docs_consistency.py` (4): every `make <target>` named in README.md and docs/RUNBOOK.md exists in the Makefile; **every env var read by the Python code and the relay (76 names) is in `.env.example`** — the scan found 22 pre-existing gaps, all added with their real defaults; pyproject, `relay/package.json` and `relay/package-lock.json` are 4.1.1 and the README title is `v4.1.1 "Lean & Precise"`; RUNBOOK names migrations 006–009, both gate zones, the locked CI checks, the canonical observability stack and the new Footprint section. README: lite path, v4.1.1 section with the new targets table, Models/options rows (fastembed default, bge-m3 via fastembed, Perses canonical, Grafana option). 161 tests pass. |

## Phase-0 review (adversarial, 13 agents: 4 finder dimensions, 1 skeptic per finding)

9 findings, 5 confirmed and fixed in `lean(L0.x): fix …`: wheel-report failures did not fail
`make footprint`/`verify-integration`; the CDC `command` comment sat inside the relay's
`environment:` map; the SLA filter dropped the `publish->claim` line; the image builds described as
deferred were not in `verify-integration`. Also fixed: bandit B310 in `footprint_wheels.py`
(found by `make ci-local`, missed by the review) and plain `npm ci` in the relay image (refuted as
a defect, adopted because the spec says `npm ci`). 4 refuted (scope/egress claims).

## Phase-1 review (adversarial, 17 agents: 4 finder dimensions, 1 skeptic per finding)

13 findings, 10 confirmed (6 distinct defects) and fixed in `lean(L1.x): fix phase-1 review
findings` (DECISIONS D-028): the diff-size gate shortened full clones and crashed with exit 128
on old branch points; add-on requirements files were exported from another uv fork and could not
be pip-installed with requirements.txt; `agent/gen` and `relay/package-lock.json` were excluded
from the diff size without proof (gen now regenerated and diffed in CI, the npm lock counted);
the lite smoke could never pass because bootstrap overwrote the Forgejo token; no licensing
record (now `conventions/licensing.md`); the agent image is forecast over 700 MB (recorded as a
known deviation, target kept). 3 refuted. The review ran concurrently with L2.1–L2.5 and L3.1
(two agents at a time on this host), so the fix commit lands after them.

## Phase-2 review (adversarial, 16 agents)

12 findings, 7 confirmed (5 distinct defects) and fixed in `lean(L2.x): fix phase-2 review
findings` (DECISIONS D-030): stage 1 of the gate never ran with aider (auto-commits; the diff was
against HEAD) — now against the task's base commit; stage 1 ignored ruff excludes (now
`--force-exclude`); a v4.1 `.env` model id crashed the fastembed default (aliased, and model
failures degrade to text-only); an unparsable file lost its codex row; `make qualify` reported false
dual-write losses after outbox pruning. 5 refuted. The review ran while L3.1–L3.2 were built, so
the fix commit and the `lean-phase-2` tag land after them.

## Phase-3 review (adversarial, 27 agents: 4 finder dimensions, 1 skeptic per finding)

Range `9327ba1..5d0de86` — Phase 3 plus the Phase-1/2 fix commits no reviewer had seen. 23
findings, all 23 confirmed, 14 distinct defects, fixed in `lean(L3.x): fix phase-3 review findings`
(DECISIONS D-033). The two that matter most:

- **The license gate did not judge Python licenses.** It read `licenseConcluded` first (syft leaves
  it `NOASSERTION` and puts the license in `licenseDeclared`), and Zone C scanned lockfiles that
  carry no license data, then skipped packages with none. Now both fields are judged, a package
  with no license blocks in Zone C, every `uv.lock` package must appear in the scan, and syft looks
  licenses up on pypi.org. **Consequence: the first real Zone C run is expected to be red** —
  `conventions/licensing.md` lists what an audit of the 352 locked packages found (pillow MIT-CMU
  and regex CNRI-Python in the agent image; 16 proprietary NVIDIA wheels from the torch extras).
  The allowlist was not widened; that is an owner decision (OWNER_STOP §5).
- **The agent image had no ruff or pytest**, so in containers the quality gate skipped every check.
  They are now installed (group `gate`); the image forecast rises to ≈ 785 MB.

Also fixed: Perses config mounted where the image never reads it; `--reembed` nulling every
embedding when the model cannot load; `make migrate` applying the optional bge-m3 switch; the
diff-size gate not counting hand-written files beside generated ones; `verify-integration` never
writing `eval/last_report.md`; the relay dying on a busy metrics port; the Headroom savings gauge
unreachable from containers; `torch_cpu_lock.sh` restoring only two of the files it rewrites; the
bot token on jq's command line; two wrong records. 28 new or changed tests fail on `5d0de86`.

### Second round — the fix commit reviewed (2026-11-10)

`003e9cb` was reviewed the same way. Two of the four reviewers finished before the session's
usage limit stopped the run (the other two and all eight skeptics did not run), so their eight
findings were checked by hand instead, against the syft source and by reproduction. Five distinct
defects, all real, fixed in `lean(L3.x): fix the second review round` (DECISIONS D-034):

- An override row could not clear a free-text license: syft reports PyPI's "MIT License" or "BSD"
  as `LicenseRef-…`, which counted as a found license. The documented remedy did not work.
- The forecast was far too small. syft's PyPI lookup never reads classifiers, so 121 lock entries
  (46 of the 120 agent-image pins) would have blocked, not "pillow, regex and a few". The table
  now has 87 reviewed rows; a simulation with real PyPI metadata leaves 23 entries blocked, all
  owner decisions.
- The "scan found nothing" check could not fire on real syft output (it always adds a root entry).
- `.env.example` still pointed at the moved migration; a LEDGER count was wrong.
- A root `.env` copied from `.env.example` undid the Headroom stats fix under podman-compose.

No third review round ran: the limit prevents it. The second-round fixes have regression tests
and `make ci-local` passes, but no independent reviewer has read them.

## Deferred commands by phase

### Phase 0 — closed 2026-11-03 (tag `lean-phase-0`)

Unit protocol green: `ruff check .`, `pytest -q` (73 passed, Python 3.12.13). Deferred to the
runtime host, all inside `make verify-integration`:

- `make footprint` with a running container runtime (image sizes, `system df`, SLA latency lines)
- `$(RUNTIME) build -f deploy/Containerfile.ingest -t swarm-ingest:dev .` (L0.2)
- `$(RUNTIME) build -f deploy/Containerfile.relay -t swarm-relay:dev .` (L0.4)
- license gate: needs syft (`uv run --no-sync python .forgejo/scripts/license_gate.py`)

### Phase 1 — closed 2026-11-03 (tag `lean-phase-1`)

Unit protocol green: `make ci-local` passed end to end (locked env, torch-free embeddings,
pre-commit, generated requirements + protobuf match their sources, ruff, pytest 127 passed /
1 skipped — the real-fastembed test, skipped because ci-local syncs agent+dev only — coverage
floor, bandit, diff-size, headroom gate; license gate DEFERRED without syft). Footprint table
refreshed in `docs/footprint-baseline.md`. Deferred to the runtime host, all inside
`make verify-integration`:

- `./scripts/image_sizes.sh` — agent ≤ 700 MB (forecast ≈ 755, D-028), ingest ≤ 300 MB (at risk,
  D-017), relay ≤ 160 MB
- `make torch-cpu-lock` (needs download.pytorch.org, D-011)
- `uv run --no-sync python .forgejo/scripts/license_gate.py --zone C` and `--zone B` (syft)
- `LITE_SMOKE_FORGEJO_TOKEN=<bot token> ./scripts/lite_smoke.sh` (lite spine → one task reaches
  `done`; needs a `swarm/sandbox-repo` in Forgejo)

### Phase 2 — closed 2026-11-03 (tag `lean-phase-2`)

Unit protocol green: `make ci-local` passed end to end (138 passed, 2 skipped — the two
real-fastembed tests, skipped because ci-local syncs agent+dev only; with the `embeddings` extra all
140 pass). Real-Postgres tests ran in-session against Postgres 16 + pgvector 0.6. Footprint table
refreshed. Deferred to the runtime host, all inside `make verify-integration`:

- `env REQUIRE_POSTGRES=1 uv run --no-sync pytest -q` (hybrid retrieval, codex index, retention,
  SLA queries on the spine's pgvector image — a skip fails the step)
- `uv run --frozen --group agent --extra embeddings python -c "from agent.lessons import embed; …"`
  (real bge-small download → 384-dim; HuggingFace is 403 here)
- `./scripts/embeddings_shadow.sh` (re-embed + golden pack per embedder; fastembed first-pass green
  rate ≥ the v4.1 baseline embedder)

Follow-up found by accident and fixed in `lean(L1.1): restore pyproject.toml and uv.lock when
torch-cpu-lock fails`: the script left the CPU-torch source enabled when the re-lock failed.

### Phase 3 — closed 2026-11-10 (tag `lean-phase-3`)

Unit protocol green: `make ci-local` passed end to end on the close-out tree (190 passed,
2 skipped — the two real-fastembed tests, skipped because ci-local syncs agent+dev only; license
gate DEFERRED without syft). Real-Postgres tests ran in-session on Postgres 16 + pgvector.
Footprint table refreshed. Two review rounds (above); the second-round fixes were not
independently reviewed. Deferred to the runtime host, all inside `make verify-integration`:

- `uv run --no-sync python .forgejo/scripts/license_gate.py --zone C` and `--zone B` — needs syft
  and pypi.org. **Zone C is expected to fail** until the owner decides on the licenses listed in
  `conventions/licensing.md` (OWNER_STOP §5); the simulation with real PyPI metadata blocks 23 of
  352 lock entries
- `./scripts/observability_smoke.sh` — every SLA gauge scraped by Prometheus, a task span in
  Jaeger, the Perses dashboard loaded from the provisioning folder
- `percli lint -f deploy/observability/perses-sla.json` — needs percli v0.55.1
- `./scripts/embeddings_shadow.sh` — the ten-task golden pack per embedder with the per-role
  report; writes `eval/last_report.md`
- `./scripts/image_sizes.sh` — the agent image now also carries ruff and pytest (forecast ≈ 785 MB)

Every task row above is DONE or DONE-DEFERRED-INTEGRATION. What only the owner can do is in
[OWNER_STOP.md](OWNER_STOP.md).

## Review round (R1–R8)

Opened 2026-11-10 on head `cfe17c5` from an independent review of PR #3 (second machine). Resume:
re-paste the review-round prompt; it continues from the first row that is not `DONE` /
`DONE-DEFERRED-INTEGRATION`.

| id | task | status | evidence / deferred command |
|---|---|---|---|
| R1 | Build the Headroom proxy image from the lock | DONE-DEFERRED-INTEGRATION | Group `headroom-proxy = ["headroom-ai[proxy]==0.31.0"]` + conflict with `agent`: `uv lock` adds magika, sqlite-vec, watchdog (356 packages); 92 pins, no torch; the agent and ingest exports are byte-identical before and after. `Containerfile.headroom` is two-stage from `uv.lock`. `tests/test_headroom_proxy.py` starts `headroom proxy` from an env synced with `--only-group headroom-proxy`: `/health` 200 in 11 s (version 0.31.0), `/metrics` serves `headroom_requests_total`; **the same test fails** on an env installed the old way (`pip install --only-binary headroom-ai headroom-ai` → 0.43.1, "Proxy dependencies not installed … No module named 'fastapi'"). CI and `ci-local` sync that env once (`HEADROOM_PROXY_ENV`), run the start-up test and the headroom gate in it; `make tools` is constrained by `requirements-headroom-proxy.txt`. Prometheus job `headroom` → `headroom:8787/metrics` (path confirmed on the running proxy). Size target 760 MB (D-035). **Deferred:** `./scripts/image_sizes.sh` (builds the image) and `./scripts/headroom_image_smoke.sh` (the image answers `/health`) in `verify-integration`. |
| R2 | License gate: publisher metadata, shipped closures, no laundering | DONE-DEFERRED-INTEGRATION | **`license_gate.py --zone C --python-only` ran for real on the lock: exit 0** — 355 lock entries read from pypi.org; agent 120 pins (43 expression / 35 license field / 39 classifiers / 3 rows), ingest 69 (33 / 20 / 13 / 3), headroom 92 (46 / 24 / 17 / 5); 166 entries in no image pass the Zone B denylist; numpy 1.26.4 and scipy 1.15.3 pass on four acknowledgement rows and are printed. `--zone B --python-only`: exit 0. Before the rows and allowlist ids were added the same run blocked exactly cffi 2.1.1, numpy 1.26.4, numpy 2.5.4, scipy 1.15.3, sqlite-vec. On the old gate `LicenseRef-GNU-GPL-v3` / `-LGPL` / `-Eclipse-Public-License-2.0` / `-Proprietary` passed with an `MIT` row; now they block. 55 gate tests (12 recorded PyPI fixtures): laundering, numpy without / with a wrong-version acknowledgement, NVIDIA outside and inside a closure, nothing declared, offline = exit 2, failed `uv export` = exit 2, allowlist additions, Boost. In `ci-local`. Allowlist also gained `MIT-0` and `Zlib` for the headroom image (D-036 — owner can veto). **Deferred:** the syft part (`--zone C`, `--zone B` without `--python-only`) in `verify-integration`. |
| R3 | The quality gate fails closed | DONE | `check_workspace`: a configured check whose binary is missing is red with `gate tool <name> is not installed` — stage 1 returns at once, stage 2 marks the gate red and still reports the other checks. `agent_worker.require_gate_tools()` runs before the worker connects to anything and exits non-zero when `missing_gate_tools()` is non-empty; `QUALITY_ALLOW_MISSING_TOOLS=1` (in `.env.example`) lets it start and logs that every gated task will be red. 4 new tests in `tests/test_quality_loop.py`; all 4 fail on the previous commit (the gate stayed green there). No existing test asserted the skip, so none had to be rewritten. |
| R4 | Dense retrieval that works where agents run (`EMBEDDING_BACKEND=api`) | DONE-DEFERRED-INTEGRATION | `EMBEDDING_BACKEND=api` is the default: `POST ${EMBEDDING_API_BASE}/embeddings` with `{model, input}`, base `${OLLAMA_API_BASE}/v1`, model `all-minilm` (the tag and its 384 dimensions confirmed in Ollama's own integration tests; ollama.com itself is blocked here), 10 s timeout, L2-normalised. `tests/test_embedding_api.py` (14) against a local fake `/v1/embeddings` server: success (request shape, normalisation), timeout, wrong dimension, HTTP 500, garbage body, server down — each logs an error and returns text-only, never raises. Migration `010_lessons_embedder.sql` (mirrored in `db/schema.sql`): `lessons.embedder`, five-argument `match_lessons_hybrid`; on real Postgres 16 + pgvector a query embedded by A does not dense-match B's row (though it sits exactly on the query vector) but still finds it by text, and roles swap seen from B; applying 002–010 twice leaves exactly the five-argument function and keeps vectors. `write_lesson`, `seed`, `index-repo`, the two morning scripts write the embedder; `--reembed` rewrites it and never nulls a vector when a single call fails. `make sla` prints lessons per embedder; `make models` also pulls `all-minilm`. Compose and k8s agents set backend, base and model; Tier B gets `deploy/k8s/embeddings.yaml` (its vLLM serves no embeddings route). fastembed and sentence-transformers unchanged and selectable. **Deferred:** `embed('hello')` against the spine's Ollama, and `./scripts/embeddings_shadow.sh` (api default and fastembed vs the v4.1 baseline) in `verify-integration`. |
| R5 | Host reachability and spine isolation | DONE-DEFERRED-INTEGRATION | All 26 published ports (21 in `compose.yaml`, 5 in `compose.lite.yaml`) bind to `${SWARM_BIND_ADDR:-127.0.0.1}`. `deploy/compose.hostports.yaml` (14 services) and `compose.hostports.lite.yaml` (4) attach exactly the internal-only port publishers to the external network `swarm-host`, created per runtime by `scripts/hostports_network.sh` (Docker `enable_ip_masquerade=false`; Podman `no_default_route=true`, looked up in the Podman docs and netavark source). `make up` / `make up-lite` include them with `HOSTPORTS=1`. `docker compose config` validates both combinations here (no daemon: config only); with the default, 21 ports resolve to `host_ip: 127.0.0.1`. `tests/test_hostports.py` (11): every port loopback-bound; with the override no port publisher is internal-only and the override names exactly those services; `agent-*` and `relay` are on `swarm-internal` alone in every combination. `lite_smoke.sh` asserts host→5432/4222/6379/8200 (exit 3) and no outbound TCP from the postgres container (exit 4) right after the spine is up. **Deferred:** `./scripts/lite_smoke_modes.sh` in `verify-integration` — default mode first, `HOSTPORTS=1` only on exit 3, mode recorded and printed. No container runtime here, so neither mode was exercised. |
| R6 | Image targets from evidence | DONE-DEFERRED-INTEGRATION | `scripts/image_sizes.sh`: agent ≤ 850 MB, ingest ≤ 450 MB, relay ≤ 160 MB, headroom ≤ 760 MB (R1). README, RUNBOOK (Footprint) and the L1.4 row agree; a test reads the four numbers from the script and checks the three documents against them. The gate tools stay in the agent image (`--group gate` asserted). The evidence: agent environment ≈ 574 MB + base and git ≈ 785 MB; ingest environment 236 MB + base (D-040). **Deferred:** `./scripts/image_sizes.sh` in `verify-integration` — real sizes need a container runtime. |
| R7 | Land v4.2 "Elevation+" on this branch | DONE-DEFERRED-INTEGRATION | `ce2edd9` cherry-picked; five conflicts (Makefile ×2, README, RUNBOOK, `requirements-elevation.txt`, plus `compose.yaml` since R5) resolved keeping both sides. Lean toolchain: `claude-agent-sdk` = extra `escalation` (0.2.180), `strix-agent` = group `security` (1.7.0) with conflicts against `agent`, `ingest`, `headroom-proxy`; `uv lock` 374 packages; agent / ingest / headroom exports and the nine earlier generated requirements files byte-identical; `requirements-security.txt` and `requirements-escalation.txt` generated. Six missing variables added to `.env.example`; Zone A rows for the Strix image and DinD; `swarm-codex` is a fourth Zone C closure — `license_gate.py --zone C --python-only` still exit 0 (373 entries, 184 in no image). Version 4.2.0 in the four places the task names (`pyproject.toml` `version`, `relay/package.json`, the relay lockfile, the README title); the `pyproject.toml` description and the Perses dashboard title followed in the review fixes. `tests/test_v42.py` 35 pass (24 from v4.2, one of them rewritten to assert fail-closed, 11 new). Every v4.2 make target, option and variable is present (test). v4.2 defects corrected against each tool's source at the pinned version: Codex image (Node purged, unpinned CLI), `codex review` invocation and fail-open parsing, audit config keys and network, Strix variables / `--output json` / report shape / telemetry, `shadow-eval-engines` comparing aider with itself, five Antidoom flags upstream lacks (D-041). `make ci-local` green: 292 passed, 2 skipped. **Deferred:** Codex lane image build, `./scripts/codex_egress_audit.sh`, `./scripts/strix_quick_scan.sh` in `verify-integration`. Not verified at all: two ghcr image names, Codex's real review output shape (D-041 (e)). |
| R9 | An acknowledgement clears only what it declares | DONE | `judge_python`: a row clears only the family of its own license (`GPL-3.0-or-later WITH GCC-exception-3.1` → GPL, `LGPL-2.1-or-later` → LGPL); any other family in the same text or classifiers blocks with a message naming it. Before the scan five verbatim sentences of the standard GPL-3.0 text and the GCC Runtime Library Exception are removed (§13 as specified, plus four more — the real numpy and scipy texts also contain "proprietary" ×4 and "noncommercially" from those license texts, D-042). On the old gate "…The rest is Proprietary." and "Eclipse Public License" passed with an LGPL acknowledgement; now they block. 9 new tests: proprietary / EPL / AGPL classifier / AGPL outside §13 / non-commercial / Creative Commons + acknowledgement block; numpy with only its LGPL row blocks naming GPL; real numpy 1.26.4 and scipy 1.15.3 name exactly GPL and LGPL and pass; only the verbatim sentences are removed. `license_gate.py --zone C --python-only` on the real lock: exit 0, and prints `families in the publisher's text: LGPL, GPL` for both. |
| R10 | The Strix lane runs what upstream ships | DONE-DEFERRED-INTEGRATION | One script, `scripts/strix_quick_scan.sh`, behind `make strix`, `make strix-scan`, the advisory Forgejo `security` workflow and the `verify-integration` step: the Strix CLI from the locked `security` group (`uv sync --frozen --only-group security` into its own environment), `STRIX_SCAN_MODE` default `quick`, `STRIX_TARGET` default `./`, `STRIX_TELEMETRY=false`, `LLM_API_BASE` the model gateway. `STRIX_IMAGE` is pinned to `ghcr.io/usestrix/strix-sandbox:1.3.0` — read from the installed strix-agent 1.7.0 (`strix/config/settings.py`, `RuntimeSettings.image`), in the script, `.env.example` and a Zone A row. The compose service `strix` and `deploy/k8s/strix.yaml` are **moved** to this lane (LEDGER, D-043). Ran here: `make -n strix` and `make -n strix-scan` both print `./scripts/strix_quick_scan.sh`; `docker compose config` (also with `--profile security`) rc 0; the locked CLI installed and `strix --help` lists every flag the lane passes. 5 tests (was 1): no compose/k8s file names `ghcr.io/usestrix/strix:` and no service mounts `docker.sock`; both make targets resolve to the script; the script's defaults; `STRIX_IMAGE` in the script, `.env.example` and licensing.md equals the installed package's default; the flags exist in the locked CLI. The last two read the environment `ci-local` / `ci.yaml` sync as `STRIX_ENV`. Deferred: the real scan (needs Docker and the gateway) — `verify-integration` step "Strix quick scan". |
| R11 | Wire escalation, rubric and Codex review into their flows | DONE-DEFERRED-INTEGRATION | All three off by default, fail closed (D-044, `conventions/escalation.md`). **Escalation:** a `swarm-hard` task (label stored in `tasks.labels`, or the title marker) whose gate is red after its repair budget, with `ROUTE_API_FALLBACK=1`, raises `EscalationHandoff`; `escalation.hand_off` moves it to `escalated`, stores the failing diff and gate output in `escalations` and writes the outbox row on `swarm.tasks.escalation` in one transaction (migration `011_escalation.sql`, mirrored in `db/schema.sql`; durable consumer `escalation`). The lane is the host-run `make escalation` (`agent/escalation_worker.py`, environment `uv sync --group agent --extra escalation`): compare-and-set claim, `escalate()`, patch applied to a fresh clone, the same two-stage gate once, push of `feature/*` and `PR_OPENED` with `escalated=1`; every failure is `FAILED` with the reason → DLQ. At most one per task (primary key + `escalated_at`). **Rubric:** `RUBRIC_ENABLED=1` adds a pre-push review step (`agent/review_gate.py`); first MISS → one revision with the notes, second MISS → escalation or needs-human, counter `tasks.rubric_misses`. **Codex:** `CODEX_REVIEW=1` adds `codex_review.review` to swarm-hard reviews; its ERROR does not block unless `CODEX_REVIEW_REQUIRED=1`. Ran here: 47 tests in `tests/test_r11_flow.py` on real Postgres with a local bare repository as the remote and the real gate — good patch → gate → pushed branch, `done`, `escalated=1`; red patch, stale patch, no patch, SDK unavailable, key lease failed, Forgejo lease failed → DLQ reason, nothing pushed; flags off → the call and the `PoisonError` are what they were and the database is not touched; flag without label and label without flag → no hand-off; second escalation refused; hand-off rolls back as a whole; rubric HIT / MISS → one revision / MISS twice → needs-human or hand-off / never a third engine run / a redelivered task cannot buy another revision; Codex finding in the aggregate, BLOCK blocks, ERROR advisory by default and blocking when required; migration 011 twice over all migrations and alone on a v4.1-shaped table; the real `uv export` of all four images has no `claude-agent-sdk`. `make ci-local`: 352 passed, 2 skipped. Deferred: one real escalation run — `verify-integration` step `scripts/escalation_lane.sh --smoke`, reported as SKIP with the reason unless `ROUTE_API_FALLBACK=1` and the Claude key lease succeeds. |
| R8 | Close-out | DONE-DEFERRED-INTEGRATION | First half in `a0ef813` (OWNER_STOP rewritten, footprint refreshed). Three adversarial reviews (sections below): R1–R7, R9–R11, and a second pass over the fix commits — every confirmed finding fixed with a test (`50c284a`, `5b53d14`, `bca09a8`, `57f7fbb`, `13c8abc`). On the final tree: `make ci-local` all gates passed (pytest 444 passed, 2 skipped — the two real-fastembed tests); `REQUIRE_POSTGRES=1 pytest -q` on Postgres 16 + pgvector 440 passed, 6 skipped (fastembed, and the four Headroom/Strix environment tests that `ci-local` provides), no Postgres test skipped. OWNER_STOP: three capabilities wired and off, Strix image resolved, tag commands with the close-out hash; PR #3 description rewritten. **Deferred:** `make verify-integration` (section below). |

### Adversarial review of R1–R7 (39 agents: 4 finder dimensions, 1 skeptic per finding)

Range `cfe17c5..079ea12`. 35 findings, each given to a skeptic told to
refute it: 31 confirmed, 4 rejected (a usage limit stopped 15 skeptics on
the first run; the run was resumed and all 35 were judged). The 31
confirmed findings are 11 distinct defects. Each fix has a test.

| # | defect (confirmed findings) | fix | test |
|---|---|---|---|
| 1 | The license gate asked pypi.org for every lock entry whatever its registry, so the lock `make torch-cpu-lock` writes (`torch …+cpu` from PyTorch's index) was exit 2 — in `verify-integration` right after that step, and in CI once committed (3) | entries from an index in `ALTERNATE_INDEXES` are judged by the pypi.org metadata of their public version and named in the report | `test_a_torch_cpu_lock_entry_is_judged_by_its_public_version`, `test_the_python_run_passes_on_a_cpu_lock_and_names_the_entry` |
| 2 | A git, URL or path dependency was in no list the gate looks at: it shipped unjudged (1) | exit 2 for a lock entry from any other source or registry, for an image closure line that is not a pin, and a violation for a shipped pin without metadata | `test_a_lock_entry_the_gate_cannot_judge_is_exit_2` (6 sources), `test_an_image_closure_with_something_that_is_not_a_pin_is_exit_2` (4), `test_a_shipped_pin_without_metadata_is_a_violation` |
| 3 | An override row could clear free text naming BUSL / Business Source, Commons Clause or Elastic in the Python path (1) | those families joined `REFUSED`; the syft path uses the same list | `test_an_override_row_cannot_clear_the_families_hard_rule_9_names` (6) |
| 4 | `scripts/strix_quick_scan.sh` could not succeed: strix-agent 1.7.0 exits 2 when it has findings (the script stopped before routing them) and writes no report when it has none (the script then exited 1) (3) | exit 0 and 2 are a completed scan; a new report decides whether 2 meant findings; a clean scan passes; `STRIX_FAIL_ON` makes it blocking | four `test_strix_lane_*` tests driving the script with a fake CLI |
| 5 | The security workflow's routing step ran an interpreter without the script's imports, and the runner has no database (3) | the workflow runs the shared script with `STRIX_ROUTE=0`: findings are printed in the job log; `make strix` on the lane host writes lessons | `test_strix_lane_blocks_only_when_asked_and_can_skip_routing` |
| 6 | The Headroom service set `OPENAI_BASE_URL`; the 0.31.0 proxy reads `OPENAI_TARGET_API_URL`, so every request went to api.openai.com — a 502 on the no-egress network (1) | compose and k8s set `OPENAI_TARGET_API_URL` | `test_proxy_forwards_to_the_upstream_the_deployments_configure` (real proxy, fake upstream) |
| 7 | A backtick in a `verify-integration` step label ran `codex --version` on the host (4) | label reworded | `test_no_verify_integration_step_label_can_run_a_command` |
| 8 | The Codex lane image copied `node:22-slim`'s whole global `node_modules` — npm (Artistic-2.0) and corepack in a Zone C image no gate saw (3) | the npm payload is `deploy/codex/package-lock.json` (`npm ci`), only that and `node` are copied, the gate scans the lock | `test_codex_image_ships_only_the_locked_npm_payload_and_the_gate_scans_it` |
| 9 | `deploy/antidoom/compose.yaml` ran `uv run antidoom` one directory above the clone and installed uv with `pip` in an image without it (1) | runs in the clone; uv is the host's binary, mounted read-only | `test_antidoom_runs_in_the_clone_and_does_not_need_pip_in_the_image` |
| 10 | The documented Tier B model pull ran in a pod the default-deny policy blocks (1) | `deploy/k8s/embeddings-model-pull.yaml`, a temporary HTTPS-egress policy for that pod alone, applied and deleted around the pull | `test_the_tier_b_embedding_model_pull_has_a_procedure_that_works_under_default_deny` |
| 11 | Stale statements: four in `conventions/licensing.md`, the R4 test count (15, is 14) and "4.2.0 everywhere" in STATE (2) | corrected; `pyproject.toml` description and the Perses dashboard title now say v4.2.0 | `test_licensing_md_describes_the_gate_as_it_is`, `test_version_labels_follow_the_release` |

The Codex lanes (9 confirmed findings, 5 defects), fixed against the
pinned CLI's source (`openai/codex`, tag `rust-v0.167.0`), which three
research agents read and three skeptics re-checked (D-046):

| # | defect | fix | test |
|---|---|---|---|
| 12 | `codex exec --oss` without `-m` runs Codex's own `gpt-oss:20b` and asks Ollama to pull it; "runs Ornith" was false for the engine, the audit and `shadow-eval-engines` | the default flags carry `-m <CODEX_MODEL>` (the swarm's model as Ollama lists it); the audit uses the same flags | `test_codex_engine_defaults_select_the_swarms_model_and_can_edit` |
| 13 | No sandbox flag meant read-only (no edits), and Codex's sandbox — bubblewrap with user namespaces — cannot start in the hardened containers at all | `--sandbox danger-full-access`: the container is the sandbox, as for aider | same test |
| 14 | `codex-engine` could not start Codex: `CODEX_HOME` on a fresh tmpfs never existed (exit 1), and nothing told Codex where Ollama is | the worker creates `CODEX_HOME` before the first run; the service sets `CODEX_OSS_BASE_URL`; the offline profile is baked into the image as `/etc/codex/config.toml` and now also turns off the plugins sync, feedback and metrics export | `test_codex_lane_can_start_codex`, `test_codex_lane_image_carries_the_offline_profile`, `test_engine_subprocesses_do_not_inherit_stdin` |
| 15 | `make codex-review` always ended in ERROR (`--oss` names no provider) and could never be right: `codex exec review --base` prints the review as rendered text only, so the parser mapped any real stream — a P0 finding, a failed turn — to PASS | the review runs `codex exec … --output-schema` with the diff in the prompt and validates the event stream and the JSON document strictly; the legacy parser returns ERROR for anything that is not a finding list | 25 cases in `test_codex_review_*` and `test_legacy_findings_parser_no_longer_passes_what_is_not_a_finding_list` |
| 16 | (found while fixing 8) the Codex platform package also bundles LGPL binaries — bubblewrap and a GStreamer voice runtime — inside an image the gate treats as permissive-only | the build removes both and fails if any is left | `test_codex_image_ships_only_the_locked_npm_payload_and_the_gate_scans_it` |

Rejected, with the skeptic's reason: the Zone B denylist ignoring a short
free-text `license` field (it is what the R2 text specifies, and the full
Zone B run has syft over the lock); an acknowledgement clearing every
family (a recorded decision, D-036 (d) — replaced by R9 while this review
ran); Antidoom's compose service having no Zone A row (it is not a swarm
network service, and its image has a row among the base layers);
`codex-engine` on the `egress` network (v4.2's design, which R7 had to
land intact).

### Adversarial review of R9–R11 (same workflow; range `a0ef813..f6fbb00`)

26 agents. 22 findings, each given to a skeptic told to refute it: 21
confirmed, 1 rejected. The 21 are 11 distinct defects, fixed below, each
with a test. The rejected one — `make dlq-replay` of a failed escalation
stranding the task — cannot be reached, by the skeptic's reading of
nats-server 2.12: the lane ends a failed escalation with `term()`, which
removes the message from the work queue and writes no `SWARM_DLQ` entry to
replay. Row 8 keeps the replay change anyway; it is harmless.

| # | defect | fix | test |
|---|---|---|---|
| 1 | R11: a lane failure that is not a `PoisonError` — a gate that times out, an SDK error, a clone or push timeout — killed the lane and left the task `claimed` for ever, with no `FAILED` event and no reason | `handle()` ends every failure in `FAILED` with its reason; `run_escalated_patch` maps `TimeoutError`; `escalate()` turns SDK errors into `EscalationUnavailable` | `test_a_timeout_or_a_crash_in_the_lane_still_ends_in_failed` (2), `test_sdk_errors_become_escalation_unavailable` |
| 2 | R11: `extract_patch` applied only the first fenced block; a reply with one fence per file was truncated, and the partial change was pushed when its gate was green | every fenced diff is joined, in order | `test_a_reply_with_one_fence_per_file_is_one_patch` |
| 3 | R11: the lane's gate environment was a denylist by name: it dropped `GIT_CONFIG_KEY_n` but kept `GIT_CONFIG_COUNT`/`VALUE_n` (every `git` call in the gate failed, stage 1 was silently skipped) and passed `FORGEJO_URL`, `OLLAMA_API_BASE` and others through | an allowlist (tool path, locale, git identity); the gate's own `git` calls keep the worker's environment | `test_the_lanes_gate_survives_git_configuration_from_the_environment`, `test_extract_patch_and_the_gate_environment` |
| 4 | R11: no test failed when the worker was un-wired — the hand-off in the message loop and the flow arguments in `handle_task` were never executed by a test; the "token not in the clone" assertion could not fail; the lane's `feature/*` guard and token scrubbing were untested | the worker's and the lane's per-message handling are functions (`process`), driven end to end with a fake message; the fixture's remote URL carries the secret | `test_the_worker_hands_a_swarm_hard_failure_to_the_lane`, `test_the_worker_fails_the_task_as_before_without_flag_or_label` (3), `test_the_worker_hands_a_task_off_only_once`, `test_the_lane_acks_terms_or_skips_a_message`, `test_the_lane_refuses_a_branch_that_is_not_feature`, `test_a_lane_failure_never_carries_the_token` |
| 5 | R11: on a second rubric MISS the grader's notes came before the gate output, and the escalation prompt keeps only the tail | notes last | assertion in `test_second_miss_escalates_when_escalation_is_enabled_for_the_task` |
| 6 | R9: the GPL-3.0 §13 passage was `heading.*?closing words` — anything between a stray heading and a later real §13 disappeared from the scan | the paragraph is spelled out literally | `test_section_13_is_not_a_wildcard` |
| 7 | R9: "Affero GPL" / "Affero General Public License" was classified as GPL, which the GCC-exception acknowledgement clears | the AGPL family matches `Affero` | `test_an_acknowledgement_never_clears_the_affero_family_however_it_is_spelled` (4) |
| 8 | R11: D-044 (d), three comments and `conventions/escalation.md` said a failed escalation reaches `SWARM_DLQ`; `term()` does not feed that stream (it captures `MAX_DELIVERIES` only), and `make dlq-replay` of a message from the lane's subject would have stranded the task | wording corrected to what happens; a replayed escalation message goes back to the task's role subject | `test_a_replayed_escalation_message_goes_back_to_the_role_subject` |
| 9 | R11: after a green gate the lane committed and pushed in the clone the gate had just run model-written code in. A hook or `.git/config` planted there would have run inside the push, with the token-bearing URL as its argument and the lane's whole environment | the commit and the push happen in a second clone that nothing ran in, with hooks and user/system git config off, and only when its base commit and patched tree equal the gated ones | `test_code_run_by_the_gate_cannot_reach_the_token_through_git` (fails on the old code: the planted hooks fire), `test_the_lane_pushes_only_what_the_gate_saw` |
| 10 | R11: `swarm-hard` was decided after `CONTEXT_PACK=1` had appended retrieved text to the title; a chunk mentioning `[swarm-hard]` made an unlabelled task eligible for the hosted lane | decided on the task as ingested, before the pack | `test_swarm_hard_is_decided_before_the_context_pack_is_appended` |
| 11 | R11: `ROUTE_API_FALLBACK=1 make verify-integration` — the only way to run the real escalation step — turned the unit-test step red, because the suite read the flag from the caller's environment | every test starts with the four opt-in flags off (`tests/conftest.py`) | the suite passes with all four set in the environment |

### Second pass — the fix commits reviewed (range `f6fbb00..57f7fbb`)

22 agents. 18 findings, each given to a skeptic: 18 confirmed, none
rejected — 13 distinct defects in or left behind by the fixes above. Each
is fixed with a test. This pass's own fixes were not reviewed again.

| # | defect | fix | test |
|---|---|---|---|
| 1 | The Codex reviewer decoded the diff strictly: a Latin-1 file in a change raised out of `review()`, and nothing between there and the worker's loop catches a `ValueError` — the worker died and the task stayed `claimed` | bytes, decoded leniently; a NUL is an ERROR; `review()` turns any exception into one ERROR finding | `test_codex_review_never_raises_into_the_task_flow`, `test_codex_review_a_nul_byte_in_the_diff_is_not_reviewed` |
| 2 | The Codex token meter scanned the whole transcript for "input … output …" first: prose with those words under-charged the budget or crashed on `int("")` | the shutdown total wins (last `tokens used` line); both forms are whole lines that hold a number | `test_codex_token_meter_reads_what_exec_prints` (a realistic transcript) |
| 3 | `prepare_engine()` ran outside the `try`: an uncreatable `CODEX_HOME` was an unhandled `OSError` and leaked the workdir | inside the `try`; a `PoisonError` with the reason | `test_an_engine_that_cannot_be_prepared_fails_the_task_cleanly` |
| 4 | The review prompt, diff included, was one command-line argument: over 131072 bytes is `E2BIG` | the prompt goes in on stdin (`codex exec … -`) | `test_codex_review_a_large_prompt_is_not_a_command_line_argument` |
| 5 | The legacy `parse_findings` still passed prose around a finding line, and the live review's own document with a P0 finding | any non-JSON line is ERROR; a document with integer priorities or an overall verdict is ERROR there | `test_legacy_findings_parser_no_longer_passes_what_is_not_a_finding_list` |
| 6 | The lane looked `git` up on a PATH whose first entry (its virtualenv) the gate's code can write to, and its first clone ran with the worker's full environment and user git config | an absolute system `git`; every lane subprocess gets the allowlisted environment, git with user/system config and hooks off; the token is only an argument of that git | `test_the_lane_runs_its_own_git_and_pushes_the_patch_it_was_given` |
| 7 | The second clone re-read the patch file from a directory the gate's code can write to; only the tree comparison stood in the way, and no test covered it | the patch is held in memory and written to a new file per clone; the tree comparison has its own test | same test (the gated test rewrites every `*.patch`), `test_the_lane_compares_the_tree_not_only_the_base` |
| 8 | A lane stopped with Ctrl-C or SIGTERM mid-task left the task `claimed` for ever: `CancelledError` is not an `Exception`, and the redelivered message could not be claimed | the lane gives the task back (`claimed` → `escalated`) before it stops; RUNBOOK says how to see and fail a task whose lane was killed | `test_a_lane_stopped_mid_task_gives_the_task_back` |
| 9 | `test_engine_subprocesses_do_not_inherit_stdin` could not fail: pytest's capture already makes fd 0 `/dev/null` | asserts on the spawn call | the test itself |
| 10 | RUNBOOK and two workflow comments still said removing `continue-on-error` makes the Strix job blocking; `STRIX_FAIL_ON` was not in `.env.example` | all three say "remove it and set `STRIX_FAIL_ON`"; both variables documented | assertions in `test_strix_lane_blocks_only_when_asked_and_can_skip_routing` |
| 11 | Antidoom: `${UV_BIN:-/usr/local/bin/uv}` — where uv is elsewhere, Compose creates a directory at that path and mounts it | `UV_BIN` is mandatory, with a message; the file's usage line shows it | `test_antidoom_runs_in_the_clone_and_does_not_need_pip_in_the_image` |
| 12 | The egress audit told the operator to build the image with `make codex-engine`, which produced another tag than the one it audits | the audit prints the build command for the tag it looks for; `CODEX_AUDIT_IMAGE` and `CODEX_AUDIT_NETWORK` are in `.env.example` | assertion in `test_codex_engine_defaults_select_the_swarms_model_and_can_edit` |
| 13 | The temporary Tier B egress policy made the embeddings pod — which agents may call, and whose API pulls from any registry host named in a request — a way out while applied, and covered in-cluster addresses | private ranges excluded; manifest, embeddings header and RUNBOOK say: only while no agent pod runs | `test_the_tier_b_embedding_model_pull_has_a_procedure_that_works_under_default_deny` |

Also from this pass: LEDGER rows for the two-clone lane, the `task_flow`
order, the test fixture and the lane's failure handling; the R11 row above
describes the lane as first committed — its failure wording ("→ DLQ") and
test count are superseded by these review sections and D-047 (d).

### Review round — closed 2026-11-30 (tag `lean-review-round`)

Every row R1–R11 is DONE or DONE-DEFERRED-INTEGRATION. The fixes of the
second pass were not reviewed again. Deferred to the runtime host, all
inside `make verify-integration` (the steps this round added or changed):

- `./scripts/image_sizes.sh` and `./scripts/headroom_image_smoke.sh` — R1, R6
- `uv run --no-sync python .forgejo/scripts/license_gate.py --zone C` and
  `--zone B` — the syft part of R2 (code directories, both npm locks,
  the repository)
- `make torch-cpu-lock` — then the gate above judges the `+cpu` pins
  against download.pytorch.org
- `./scripts/lite_smoke_modes.sh` — R5, default mode first,
  `HOSTPORTS=1` only on exit 3
- the R4 `embed('hello')` against the spine's Ollama and
  `./scripts/embeddings_shadow.sh`
- `$(RUNTIME) build -f deploy/Containerfile.codex -t swarm-codex:dev .` and
  `./scripts/codex_egress_audit.sh` — R7
- `./scripts/strix_quick_scan.sh` — R10
- `./scripts/escalation_lane.sh --smoke` — R11, SKIP unless
  `ROUTE_API_FALLBACK=1` and the Claude key lease succeeds

What only the owner can do is in [OWNER_STOP.md](OWNER_STOP.md).

## Closing round (R12–R17)

Opened 2026-11-30 on head `4a9bffa` from an independent check of that head
and a reading of the queue path against NATS's and Forgejo's own
documentation (v4.1 T2.6, T5.1, T5.3; v4.2 T7.1–T7.3, T7.7, T8.3). The
review round above stays closed. Resume: re-paste the closing-round prompt;
it continues from the first row that is not `DONE` /
`DONE-DEFERRED-INTEGRATION`.

| id | task | status | evidence / deferred command |
|---|---|---|---|
| R12 | A task being worked on keeps its message; a dead worker's task is taken over | DONE | Migration `012_task_heartbeat.sql` (`heartbeat_at`, `claim_seq`; mirrored in `db/schema.sql`), idempotent on real Postgres. `agent/delivery.py`: one compare-and-set claim that also takes over a claim whose heartbeat is `TASK_CLAIM_STALE_S` old (attempt + 1, `takeover` trace naming the old holder, stream sequence stored); the heartbeat (`heartbeat_at`, then +WPI, then the Valkey lock's compare-and-extend) every `TASK_HEARTBEAT_S` in all three consumers; the lost-claim rules; the nak ladder by delivery count. Blocking calls (OpenBao lease, trace sinks, `HIL` prompt, the lane's key lease) run off the event loop. No exception ends a worker. `make bootstrap`: ack wait `TASK_ACK_WAIT_S`, no backoff, existing consumers edited in place. **Ran here on nats-server 2.12.15** (built from source with `go install`; compose pins `nats:2.12`) and natscli 0.5.2: the old bootstrap's consumers (1 s ack wait + backoff) → 90 s / no backoff in place, a fresh server the same, a re-run "No difference" ×13; `tests/test_r12_nats.py`, three runs, 4/4 each — two workers on one durable: a task running three ack waits delivered once (`num_redelivered` 0) and `done`; the holder SIGKILLed → the other took it over within two ack waits (attempt 1) and finished it; a transient failure once → two deliveries, `done`; five → the `MAX_DELIVERIES` advisory for its sequence in `SWARM_DLQ`. 36 tests in `tests/test_r12_delivery.py` (beats during a slow step and none after the outcome; a blocking lease does not stop the beats; stale claim taken over, fresh not, four concurrent claims → one winner; each lost-claim case; ladder; unexpected exception / failed lease / database down → `pending`, nak, loop goes on; dead owner's lock expires; the lane's takeover and retry; `dlq_triage` leaves a `done` row). `make ci-local`: 480 passed, 6 skipped (fastembed ×2, the four scenarios without `NATS_TEST_URL`); `REQUIRE_POSTGRES=1`: 476 passed, 10 skipped. Also a `verify-integration` step: `./scripts/r12_queue_scenarios.sh` (throwaway `nats:2.12`). D-049. |
| R13 | Every task that ends `failed` reaches morning triage, labelled, exactly once | DONE-DEFERRED-INTEGRATION | Migration `013_task_triage.sql` (`failure_reason`, `triaged_at`, `triage_issue`, `payload`; mirrored, idempotent on real Postgres). `emit()` stores a failure's detail as its reason in the status statement (poison, snowball, the escalation lane — each tested); an advisory sets `max-deliveries after <n>` only when the row has none. All five inserts store the serialized task with the outbox row (four driven in a test, the stored bytes equal the published ones; the smoke's insert checked in source). `make dlq` / the morning routine: drain `SWARM_DLQ`, then one issue per untriaged `failed` row, each row locked while its issue is opened and marked in the same transaction — one pass opens one issue per task, a second none, two passes at once one each, no token or a failed call marks nothing, an advisory plus a failed row → one issue. `agent/forgejo_issues.py` opens every `needs-human` issue with the label's id (found on any page or created); the three scripts send `[7]` to a fake Forgejo that answers a label name with 422, as Forgejo does (types read from pyforgejo 2.0.7, generated from Forgejo's swagger — D-050 (a)). `make dlq-replay TASK=<id>`: one outbox row on the role's (tier's) subject with the stored payload, row `pending`, reason and triage cleared, triaged again when it fails again; no payload / not failed → refused. Comments and docs corrected. **Ran here on nats-server 2.12.15:** `tests/test_r13_nats.py` — a poisoned task: one delivery, `MSG_TERMINATED` advisory for its sequence, `SWARM_TASKS` and `SWARM_DLQ` empty, reason on the row, one labelled issue from the triage pass. 22 tests in `tests/test_r13_triage.py`. `make ci-local`: 502 passed, 7 skipped; `REQUIRE_POSTGRES=1`: 498 passed, 11 skipped. **Deferred:** `uv run --no-sync python scripts/r13_triage_smoke.py` in `verify-integration` (a task with `verify_cmd` false on the running spine → `failed` with a reason, its `MSG_TERMINATED` advisory, `make dlq` opens a `needs-human` issue on Forgejo 11). D-050. |
| R14 | `make graph` runs the same task flow as `make agent` | DONE | `agent_worker.run_claimed` is the post-claim flow (breaker, `handle_task`, outcome → row, event, trace, ack/nak/term); `process` and the graph's `work` node both call it, the graph with the heartbeat its `claim` node started (R12 claim, takeover and lost-claim rules). `plan` reads the stored labels; `report` records a decomposed task's outcome (`done`, or `failed` with a reason and `term()`); `HIL=1` waits in a thread and resumes from the checkpoint. Found and fixed: `plan_subtasks` (blocking HTTP, 300 s) ran on the event loop — now in a thread; "replan once" was tracked by subtask id so a failing replacement was replanned for ever — now per slot. The `orchestration` extra resolves beside `agent` and `dev`, so `ci-local` and CI sync it and the graph tests run there (langgraph 1.2.19). 14 tests in `tests/test_r14_graph.py` with the real graph: poison → `failed` with its reason, terminated; transient → `pending`, nak on the ladder; with the flags on the sandbox gets the worker's exact `review` / `escalate`; success sets the quality, gate-timing and token columns; `should_decompose` sees the labels; a failed decomposition fails the parent with a reason; a replanned slot failing again ends it; an error in the graph → `pending` + nak; a lost claim → the worker's rule; the HIL pause beats and lets the loop run, then resumes. `make ci-local`: 516 passed, 7 skipped; `REQUIRE_POSTGRES=1`: 512 passed, 11 skipped. D-051. |
| R15 | The escalation lane's gate runs sealed | DONE-DEFERRED-INTEGRATION | `ESCALATION_GATE=container` (default): the gate over the patched clone runs in a container from the agent image (`ESCALATION_GATE_IMAGE`, default `swarm-agent:dev`, built by `make escalation` when absent) with `--network none`, `--read-only`, `--cap-drop ALL`, `--security-opt no-new-privileges`, the lane's non-root UID (`--userns keep-id` on Podman), `--pids-limit` / `--memory` from `AGENT_PIDS_LIMIT` / `AGENT_MEM_LIMIT` (now also on the compose agents), a tmpfs `/tmp`, the clone as the only mount, the allowlisted environment, `--rm`; `python -m agent.gate_entry` runs the same `check_workspace` and prints one result line bound to a stdin nonce; anything else is red. Clone, patch, tree comparison, commit, push stay on the host, before and after. No runtime / no image / a root lane → the lane refuses to start; a claimed task fails with the reason. `ESCALATION_GATE=host`: the R11 path, each command in its own process group, the warning at start. Flags read in Docker 27.5's and Podman 5.4's docs (D-052). 21 tests in `tests/test_r15_sealed_gate.py` with a fake runtime that runs the real entry point: the command line carries every flag and no token or secret; only the nonce line counts, anything unreadable is red; red gate → `failed`, nothing pushed; green → pushed, the gate clone before the container and the push clone after; no runtime → `failed` (fail closed) and the lane refuses to start; missing image and root refused; a gate past its time is removed (`rm -f`); host mode warns, and a child the gate left is dead before the push clone; the sealed check's snoop test is green outside a seal. The R11 suite runs unchanged in host mode (conftest). `make ci-local`: 537 passed, 7 skipped; `REQUIRE_POSTGRES=1`: 533 passed, 11 skipped. **Deferred:** `./scripts/escalation_lane.sh --sealed-check` (a patch whose test opens a socket and looks for a host process is red in the real container) and the R11 escalation smoke in container mode, both in `verify-integration` — no container runtime here. D-052. |
| R16 | The Codex engine runs sealed by default | DONE | `codex-engine` is on `swarm-internal` only — what `make codex-audit` tests; `CODEX_EGRESS=1 make codex-engine` adds `deploy/compose.codex-egress.yaml` (the `egress` network and `CODEX_EGRESS=1`, nothing else), and the worker warns at start on that lane that commands the model runs can reach the internet. RUNBOOK, README and `conventions/security-scope.md` name the command for each audit outcome. **Ran here:** `docker compose config` — default: `codex-engine` networks `[swarm-internal]`, internal; with the override `[egress, swarm-internal]` and the seal keys unchanged; `make -n codex-engine` with and without `CODEX_EGRESS=1`. 6 tests in `tests/test_r16_codex_network.py`; one v4.2 assertion moved to the override (D-053 (e)). `make ci-local`: 543 passed, 7 skipped; `REQUIRE_POSTGRES=1`: 539 passed, 11 skipped. D-053. |
| R17 | Close-out | DONE-DEFERRED-INTEGRATION | One adversarial review of R12–R16 (`4a9bffa..f77e8c3`; 15 agents, 11 findings, 10 confirmed, 1 rejected — 6 distinct defects) fixed in `b939a47`, each with a test that fails on the unfixed code; that commit read once by a reader that did not write it — two more defects (older, in the code it touches) fixed in `d2162d4`, each with such a test. On the final tree: `make ci-local` all gates passed (557 passed, 7 skipped — fastembed ×2, the five real-server scenarios without `NATS_TEST_URL`); `REQUIRE_POSTGRES=1` 553 passed, 11 skipped (no Postgres test skipped); `tests/test_r12_nats.py` + `tests/test_r13_nats.py` on nats-server 2.12.15: 5 passed. OWNER_STOP: tag `lean-closing-round`, the new `verify-integration` steps, migrations 002–013 and the in-place consumer update, the resolved entries dropped, what R12–R16 could not verify. PR #3 description updated. **Deferred:** the `verify-integration` steps below. |

### Adversarial review of R12–R16 (range `4a9bffa..f77e8c3`)

15 agents: 4 finder dimensions, one skeptic per finding told to refute it.
11 findings: 10 confirmed, 1 rejected — 6 distinct defects. Each is fixed
with a test that fails on the unfixed code (checked by swapping the file
back).

| # | defect (confirmed findings) | fix | test |
|---|---|---|---|
| 1 | R15: the sealed gate started `python -m agent.gate_entry` in the mounted clone — in the real image every gate would be red (the image's `agent` is not on `sys.path` there), and a patch adding `agent/gate_entry.py` could read the nonce and print green (3) | `-w /app`, `-e PYTHONPATH=/app`, `python -P -m agent.gate_entry --repo /workspace`; the entry drops `PYTHONPATH` before the checks; the fake runtime mirrors the image (its injected `PYTHONPATH` hid the defect) | `test_a_patch_cannot_replace_the_gate_entry_point`, `test_the_entry_point_hides_its_pythonpath_from_the_checks`, `test_a_green_gate_in_container_mode_pushes_from_the_host` |
| 2 | R14: with `HIL=1` a redelivered task kept the first run's `outcome` in the checkpoint, skipped the approval, was terminated unrun and left `claimed` (2) | per-run keys reset for each delivery; the pause read from `aget_state().next`; no recorded outcome → retry | `test_with_hil_a_redelivered_task_is_approved_and_runs_again`, `test_a_graph_that_ends_without_an_outcome_is_retried_not_settled` |
| 3 | R13: one failed task with a blank or NULL title crashed every triage pass (`''.splitlines()[0]`) | "(untitled)", or the first non-blank line | `test_a_task_without_a_title_is_triaged_and_does_not_block_the_rest` (4 cases) |
| 4 | R13: `make dlq-replay SEQ=<n>` left `failure_reason` and `triaged_at`, so a replayed task that failed again was never triaged again (2) | cleared, as by the by-id replay | `test_a_task_replayed_by_sequence_that_fails_again_is_triaged_again` |
| 5 | R12: no beats between the claim and the claim-time traces (blocking HTTP), or while a failure was being written | the heartbeat starts at the won claim and stops after the outcome is recorded, in all three consumers | `test_beats_start_at_the_claim_before_the_traces`, `test_beats_go_on_until_the_failure_is_recorded` |
| 6 | R13: "→ DLQ" for terminated tasks left in README (3), `speculative_patch.py`, `doomloop_probe.py` | corrected; `AGENTS.md` left to the operator (D-054 (f)) | — (documentation) |

Rejected: the 2g compose memory limit capping the 4g `/tmp` tmpfs — recorded
and switchable (`AGENT_MEM_LIMIT`); noted in OWNER_STOP as a sizing choice.
After the fixes: `make ci-local` 554 passed, 7 skipped; `REQUIRE_POSTGRES=1`
550 passed, 11 skipped; `tests/test_r12_nats.py` + `tests/test_r13_nats.py`
on nats-server 2.12.15: 5 passed. D-054.

### The fix commit read by a second reader (`b939a47`)

One reader that did not write it. Fixes 2–6 above hold. Two defects in the
code it touches, both older than it, each fixed with a test that fails on
the unfixed code:

| # | defect | fix | test |
|---|---|---|---|
| 7 | R15: the checks run as the entry point's children with its uid — a conftest read the nonce from `/proc/<ppid>/mem` and wrote a forged green line to `/proc/<ppid>/fd/1` (reproduced with all capabilities dropped) | `prctl(PR_SET_DUMPABLE, 0)` right after reading the nonce; nothing runs if it fails | `test_a_check_cannot_read_the_nonce_or_write_the_result_through_proc` (the reader's attack, under `setpriv` without capabilities) |
| 8 | R14: `GRAPH_CHECKPOINT=postgres` built the sync `PostgresSaver`; the async graph raises `NotImplementedError` on every task | `AsyncPostgresSaver` opened in `main()` (async context manager, `await setup()`); without the package, memory and a warning, as before | `test_postgres_checkpoints_use_the_async_saver`, `test_without_the_postgres_package_checkpoints_stay_in_memory` |

### Closing round — closed 2026-11-30 (tag `lean-closing-round`)

Every row R12–R17 is DONE or DONE-DEFERRED-INTEGRATION. The fixes of the
second reader were not reviewed again. Deferred to the runtime host, inside
`make verify-integration` (the steps this round added):

- `./scripts/r12_queue_scenarios.sh` — R12, R13 on a throwaway `nats:2.12`
  (already green here on nats-server 2.12.15 built from source)
- `uv run --no-sync python scripts/r13_triage_smoke.py` — R13 on the running
  spine and Forgejo 11
- `./scripts/escalation_lane.sh --sealed-check` — R15, the real container
- `./scripts/escalation_lane.sh --smoke` — R11 in container mode (R15),
  SKIP unless `ROUTE_API_FALLBACK=1` and the Claude key lease succeeds
- `env REQUIRE_POSTGRES=1 uv run --no-sync pytest -q` — now also R12–R16's
  Postgres tests, on the spine's pgvector image

What only the owner can do is in [OWNER_STOP.md](OWNER_STOP.md).

## Last fixes (R18–R22)

Opened 2026-11-30 on head `7690add` from an independent check of that head
on a second machine (which confirmed the closing round, its five real-server
scenarios on nats-server 2.10.7 included). The closing round stays closed.
Resume: re-paste the last-fixes prompt; it continues from the first row that
is not `DONE` / `DONE-DEFERRED-INTEGRATION`.

| id | task | status | evidence / deferred command |
|---|---|---|---|
| R18 | Durable graph checkpoints install from the lock | DONE | `langgraph-checkpoint-postgres>=3.2` and `psycopg[binary]>=3.2` in the `orchestration` extra: `uv lock` added four packages (langgraph-checkpoint-postgres 3.2.1, psycopg 3.3.9, psycopg-binary 3.3.9 — its own libpq —, psycopg-pool 3.3.3), changed no other version; `requirements-orchestration.txt` regenerated; `uv lock --check` passes. `license_gate.py --zone C --python-only` and `--zone B --python-only` exit 0 (377 entries, 188 in no image); licensing row (LGPL-3.0-only, Zone B, in no image); `test_no_image_closure_contains_psycopg_or_the_checkpoint_package` on the real `uv export` of every image. **With the real package on real Postgres:** `open_checkpointer` set up its four tables in the test schema; a task run wrote its checkpoints; a second process opened on the same database read that task's checkpoint and handled the redelivery to `done` (`tests/test_r18_checkpoints.py`). The stand-in and fallback tests stay. `make ci-local`: 561 passed, 7 skipped; `REQUIRE_POSTGRES=1`: 557 passed, 11 skipped. D-055. |
| R19 | The compose agents have no limit unless one is set | DONE | The agent base carries no `pids_limit` / `mem_limit` (as before R15); a set `AGENT_PIDS_LIMIT` / `AGENT_MEM_LIMIT` applies to every compose agent through `deploy/compose.agent-pids-limit.yaml` / `compose.agent-mem-limit.yaml`, which the Makefile adds. The sealed gate keeps 512 / 2g and follows the variables when set. `.env.example` and RUNBOOK §5: tmpfs pages count against a memory limit. **Ran here** (`docker compose config`): nothing set → no limit on any agent; either set → that limit on all four, nothing else changed, no agent outside `--profile swarm`; the gate's command line 512 / 2g by default, the set values otherwise; `make -n up` in each form. 8 tests in `tests/test_r19_agent_limits.py`; one R15 assertion replaced (D-056 (d)). `make ci-local`: 569 passed, 7 skipped; `REQUIRE_POSTGRES=1`: 565 passed, 11 skipped. D-056. |
| R20 | A worker that lost its claim touches nothing | DONE | Every outcome — row, event, hand-off, ack/nak/term — is written by one statement guarded by `status='claimed' AND claimed_by=<holder>` in the event's transaction (`ClaimLost` rolls it back); a beat that finds another worker on the row stops beating and cancels the step, whose commands run in their own process groups and are killed with it (the sealed gate's container removed); then a `claim-lost` trace and nothing else — in `make agent`, `make escalation` and `make graph`. 13 tests in `tests/test_r20_claim_lost.py` (11 fail on the pre-R20 modules): taken over mid-task → step cancelled, its child process gone, the row keeps the new holder's state, no event, no ack/nak/term; the guarded statement refuses `done`, poison, snowball, hand-off and retry; the holder's own outcomes unchanged; the lane mid-escalation and on its failure path; the graph's work node and its subtask coordinator; a cancelled sealed gate removes its container. **On nats-server 2.12.15**, the sixth scenario in `tests/test_r12_nats.py` (holder SIGSTOPped past the stale limit, the other worker takes over and finishes, SIGCONT): `done` once, by the second worker, one event, the message acked once, the first leaves `claim-lost` and no outcome — three runs green; it fails on the pre-R20 code. One R12 assertion replaced (D-057 (f)). `make ci-local`: 582 passed, 8 skipped; `REQUIRE_POSTGRES=1`: 578 passed, 12 skipped. D-057. |
| R21 | `AGENTS.md` says what happens | DONE | Rule 7 reads as given (one line changed; agents-md gate 2096 bytes ✓). `tests/test_r21_agents_md.py` asserts it names morning triage and the `needs-human` issue and not the DLQ (fails on the old text). `make ci-local`: 583 passed, 8 skipped; `REQUIRE_POSTGRES=1`: 579 passed, 12 skipped. D-058. |
| R22 | Close-out | DONE-DEFERRED-INTEGRATION | Each of R18–R20 read once by an agent that did not write it; ten defects confirmed, each fixed with a test that fails on the code read (D-059): R18 — a stale count in `conventions/licensing.md`; the acceptance test skipped under `REQUIRE_POSTGRES=1` without the extra (`b05bc13`). R19 — a limit in `deploy/.env` was ignored; the smokes started their agent without the overrides; a broken override was a skip (`5a381a0`). R20 — a loss found before the cancel was wired let the step run to its push; the lane's retry path wrote and nak'd after a loss; `retry` nak'd a task the new holder had let go; a cancelled step left the Codex review's commands running; the rubric counter and the coordinator's subtasks were not guarded (`82c1561`). That ended reviewing. **On the final tree:** `make ci-local` 604 passed, 8 skipped; `REQUIRE_POSTGRES=1 pytest` 600 passed, 12 skipped; the six real-server scenarios (`tests/test_r12_nats.py`, `tests/test_r13_nats.py`) 6 passed on nats-server 2.12.15. `OWNER_STOP.md` reordered: nothing is merged before `make verify-integration` has run once on `feature/lean-precise` (`f081cec`). Deferred: `make verify-integration` on the runtime host (below). D-059. |

### Last fixes — closed 2026-11-30 (tag `lean-last-fixes`)

Every row R18–R22 is DONE or DONE-DEFERRED-INTEGRATION. The second
readers' fixes were not reviewed again. Deferred to the runtime host,
inside `make verify-integration`, run on a checkout of `feature/lean-precise`
before the merge (OWNER_STOP step 3):

- `env REQUIRE_POSTGRES=1 uv run --no-sync pytest -q` — now also R18's
  checkpoints with the real package (the `orchestration` extra synced; a
  missing package is an error there, not a skip) and R20's lost-claim tests,
  on the spine's pgvector image
- `./scripts/r12_queue_scenarios.sh` — the six queue scenarios on a
  throwaway `nats:2.12`, R20's stalled holder included (green here on
  nats-server 2.12.15 built from source)
- `./scripts/lite_smoke.sh` / `./scripts/observability_smoke.sh` — with
  `AGENT_PIDS_LIMIT` / `AGENT_MEM_LIMIT` set (shell or `deploy/.env`), their
  agent starts with the limit overrides (R19)

What only the owner can do is in [OWNER_STOP.md](OWNER_STOP.md).

## Code-quality round (Q0–Q16)

Opened 2026-11-30 on `feature/code-quality`, branched from the head of
`feature/lean-precise` (`fb32d6a`); the last fixes stay closed. One goal: the
swarm writes better code and can prove it. Defaults change only for a defect
or a setting the model's maker documents; everything else ships switchable
and is decided by `make compare` on the owner's host. Every changed
behaviour has a switch that restores the previous one (`.env.example`,
LEDGER). Resume: re-paste the code-quality prompt; it continues from the
first row that is not `DONE` / `DONE-DEFERRED-INTEGRATION`.

| id | task | status | evidence / deferred command |
|---|---|---|---|
| Q0 | The scripted engine | DONE | `tests/fake_engine.py` plays a JSON script per invocation (writes, appends, deletions, renames, commit or not, printed output with aider- or Codex-shaped token lines, exit code) and logs each prompt; `tests/swarm_fixtures.py` gives a bare remote with a base commit on `integration`, the sandbox wired to the scripted engine, and a fake Forgejo 11 API. `tests/test_q0_scripted_engine.py`: the engine plays its script in order (both token shapes parsed by the sandbox's parsers); **a task from claim (real Postgres) to push** on the unchanged flow — branch on the remote with the engine's commit, row `done`, first-pass green, 1500 tokens metered, message acked, workdir removed; a red change repaired with the gate output in the prompt. 3 passed with `REQUIRE_POSTGRES=1`. D-060. |
| Q1 | Every documented agent setting reaches the containerised agents | DONE | `deploy/agent-settings.toml` lists 44 settings (models, target, engine, gate and repair, opt-in flags, delivery) with the code's defaults, plus the fixed container constants and the host-only variables; `scripts/agent_settings.py` generates the compose agent base (`${NAME:-<default>}`, inside the `agent-env` anchor), the Kubernetes ConfigMap (`envFrom` in all four Deployments) and the `.env.example` section. Defect fixes: the verifier follows the agent's endpoint and model name (it addressed `localhost` with a name Ollama does not list); the Kubernetes agents get `OPENAI_API_BASE` for their `openai/` model. **Ran here** (`docker compose config`, `tests/test_q1_agent_settings.py`, 17 tests): the generated files are current; nothing set → every agent (and `codex-engine`) carries each setting at the code's default and the agent's constants equal those with nothing in its environment; each setting set → on every agent service; a variable read by `agent/*.py` in none of the lists fails; the ConfigMap is today's Kubernetes values and no fixed env entry shadows it; with defaults a verifier call from the compose agent's environment goes to `http://ollama:11434/v1` for `maxwell1500/ornith-9b:Q4_K_M`, the tag `make models` pulls. One test changed with the verifier default (D-061 (c)). `make ci-local` 620 passed, 8 skipped. D-061. |
| Q2 | aider gets the guidance and the model's documented settings | DONE | aider gets `--read` (absolute paths) for the five guidance files and the target's own `AGENTS.md` when its base has one, within 32 KiB; an Ornith model or editor model gets `--model-settings-file` with temperature 0.6, top_p 0.95, top_k 20 and `reasoning_tag: think`, edit formats as aider chooses them today; Codex gets the same files as an untracked, excluded `AGENTS.override.md` (its own lookup, read in `codex-rs` at `rust-v0.167.0`); Codex has no sampling setting (recorded). **Ran here** (`tests/test_q2_guidance_and_sampling.py`, 21 tests): **aider 0.86.2's own `--verbose`** in a scratch clone with an empty home lists the five files under `read:` and, for each of the five documented Ornith names, `use_temperature: 0.6`, `reasoning_tag: "think"`, `top_p 0.95`, edit formats whole / editor-whole; with the settings switched off it shows aider's fallback (`use_temperature: true`, `reasoning_tag: null`); aider's model with the file differs from today's only in the three documented fields; **at the HTTP boundary** (aider's `send_completion` against a recording server) the request body carries temperature 0.6, top_p 0.95, top_k 20 on Ollama (`/api/generate` options) and on an OpenAI-compatible server (`/v1/chat/completions`); with both switches off the argv is today's byte for byte; `gpt-oss:20b` gets no file; the bound holds. `make ci-local` 639 passed, 8 skipped. D-062. |
| Q3 | Work is committed; a run that changes nothing is not a success | DONE | After each engine run whatever it left uncommitted is committed (one commit, the bot's identity, the first title line; the gate's caches excluded); a tree equal to the base is red without a check, a repair cycle, and after the cap `failed` with `no change produced` (an `EscalationHandoff` where escalation applies); a branch equal to its base is never pushed (also checked right before the push, and in the escalation lane). `tasks.changed_files` / `changed_lines` (migration 014); a failed run's metrics are recorded too, under the claim guard. **Ran here** with the scripted engine, real Postgres and a bare remote (`tests/test_q3_commit_and_no_change.py`, 9 tests): an engine that edits without committing → committed as the bot and pushed, `changed_files` 2 / `changed_lines` 7; one that does nothing → never pushed, `failed` with the reason, `first_pass_green` false, every run a repair cycle, the repair prompt says the engine changed nothing; rewriting a file with its own content → no change; a no-change run repaired → done; one that commits itself → its commit alone; `SWARM_COMMIT_WORK=0` + `ALLOW_EMPTY_CHANGE=1` → today's flow (the branch equals its base); the lane counts its change. `make ci-local` 648 passed, 8 skipped. D-063. |
| Q4 | The branch becomes a pull request | DONE-DEFERRED-INTEGRATION | `agent/pull_requests.py`, used by the worker and the escalation lane after the push: reuses an open pull request for the head (`GET /pulls/{base}/{head}`) or creates one into `FORGEJO_BASE_BRANCH` (default `integration`) with the task id, source issue, gate summary, repair cycles and change size; arms merge-when-checks-succeed only for `integration` with a required status check, otherwise says why in the body; token in the header; three tries, then `pr-not-opened: <branch>`. `AgentEvent.pr_number`, `tasks.pr_number`. Fields from Forgejo's swagger client (pyforgejo 2.0.7). Found and fixed: the clone used the default branch (now the base) and a redelivered task's push was rejected (now replaces its own branch). **Ran here** (fake Forgejo, scripted engine, real Postgres; `tests/test_q4_pull_requests.py`, 10 tests): green task → one pull request into `integration`, armed, number on the row and the event, token only in the header; redelivery → reused, no second; source issue named; no required check / no protection → opened, not armed, said in the body; base `main` → never armed; API down → `failed` with `pr-not-opened: feature/<id>`, one triage issue; a transient error retried; `SWARM_AUTO_MERGE=0` → opened, not armed; `SWARM_OPEN_PR=0` → no API call, push only; the lane opens and arms its own. `make ci-local` 658 passed, 8 skipped. Deferred: `./scripts/lite_smoke.sh` (in `make verify-integration`, step `L1.5/R5 lite spine`) now asserts the pull request in Forgejo 11. D-064. |
| Q5 | Each repository declares its checks | DONE | `.swarm/checks.toml`, read from the base commit only (`agent/checks_profile.py`): fast checks with file globs (any language), types, full, tests (paths, run), protected paths, timeouts, toolchain; argv commands; fast → types → full → `verify_cmd`, a red stage returns with its own output; `tasks.gate_types_ms`; a missing tool or an invalid profile is red; the sealed gate reads the same file. No profile → the gate before, unchanged. mypy joins the `gate` (and `dev`) group (MIT, +3 MIT packages; Zone C exit 0). This repository's profile reproduces its gate plus mypy over 26 of 30 agent modules (`budget`, `escalation_worker`, `sandbox`, `sealed_gate_check` not yet). `make profile-init TARGET=<checkout>`; `conventions/checks-profile.md`. **Ran here** (`tests/test_q5_checks_profile.py`, 29 tests): a TypeScript fast glob runs on the changed `.ts` files only; a red types stage skips full and `verify_cmd`; the stages run in order; a profile edited or added in the working tree is ignored; no profile → `ruff check --force-exclude app.py`, `ruff check .`, `pytest -q` exactly, no new timing key; invalid profiles refused; a missing tool red; globs; the sealed gate's `types_ms`; `gate_types_ms` on the row through the worker; this repository's types command exits 0; `profile_init` on a Python fixture prints a profile the gate runs green (mypy stage included) and on a TypeScript fixture an eslint / typecheck / test / `node --test` profile. `make ci-local` 687 passed, 8 skipped. D-065. |
| Q6 | Existing tests and gate configuration are read-only to the agent | DONE | Before the gate, every protected file a run modified, deleted or renamed is restored from the base and the restore committed (a protected config file it added is removed): the base's test files (the profile's `tests.paths`, else the default globs), the profile, the CI workflow directories, `protected.paths`. The gate output and repair prompt name them; new test files are kept; only-restored edits are no change. `swarm-tests-change` (label or title marker) may change tests — never the profile or CI — and the pull request lists them. `tasks.protected_restored` → `swarm_protected_restored_total` on `/metrics`, a `make sla` line. The task message carries the rule; `AGENTS.md` rule 8. **Ran here** (scripted engine, real Postgres, bare remote, fake Forgejo; `tests/test_q6_protected_tests.py`, 11 tests): a deleted failing test → restored, red on the real failure, the repair prompt names `tests/test_app.py`, never pushed; a weakened assertion → restored; a new test file → kept; only a test edit → no change; with the label → kept and listed under "Existing tests changed"; the title marker likewise; the profile edited with the label → restored, an added CI workflow removed; `PROTECT_TESTS=0` → today's flow; rule 8; the gauge and the SLA line from real Postgres. `make ci-local` 698 passed, 8 skipped. D-066. |
| Q7 | A bug fix proves its test, and an impossible task can say so | DONE | Fail-to-pass: for a bug task (label `bug` or title `Bug:`) a green gate also needs the change's new test files, run with `tests.run` on a scratch worktree of the base plus only those files, to fail; a pass or no new test is red with the reason; other tasks are recorded (`tasks.new_tests_fail_on_base`). Blocked: the message tells the engine to write `SWARM_BLOCKED.md`; finding it, no gate, no repair, no push, `failed` with `blocked: <reason>` (the triage issue carries it), `tasks.blocked`, `swarm_blocked_total`; never handed off. `AGENTS.md` rule 7 in the new words (the R21 test's exact text changed with it, D-067 (e)). **Ran here** (scripted engine, real Postgres, bare remote, fake Forgejo; `tests/test_q7_fail_to_pass_and_blocked.py`, 9 tests): bug task whose new test passes on the base → red with the reason in the repair prompt; whose new test fails on the base and passes on the change → green, recorded true; no test added (label `bug`) → red; another task → recorded only; `REPRO_ENFORCE=0` → today's flow; blocked → one engine run, no gate, no push, `failed` with the full reason, one triage issue carrying it; never an `EscalationHandoff`; `BLOCKED_EXIT=0` → an ordinary file; the gauge; the R21 test passes on the new rule. `make ci-local` 707 passed, 8 skipped. D-067. |
| Q8 | The agent can build and test the target's stack | TODO | |
| Q9 | Task packs with held-out tests, mined from history | TODO | |
| Q10 | The runner measures resolution, repeats, and reports uncertainty | TODO | |
| Q11 | Reviewer catch rate | TODO | |
| Q12 | Two more engines to compare, sealed | TODO | |
| Q13 | One command for the baseline, one per comparison | TODO | |
| Q14 | Candidates in the flow | TODO | |
| Q15 | Lessons from outcomes | TODO | |
| Q16 | Close-out | TODO | |
