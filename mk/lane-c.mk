# Lane C (several repositories, GitHub, the self-test, extensions): its targets and what
# they need of the Makefile. Included at the Makefile's end; every line of 4.4 stands as
# it was. docs/loop/lane-c/CHARTER.md
.PHONY: lane-c-check

lane-c-check: ## lane C: decide every row of docs/loop/lane-c/CHARTER.md from artifacts; last line LANE-C: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_c_check.sh
