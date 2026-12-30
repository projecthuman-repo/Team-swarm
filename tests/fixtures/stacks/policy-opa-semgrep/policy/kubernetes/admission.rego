# METADATA
# title: What a workload must look like to be admitted
# description: |
#   Asked by the ValidatingWebhookConfiguration `platform-policies` for pods and for what
#   makes pods. `input` is an AdmissionReview, `response` the one that goes back.
package kubernetes.admission

import data.kubernetes.registries
import data.lib.images

response := {
	"apiVersion": "admission.k8s.io/v1",
	"kind": "AdmissionReview",
	"response": object.union(
		{"uid": input.request.uid, "allowed": count(deny) == 0},
		status,
	),
}

status := {"status": {"code": 403, "message": concat("; ", sort(deny))}} if count(deny) > 0

status := {} if count(deny) == 0

pod := input.request.object.spec if input.request.kind.kind == "Pod"

pod := input.request.object.spec.template.spec if {
	input.request.kind.kind in {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job"}
}

pod := input.request.object.spec.jobTemplate.spec.template.spec if {
	input.request.kind.kind == "CronJob"
}

containers contains container if {
	some kind in ["containers", "initContainers", "ephemeralContainers"]
	some container in pod[kind]
}

# A system namespace runs what the distribution brings, from the registries it chose.
exempt if input.request.namespace in registries.exempt_namespaces

deny contains message if {
	not exempt
	some container in containers
	image := images.parse(container.image)
	not trusted(image)
	message := sprintf("%s: images come from %s, not from %s", [
		container.name,
		concat(" or ", sort(registries.trusted)),
		image.registry,
	])
}

deny contains message if {
	not exempt
	some container in containers
	image := images.parse(container.image)
	image.digest == ""
	image.tag in {"", "latest"}
	message := sprintf("%s: %s names no version", [container.name, container.image])
}

deny contains message if {
	some container in containers
	not runs_as_somebody(container)
	message := sprintf("%s: runAsNonRoot is not set, here or for the pod", [container.name])
}

trusted(image) if image.registry in registries.trusted

# The container's own word counts before the pod's.
runs_as_somebody(container) if {
	object.get(container, ["securityContext", "runAsNonRoot"], pod_runs_as_somebody)
}

default pod_runs_as_somebody := false

pod_runs_as_somebody := pod.securityContext.runAsNonRoot
