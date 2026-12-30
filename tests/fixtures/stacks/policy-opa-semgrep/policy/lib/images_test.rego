package lib.images_test

import data.lib.images

digest := "sha256:9b1c6e0e3c1a4f7f8f1d5a0a6d0f7c2b8f3e5d4c9a7b6e1f2d3c4b5a69788776"

references := {
	"nginx": ["docker.io", "library/nginx", "", ""],
	"nginx:1.29": ["docker.io", "library/nginx", "1.29", ""],
	"acme/api:2": ["docker.io", "acme/api", "2", ""],
	"ghcr.io/acme/api:2": ["ghcr.io", "acme/api", "2", ""],
	"localhost/api": ["localhost", "api", "", ""],
	"registry:5000/api": ["registry:5000", "api", "", ""],
	"registry:5000/team/api:2": ["registry:5000", "team/api", "2", ""],
	concat("@", ["ghcr.io/acme/api:2", digest]): ["ghcr.io", "acme/api", "2", digest],
	concat("@", ["ghcr.io/acme/api", digest]): ["ghcr.io", "acme/api", "", digest],
}

test_parse[reference] if {
	some reference, [registry, repository, tag, digest] in references
	images.parse(reference) == {
		"registry": registry,
		"repository": repository,
		"tag": tag,
		"digest": digest,
	}
}
