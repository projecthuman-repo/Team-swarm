# Lane C (several repositories, GitHub, the self-test, extensions): its targets and what
# they need of the Makefile. Included at the Makefile's end; every line of 4.4 stands as
# it was. docs/loop/lane-c/CHARTER.md
.PHONY: lane-c-check repos remove-repo publish github-issues selftest report conformance

lane-c-check: ## lane C: decide every row of docs/loop/lane-c/CHARTER.md from artifacts; last line LANE-C: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_c_check.sh

# --- C1: several repositories at once -------------------------------------------------
# Where deploy/.env does not count (SWARM_DOTENV_IGNORE: the suite, scripts/dotenv_value.sh),
# what `make start` and the others wrote beside it on this machine does not either
OWN_STATE := $(if $(filter $(CURDIR)/deploy/.env $(realpath deploy/.env),$(SWARM_DOTENV_IGNORE)),/dev/null,deploy/.local)
# The containers of the further ones, which scripts/repos_lib.sh writes
ifneq ($(wildcard $(OWN_STATE)/compose.repos.yaml),)
COMPOSE += -f deploy/.local/compose.repos.yaml
endif
# REPO=, BRANCH=, SETTLED=, REWRITTEN= and UNPUSHED= are words of the command line; variables of those
# names in somebody's shell are not. mk/lane-b.mk takes a typed REPO over with `override`
ifeq ($(filter command override,$(firstword $(origin REPO))),)
unexport REPO
endif
ifneq ($(origin BRANCH),command line)
unexport BRANCH
endif
ifneq ($(origin SETTLED),command line)
unexport SETTLED
endif
ifneq ($(origin REWRITTEN),command line)
unexport REWRITTEN
endif
ifneq ($(origin UNPUSHED),command line)
unexport UNPUSHED
endif

repos: ## the repositories the swarm serves and whether they start from green; CHECK=1 [REPO=<name>] runs their checks again
	@./scripts/repos.sh list

remove-repo: ## take NAME=<name> out: its worker, its local check, its queues; its data stays unless DATA=delete
	@./scripts/repos.sh remove

# What runs on this machine itself has to be told too: which are served, and whose the task
# or the lane is. REPO= is handed over by name, because $(shell) does not see what the
# command line set before make 4.4; one that is not served ends the command
repo-word = $(if $(filter command line,$(origin $(1))),$(1)='$($(1))')
repo-words = $(call repo-word,REPO) $(call repo-word,FORGEJO_REPO)
repo-says = $(or $(shell $(repo-words) ./scripts/repos.sh settings),$(error no such repository here))
repo-setting = $(patsubst $(1)=%,%,$(filter $(1)=%,$(repo-says)))
dlq dlq-replay: export SWARM_REPOS = $(shell $(repo-words) ./scripts/repos.sh map replay)
inject ingest: export SWARM_REPOS = $(shell $(repo-words) ./scripts/repos.sh map)
inject ingest dlq dlq-replay escalation: export FORGEJO_OWNER = $(call repo-setting,FORGEJO_OWNER)
escalation: export FORGEJO_REPO = $(call repo-setting,FORGEJO_REPO)
escalation: export SWARM_REPO_KEY = $(call repo-setting,SWARM_REPO_KEY)
escalation: export AGENT_IMAGE = $(call repo-setting,AGENT_IMAGE)
# a task of `inject` names a repository where one was chosen; else it is the first one's
ifneq ($(filter command line,$(origin REPO))$(wildcard deploy/.local/used-repo),)
inject: export FORGEJO_REPO = $(call repo-setting,FORGEJO_REPO)
endif
# a word of the command line goes before what is said above: both would be half of each
ifeq ($(MAKELEVEL) $(origin REPO) $(origin FORGEJO_REPO),0 command line command line)
$(error REPO=$(REPO) and FORGEJO_REPO=$(FORGEJO_REPO): give one of them)
endif
# The four agents, and what reads their queues or gives them tasks: for the first repository
.PHONY: first-given first-kept
swarm: first-given
codex-engine engines chat: first-kept
first-given:
	@./scripts/repos.sh first swarm
first-kept:
	@./scripts/repos.sh first '$(firstword $(filter codex-engine engines chat,$(MAKECMDGOALS)))'

# --- C2: GitHub, in -----------------------------------------------------------------------
# The target `sync` of the Makefile was `uv sync` before; which of its two halves is meant
# is decided in scripts/sync.sh. Without this file it is `uv sync` alone
SYNC_SOURCE = @./scripts/sync.sh
SYNC_GIVEN = $(findstring command line,$(origin GROUPS) $(origin EXTRAS))$(findstring environment,$(origin GROUPS) $(origin EXTRAS))
sync-words = $(foreach w,REPO BRANCH SETTLED REWRITTEN,$(w)= $(call repo-word,$(w)))
sync-skips = $(shell GIVEN="$(SYNC_GIVEN)" $(sync-words) ./scripts/sync.sh skip $(1))

# --- C3: GitHub, out ----------------------------------------------------------------------
publish: ## the merged work to the source's own home as the branch swarm/integration, and its pull request [REPO=<name>]
	@./scripts/publish.sh

# --- C4: issues and results on GitHub -----------------------------------------------------
# scripts/github_issues.sh writes the settings when it is turned on; without them every
# compose command is what it was
ifneq ($(wildcard $(OWN_STATE)/github.env),)
COMPOSE += -f deploy/compose.github.yaml
endif

github-issues: ## issues labelled swarm-ready in a repository's GitHub home become tasks, results go back: gh auth token | make github-issues; OFF=1 ends it
	@OFF='$(if $(filter command line,$(origin OFF)),$(OFF))' ./scripts/github_issues.sh on

# --- C5: proof from any machine -----------------------------------------------------------
selftest: ## does the swarm work on this machine: the guide's commands in a swarm of their own, beside one that runs (about half an hour; KEEP=1 leaves it, OFF=1 only takes away what was left)
	@./scripts/selftest.sh

report: ## one text file about this machine for whoever helps: doctor, versions, the model's speed, the last self-test; no secret
	@./scripts/report.sh

# --- C6: extending without lowering the bar -------------------------------------------------
typed = $(if $(filter command line,$(origin $(1))),$($(1)))
conformance: ## every registered piece against what its kind requires (docs/EXTENDING.md): conventions/extensions.d/ [KIND=] [NAME=]
	@uv run --no-sync python scripts/conformance.py --kind '$(call typed,KIND)' --name '$(call typed,NAME)'
