package swarm

default allow := false

allow if input.role == "admin"
