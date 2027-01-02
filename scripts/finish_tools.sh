#!/usr/bin/env bash
# syft (the license gate) and percli (the Perses dashboard's lint), from each
# project's own GitHub release, pinned and checksum-verified, into
# ~/.local/bin (finish loop F2). `make finish-up` runs it; an installed tool of
# the pinned version is left alone. percli's version is the pinned Perses'
# (deploy/compose.yaml). To raise one: its version here and the two SHA-256
# from the release's checksums.txt.
set -euo pipefail
BIN="${FINISH_BIN:-$HOME/.local/bin}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)
    arch=amd64
    syft_sha=8bf6b1b9f1cd0b9eaca595f8f4b45f5d2815850a5b0f78d31fac0023772d24e8
    percli_sha=7c38ace5ce665e22d7d4f823b8bc0c8e91f9bcef381f218d8c564e0fe62ba750 ;;
  Linux-aarch64)
    arch=arm64
    syft_sha=3d9c44f7ce58599d3bd81461dfec1db79d0df5590485376831b079896448b1e2
    percli_sha=bd777b183622e2eaeda6645748be47d65afb67eb91aa8d8d726a7c10efd8a1c5 ;;
  *) echo "finish-tools: no pinned release for $(uname -sm): install syft and percli yourself" >&2; exit 1 ;;
esac

install_tool() { # $1 = name, $2 = version, $3 = archive URL, $4 = its SHA-256
  # a here-string, not a pipe: grep -q would close the pipe on the tool (pipefail)
  if grep -qwF -- "$2" <<< "$("$BIN/$1" version 2>/dev/null)"; then
    echo "finish-tools: $1 $2 is installed"
    return
  fi
  curl -sSfL --retry 3 -o "$tmp/archive" "$3"
  echo "$4  $tmp/archive" | sha256sum -c --quiet -
  tar -xzf "$tmp/archive" -C "$tmp" "$1"
  mkdir -p "$BIN"
  install -m 0755 "$tmp/$1" "$BIN/$1"
  grep -qwF -- "$2" <<< "$("$BIN/$1" version)" || { echo "finish-tools: $1 does not report $2" >&2; exit 1; }
  echo "finish-tools: installed $1 $2"
}

github=https://github.com
install_tool syft 1.58.0 "$github/anchore/syft/releases/download/v1.58.0/syft_1.58.0_linux_$arch.tar.gz" "$syft_sha"
install_tool percli 0.55.1 "$github/perses/perses/releases/download/v0.55.1/perses_0.55.1_linux_$arch.tar.gz" "$percli_sha"

# the gates call them by name
for tool in syft percli; do
  [ "$(command -v "$tool")" = "$BIN/$tool" ] || {
    echo "finish-tools: $tool on PATH is not $BIN/$tool: put $BIN first on PATH" >&2
    exit 1
  }
done
