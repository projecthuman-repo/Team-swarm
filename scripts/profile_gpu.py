"""Which locked Python packages a target image can do without, because they are of use on a
GPU only (PHC-fit round, lane D, D1; scripts/profile_stack.py).

4.4 installed all of a lockfile, and a repository was green so. jax, TensorFlow and XGBoost look
for their GPU libraries when they start and compute without them: those are left out, all of them
or none. None where the lockfile has another library for a GPU, which may need them and not say
so (CuPy does), where something else wants one, where the project itself asks for one or names
it, or where the repository has a second Python lockfile, which the same list would serve. No
rule here asks whether a project can do without a library that it wants: six were each shown one
that cannot (LD-007)."""

from __future__ import annotations

import fnmatch
import os
import re

# what these three bring; nvidia-ml-py only asks a driver that may be missing
WITHOUT = ("jax", "jaxlib", "tensorflow", "xgboost")
BROUGHT = ("nvidia-*", "jax-cuda*", "jaxlib-cuda*")
NOT_GPU = ("nvidia-ml-py",)
# others for a GPU; some of them compute on a processor too
GPU = ("cupy*", "cuda-*", "cudf*", "cuml*", "cugraph*", "pylibcudf*", "rmm-cu*", "dask-cudf*",
       "tensorrt*", "flash-attn", "nvmath-*", "triton", "vllm", "bitsandbytes", "deepspeed",
       "onnxruntime-gpu", "faiss-gpu*")  # fmt: skip
TORCH = ("torch", "torchvision", "torchaudio")  # with nvidia-* beside them they are CUDA builds
SKIPPED = {".git", ".swarm", "node_modules", ".venv", "venv", "__pycache__"}
READ = (".py", ".pyi", ".toml", ".cfg", ".ini", ".sh")
# what they bring, as a module or as a package; not the driver's own tools
NAMED = re.compile(r"\bnvidia(?!-smi|-ml-py|\.com)|\bjax(lib)?[-_](cuda|plugins)")


def like(name: str, globs: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(name, g) for g in globs)


def found(names: dict[str, str], plain: bool = False) -> set[str]:
    """Those packages (name -> version) that are made for a GPU. `plain`: a requirements file,
    which does not list what torch brings; PyPI's build for Linux is one for a GPU."""
    out = {n for n in names if like(n, BROUGHT + GPU) and n not in NOT_GPU}
    cuda = plain or any(n.startswith("nvidia-") for n in out)
    return out | {n for n in TORCH if n in names and cuda and "+cpu" not in names[n]
                  or re.search(r"\+(cu|rocm)\d", names.get(n, ""))}  # fmt: skip


def named(root: str) -> bool:
    """Does a file of the project name a library that jax and the like bring for a GPU?"""
    for here, folders, files in os.walk(root):
        folders[:] = [f for f in folders if f not in SKIPPED]
        for path in (os.path.join(here, f) for f in files if f.endswith(READ)):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if NAMED.search(f.read()):
                        return True
            except OSError:
                continue
    return False


def _names(part: object) -> set[str]:
    """Every package that this part of a uv.lock wants: `{ name = "…" }`, however deep."""
    if isinstance(part, list):
        return {n for x in part for n in _names(x)}
    if not isinstance(part, dict):
        return set()
    own = {part["name"]} if isinstance(part.get("name"), str) else set[str]()
    return own | {n for x in part.values() for n in _names(x)}


def spare(lock: dict) -> tuple[set[str], set[str]]:
    """Of a uv.lock's packages for a GPU: (those nobody else needs, those to install)."""
    packages = [p for p in lock.get("package") or [] if isinstance(p, dict) and "name" in p]
    versions: dict[str, str] = {}
    for p in packages:  # a name can be locked twice, for the processor and for CUDA
        versions[p["name"]] = f"{versions.get(p['name'], '')} {p.get('version', '')}"
    gpu = found(versions)
    brought = {n for n in gpu if like(n, BROUGHT)}
    wanted = _names(lock.get("manifest"))  # the groups of a root that is no package
    for p in packages:
        if p["name"] not in {*WITHOUT, *brought}:  # the project's own packages are in there too
            wanted |= _names([v for k, v in p.items() if k != "name"])
    if gpu != brought or brought & wanted:
        return set(), gpu
    return brought, set()
