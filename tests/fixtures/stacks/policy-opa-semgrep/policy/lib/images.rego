# METADATA
# title: Image references
# description: What a container runtime makes of `nginx`, `ghcr.io/acme/api:1.4@sha256:…` and the like.
package lib.images

default_registry := "docker.io"

# parse takes a reference apart: registry, repository, tag and digest. The last two are ""
# where the reference has none; the caller decides whether that is "latest" or an error.
parse(reference) := {
	"registry": registry(name),
	"repository": repository(name),
	"tag": tag,
	"digest": digest,
} if {
	[rest, digest] := cut(reference, "@")
	tag := tag_of(rest)
	name := trim_suffix(rest, concat("", [":", tag]))
}

# The first part is a registry only when it looks like a host: `acme/api` is on Docker Hub,
# `localhost/api`, `acme.dev/api` and `acme:5000/api` are not.
registry(name) := host if {
	host := host_of(name)
} else := default_registry

repository(name) := trim_prefix(name, concat("", [host_of(name), "/"])) if {
	host_of(name)
} else := concat("/", ["library", name]) if {
	not contains(name, "/")
} else := name

host_of(name) := first if {
	contains(name, "/")
	first := split(name, "/")[0]
	regex.match(`[.:]|^localhost$`, first)
}

# A colon before the last slash belongs to a port, not to a tag.
tag_of(rest) := tag if {
	parts := split(rest, "/")
	[_, tag] := cut(parts[count(parts) - 1], ":")
}

cut(text, separator) := [text, ""] if {
	not contains(text, separator)
} else := [before, after] if {
	at := indexof(text, separator)
	before := substring(text, 0, at)
	after := substring(text, at + count(separator), -1)
}
