# PHC-fit round, lane A (docs/loop/lane-a/CHARTER.md): models that fit the computer, a
# model server elsewhere, cloud machines, and the release that joins the lanes.

.PHONY: lane-a-check release-check
lane-a-check: ## PHC-fit round: decide every row of docs/loop/lane-a/ from artifacts; last line LANE-A: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_a_check.sh

release-check: ## every lane's check, make product-check and make finish-check; last line RELEASE-CHECK: READY | OPEN <n>
	@./scripts/release_check.sh
