#!/usr/bin/env python3
"""An image's size in bytes: the files in its layers, uncompressed — what the
size targets of scripts/image_sizes.sh are set in.

    image_bytes.py <runtime> <image>

Docker's classic store reports that as `image inspect` .Size; Podman adds the
tar headers, about two per cent.
Docker's containerd image store (the default for new installations
since Docker 29) reports the compressed layers plus their unpacked copy
instead, about a third more for the same image; there the layers are read.
"""

import io
import subprocess
import sys
import tarfile

CONTAINERD = "io.containerd.snapshotter.v1"


def out(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def layer_files(blob: bytes) -> int:
    """The bytes of the files in one layer (gzip or plain tar); 0 if it is none."""
    if blob.startswith(b"\x28\xb5\x2f\xfd"):  # not guessed at, and not left out
        raise SystemExit("image_bytes: a zstd layer; this Python cannot read it")
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:*") as layer:
            return sum(m.size for m in layer if m.isreg())
    except tarfile.ReadError:
        if blob.lstrip()[:1] in (b"{", b"["):
            return 0  # a manifest or a configuration
        raise SystemExit("image_bytes: a layer that is no tar archive") from None


def size(runtime: str, image: str) -> int:
    store = subprocess.run([runtime, "info", "--format", "{{.DriverStatus}}"],
                           capture_output=True, text=True).stdout  # fmt: skip
    if CONTAINERD not in store:
        return int(out(runtime, "image", "inspect", "--format", "{{.Size}}", image))
    total = 0
    with subprocess.Popen([runtime, "save", image], stdout=subprocess.PIPE) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as saved:
            for member in saved:
                if member.isreg():
                    total += layer_files(saved.extractfile(member).read())
    if proc.returncode or not total:
        raise SystemExit(f"image_bytes: could not read the layers of {image}")
    return total


if __name__ == "__main__":
    print(size(*sys.argv[1:3]))
