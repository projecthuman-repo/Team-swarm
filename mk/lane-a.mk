# PHC-fit round, lane A (docs/loop/lane-a/CHARTER.md): models that fit the computer, a
# model server elsewhere, cloud machines, and the release that joins the lanes.

.PHONY: lane-a-check release-check
lane-a-check: ## PHC-fit round: decide every row of docs/loop/lane-a/ from artifacts; last line LANE-A: READY | OWNER <n> | OPEN <n>
	@./scripts/lane_a_check.sh

# --- A1: models that fit the computer (docs/MODELS.md) ---------------------------------------
# the names of what was typed; the values go by the environment, whatever is in them
typed-of = $(foreach v,$(1),$(if $(filter command,$(firstword $(origin $(v)))),$(v)))
.PHONY: model-add model-use model-qualify
model-add: ## a model the swarm does not know: TAG=<a tag of the model server, or a GGUF file> [NAME=]; refused when it does not fit here
	@TYPED='$(call typed-of,TAG NAME)' ./scripts/models.sh add

model-use: ## NAME=<name in make models> is this machine's choice [ROLE=architect|editor|review]
	@TYPED='$(call typed-of,NAME ROLE)' ./scripts/models.sh use

model-qualify: ## the ten small tasks once on NAME=, beside the same on the model in use [TASKS=<the first n>]
	@TYPED='$(call typed-of,NAME TASKS)' ./scripts/models.sh qualify

# --- A3: machines in the cloud for bigger models (docs/CLOUD.md) --------------------------------
# up, status and down are its words here, and nothing else (FOR_CLOUD, in the Makefile)
.PHONY: cloud-model
cloud-model: ## a machine for a model this one cannot hold, within limits you set: up MODEL= CLOUD=machine|codespace|<yours>, status, down
	@MODEL_TYPED="$$MODEL" ./scripts/cloud_model.sh $(filter-out cloud-model,$(MAKECMDGOALS))
ifneq ($(FOR_CLOUD),)
ifneq ($(filter-out cloud-model up status down,$(MAKECMDGOALS)),)
$(error make cloud-model up, status or down, and nothing else on that line)
endif
.PHONY: up status down
up status down: cloud-model
	@:
endif

release-check: ## every lane's check, make product-check and make finish-check; last line RELEASE-CHECK: READY | OPEN <n>
	@./scripts/release_check.sh
