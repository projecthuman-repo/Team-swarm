# PHC-fit round, lane D (docs/STACKS.md): toolchains, services beside the checks,
# the stack canon, the Forgejo version, the Kubernetes path.

.PHONY: lane-d-check
lane-d-check: ## PHC-fit round: decide every row of docs/loop/lane-d/CHARTER.md from artifacts; last line LANE-D: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_d_check.sh
