# Lane C (several repositories, GitHub, the self-test, extensions): its targets and what
# they need of the Makefile. Included at the Makefile's end; every line of 4.4 stands as
# it was. docs/loop/lane-c/CHARTER.md
.PHONY: lane-c-check repos remove-repo

lane-c-check: ## lane C: decide every row of docs/loop/lane-c/CHARTER.md from artifacts; last line LANE-C: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_c_check.sh

# --- C1: several repositories at once -------------------------------------------------
# The containers of the further ones, which scripts/repos_lib.sh writes
ifneq ($(wildcard deploy/.local/compose.repos.yaml),)
COMPOSE += -f deploy/.local/compose.repos.yaml
endif
# REPO= is a word of the command line; a variable of that name in somebody's shell is not
ifneq ($(origin REPO),command line)
unexport REPO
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
escalation: export FORGEJO_REPO = $(call repo-setting,FORGEJO_REPO)
escalation: export SWARM_REPO_KEY = $(call repo-setting,SWARM_REPO_KEY)
escalation: export AGENT_IMAGE = $(call repo-setting,AGENT_IMAGE)
# a task of `inject` names a repository where one was chosen; else it is the first one's
ifneq ($(filter command line,$(origin REPO))$(wildcard deploy/.local/used-repo),)
inject: export FORGEJO_REPO = $(call repo-setting,FORGEJO_REPO)
endif
