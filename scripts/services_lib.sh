#!/usr/bin/env bash
# The services beside the checks, for scripts/add_repo.sh (PHC-fit round, lane D, D2).
# Sourced after scripts/product_lib.sh, not run. Works with bash 3.2.
BESIDE=() # what gives a gate's container the sockets of CHECK_SERVICES

services_of() { # $1 = checkout: its profile's services run, and are this repository's
  CHECK_SERVICES="$(./scripts/services.sh of "$1")" || die "the profile's [services] cannot be read"
  export CHECK_SERVICES
  ./scripts/services.sh up || die "the services the profile names do not run"
  local name
  BESIDE=()
  for name in $(tr ',' ' ' <<< "$CHECK_SERVICES"); do
    BESIDE+=(-v "deploy_check-$name:/run/services/$name:ro")
  done
}
keep_services() { # with the active repository; a machine that never had any gets no line
  if [ -n "$CHECK_SERVICES" ] || in_env_file CHECK_SERVICES; then
    put_setting CHECK_SERVICES "$CHECK_SERVICES"
  fi
}
