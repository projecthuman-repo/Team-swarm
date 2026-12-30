package kubernetes.admission_test

import data.kubernetes.admission

good := {
	"securityContext": {"runAsNonRoot": true},
	"containers": [{
		"name": "api",
		"image": "registry.acme.example/orders/api:4.2.0",
	}],
}

review(kind, namespace, object) := {"request": {
	"uid": "705ab4f5",
	"kind": {"kind": kind},
	"namespace": namespace,
	"object": object,
}}

pod(changes) := review("Pod", "orders", {"spec": object.union(good, changes)})

with_image(image) := pod({"containers": [object.union(good.containers[0], {"image": image})]})

test_a_good_pod_is_admitted if {
	admission.response == {
		"apiVersion": "admission.k8s.io/v1",
		"kind": "AdmissionReview",
		"response": {"uid": "705ab4f5", "allowed": true},
	} with input as pod({})
}

test_a_refusal_says_everything_at_once if {
	answer := admission.response.response with input as with_image("nginx")
	not answer.allowed
	answer.status.code == 403
	answer.status.message == concat("; ", [
		"api: images come from ghcr.io or registry.acme.example, not from docker.io",
		"api: nginx names no version",
	])
}

test_only_trusted_registries[image] if {
	some image, allowed in {
		"ghcr.io/acme/api:4": true,
		"docker.io/acme/api:4": false,
		"registry.acme.example.attacker.example/orders/api:4": false,
		"registry.acme.example:5000/orders/api:4": false,
	}
	admission.response.response.allowed == allowed with input as with_image(image)
}

test_an_image_names_its_version[image] if {
	some image, allowed in {
		"ghcr.io/acme/api": false,
		"ghcr.io/acme/api:latest": false,
		"ghcr.io/acme/api@sha256:9b1c6e0e": true,
	}
	admission.response.response.allowed == allowed with input as with_image(image)
}

test_what_makes_pods_is_looked_into[kind] if {
	bad := {"containers": [{"name": "api", "image": "ghcr.io/acme/api:4"}]}
	some kind, object in {
		"Deployment": {"spec": {"template": {"spec": bad}}},
		"CronJob": {"spec": {"jobTemplate": {"spec": {"template": {"spec": bad}}}}},
	}
	admission.deny == {"api: runAsNonRoot is not set, here or for the pod"} with input as review(kind, "orders", object)
}

test_init_containers_count_too if {
	request := pod({"initContainers": [{"name": "migrate", "image": "ghcr.io/acme/migrate"}]})
	admission.deny == {"migrate: ghcr.io/acme/migrate names no version"} with input as request
}

test_a_container_may_not_take_back_what_the_pod_says if {
	root := object.union(good.containers[0], {"securityContext": {"runAsNonRoot": false}})
	count(admission.deny) == 1 with input as pod({"containers": [root]})
}

test_a_system_namespace_chooses_its_images_but_not_root if {
	images := [{"name": "dns", "image": "registry.k8s.io/coredns/coredns"}]
	spec := {"securityContext": {"runAsNonRoot": true}, "containers": images}
	count(admission.deny) == 0 with input as review("Pod", "kube-system", {"spec": spec})
	count(admission.deny) == 1 with input as review("Pod", "kube-system", {"spec": {"containers": images}})
}
