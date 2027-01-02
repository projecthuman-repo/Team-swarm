# Lane G (the codespace: real key, real login, a plain Linux machine). Included at the
# Makefile's end. docs/loop/lane-g/CHARTER.md
.PHONY: lane-g-check

lane-g-check: ## lane G: decide every row of docs/loop/lane-g/CHARTER.md from artifacts; last line LANE-G: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_g_check.sh
