# PHC-fit round, lane D (docs/STACKS.md): toolchains, services beside the checks,
# the stack canon, the Forgejo version, the Kubernetes path.

.PHONY: lane-d-check
lane-d-check: ## PHC-fit round: decide every row of docs/loop/lane-d/CHARTER.md from artifacts; last line LANE-D: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_d_check.sh

# D1: what `make profile-init` proposes, as for add-repo; 0 = the proposal of before
PROFILE_STACK ?= $(shell ./scripts/dotenv_value.sh PROFILE_STACK)
ifneq ($(strip $(PROFILE_STACK)),)
profile-init: export PROFILE_STACK := $(PROFILE_STACK)
endif

# D2: the services beside the checks, when the active repository's profile names any
CHECK_SERVICES ?= $(shell ./scripts/dotenv_value.sh CHECK_SERVICES)
ifneq ($(strip $(CHECK_SERVICES)),)
export CHECK_SERVICES
COMPOSE += -f deploy/compose.services.yaml
# with several repositories the first one's containers get the sockets of its own profile
# (scripts/services_lib.sh); not where a shell chose other services by hand
comma := ,
ifeq ($(sort $(subst $(comma), ,$(CHECK_SERVICES))),$(shell sed -n '1{s/^\# for: //;s/,/ /g;p;}' $(OWN_STATE)/compose.first.yaml 2> /dev/null))
COMPOSE += -f deploy/.local/compose.first.yaml
endif
endif

.PHONY: check-services
check-services: ## start (or refresh) the services beside the checks: CHECK_SERVICES=postgres,nats; DOWN=1 takes them away
	@./scripts/services.sh $(if $(DOWN),down,up)

# D5: the local Forgejo is the current LTS; FORGEJO_SERIES=11 is the one of before
FORGEJO_SERIES ?= $(shell ./scripts/dotenv_value.sh FORGEJO_SERIES)
ifneq ($(filter-out 15,$(FORGEJO_SERIES)),)
ifeq ($(wildcard deploy/forgejo/series-$(strip $(FORGEJO_SERIES)).yaml),)
$(error FORGEJO_SERIES=$(FORGEJO_SERIES): there is no deploy/forgejo/series-$(strip $(FORGEJO_SERIES)).yaml; 15 or 11 (deploy/.env, or the shell))
endif
COMPOSE += -f deploy/forgejo/series-$(strip $(FORGEJO_SERIES)).yaml
endif

# D6: the Kubernetes path (deploy/k8s), on a node in a container of this machine
.PHONY: k8s-node k8s-task
k8s-node: ## a Kubernetes node in a container (needs the images of make start); DOWN=1 takes it away
	@./scripts/k8s_node.sh $(if $(DOWN),down,up)

k8s-task: ## one task through a cluster made for it, to a pushed branch, with a scripted model; KEEP=1 leaves the cluster
	@./scripts/k8s_task.sh
