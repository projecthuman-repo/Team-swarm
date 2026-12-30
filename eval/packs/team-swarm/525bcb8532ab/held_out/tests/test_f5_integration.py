"""Finish loop F5: defects `make verify-integration` found on a real runtime."""

import importlib.util
import io
import os
import subprocess
import tarfile

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def script(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tar(files: dict[str, bytes], mode="w") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def runtime(tmp_path, store: str, saved: bytes = b"") -> str:
    """A runtime whose `inspect` says 1112 and whose `save` gives these layers."""
    (tmp_path / "saved").write_bytes(saved)
    exe = tmp_path / "rt"
    exe.write_text(
        f"#!/bin/sh\ncase $1 in info) echo '{store}' ;; image) echo 1112 ;; "
        f"save) cat '{tmp_path}/saved' ;; esac\n"
    )
    exe.chmod(0o755)
    return str(exe)


def test_image_size_is_the_layers_files_whatever_the_store(tmp_path):
    """Docker's containerd store adds the compressed layers to .Size."""
    size = script("image_bytes").size
    assert size(runtime(tmp_path, "[[Backing Filesystem extfs]]"), "x") == 1112
    saved = tar({
        "manifest.json": b"[]",
        "blobs/sha256/a": tar({"usr/bin/x": b"x" * 700}, "w:gz"),
        "blobs/sha256/b": tar({"app/y": b"y" * 50, "app/z": b"z" * 5}),
    })  # fmt: skip
    containerd = "[[driver-type io.containerd.snapshotter.v1]]"
    assert size(runtime(tmp_path, containerd, saved), "x") == 755


def test_a_layer_it_cannot_read_is_an_error_not_a_small_image(tmp_path):
    size = script("image_bytes").size
    containerd = "[[driver-type io.containerd.snapshotter.v1]]"
    saved = tar({"blobs/sha256/a": b"\x28\xb5\x2f\xfd...", "blobs/sha256/b": tar({"y": b"y"})})
    with pytest.raises(SystemExit):
        size(runtime(tmp_path, containerd, saved), "x")
    with pytest.raises(SystemExit):
        size(runtime(tmp_path, containerd, tar({"manifest.json": b"[]"})), "x")


def test_the_size_step_measures_with_it():
    text = open(os.path.join(ROOT, "scripts", "image_sizes.sh")).read()
    assert "scripts/image_bytes.py" in text and "'{{.Size}}'" not in text
    assert (
        subprocess.run(["bash", "-n", os.path.join(ROOT, "scripts", "image_sizes.sh")]).returncode
        == 0
    )
