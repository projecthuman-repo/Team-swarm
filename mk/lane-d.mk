# PHC-fit round, lane D (docs/STACKS.md): toolchains, services beside the checks,
# the stack canon, the Forgejo version, the Kubernetes path.

.PHONY: lane-d-check
lane-d-check: ## PHC-fit round: decide every row of docs/loop/lane-d/CHARTER.md from artifacts; last line LANE-D: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_d_check.sh

# D2: the services beside the checks, when the active repository's profile names any
CHECK_SERVICES ?= $(shell ./scripts/dotenv_value.sh CHECK_SERVICES)
ifneq ($(strip $(CHECK_SERVICES)),)
export CHECK_SERVICES
COMPOSE += -f deploy/compose.services.yaml
endif

.PHONY: check-services
check-services: ## start (or refresh) the services beside the checks: CHECK_SERVICES=postgres,nats; DOWN=1 takes them away
	@./scripts/services.sh $(if $(DOWN),down,up)
