#!/usr/bin/env python3
"""Compare two images file by file (finish loop F3): path, type, mode, owner,
link and content — not the timestamps.

    finish_image_diff.py <runtime> <old image> <new image> [<FETCH_CA file>]

Files a build writes differently every time (package-manager logs and caches)
are left out, by name. The certificate files scripts/finish_proofs.sh gives the
old build's base images are left out of the old image only: in the new one they
would be a leak, and count as a difference. The image's configuration
(environment, command, user) is compared too.
"""

import hashlib
import re
import subprocess
import sys
import tarfile

IGNORED = re.compile(
    r"^(var/log/|var/cache/ldconfig/aux-cache$|etc/(hostname|hosts|resolv\.conf)$|\.dockerenv$"
    r"|(dev|proc|sys)(/|$))"
)
SYSTEM_CA = "etc/ssl/certs/ca-certificates.crt"
GIVEN_TO_THE_OLD = re.compile(r"^etc/(uv(/|$)|fetch_ca\.pem$)|^usr/local/etc/npmrc$")


# `codex --version` at build time leaves a directory with a random name
RANDOM = re.compile(r"(root/\.codex/tmp/arg0-linux/codex-arg0)\w{6}(?=/|$)")


def files(runtime: str, image: str) -> dict[str, tuple]:
    name = subprocess.run([runtime, "create", image, "x"], check=True, capture_output=True,
                          text=True).stdout.strip()  # fmt: skip
    out = {}
    try:
        with subprocess.Popen([runtime, "export", name], stdout=subprocess.PIPE) as proc:
            with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                for m in tar:
                    path = RANDOM.sub(r"\1*", m.name.removeprefix("./").rstrip("/"))
                    if IGNORED.match(path):
                        continue
                    data = tar.extractfile(m).read() if m.isreg() else b""
                    if path.endswith(".pyc"):  # its header holds the source's timestamp
                        data = data[16:]
                    out[path] = (m.type, oct(m.mode), m.uid, m.gid, m.linkname,
                                 hashlib.sha256(data).hexdigest())  # fmt: skip
    finally:
        subprocess.run([runtime, "rm", name], check=True, capture_output=True)
    return out


def main() -> int:
    runtime, old, new = sys.argv[1:4]
    a, b = files(runtime, old), files(runtime, new)
    if len(sys.argv) > 4 and sys.argv[4]:
        a = {p: v for p, v in a.items() if not GIVEN_TO_THE_OLD.match(p)}
        with open(sys.argv[4], "rb") as f:
            given = hashlib.sha256(f.read()).hexdigest()
        leaks = [p for p, v in b.items() if v[-1] == given]
        if leaks:
            print(f"{new} holds the certificate bundle: {leaks}")
            return 1
        a.pop(SYSTEM_CA, None), b.pop(SYSTEM_CA, None)
    configs = [
        subprocess.run([runtime, "image", "inspect", "--format", "{{json .Config}}", i], check=True,
                       capture_output=True, text=True).stdout
        for i in (old, new)
    ]  # fmt: skip
    if configs[0] != configs[1]:
        print(f"{new}: configuration {configs[1]} was {configs[0]}")
        return 1
    differ = sorted(p for p in a.keys() | b.keys() if a.get(p) != b.get(p))
    for path in differ[:20]:
        print(f"  {path}: {a.get(path, 'absent')} -> {b.get(path, 'absent')}")
    print(f"{new}: {len(b)} entries, {len(differ)} differ from {old}")
    return 1 if differ or len(b) < 100 else 0


if __name__ == "__main__":
    sys.exit(main())
