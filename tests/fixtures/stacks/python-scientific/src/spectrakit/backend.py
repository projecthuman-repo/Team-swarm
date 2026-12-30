"""Which library does the arithmetic: NumPy on the CPU; JAX, CuPy or PyTorch on a GPU.

The GPU libraries are imported only here and only when asked for, so that the package works
without them. Each backend is a namespace of the array API standard with the two ways across:
an array to the device, and back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import array_api_compat.numpy
import numpy as np
import numpy.typing as npt

Host = npt.NDArray[np.float64]


class BackendUnavailable(RuntimeError):
    """The library is not installed, or it finds no device."""


@dataclass(frozen=True)
class Backend:
    name: str
    xp: Any  # the array namespace
    to_device: Callable[[Host], Any]
    to_host: Callable[[Any], Host]


def _numpy() -> Backend:
    return Backend("numpy", array_api_compat.numpy, np.asarray, np.asarray)


def _jax() -> Backend:
    try:
        import jax
        import jax.numpy as xp
    except ImportError as err:
        raise BackendUnavailable("JAX is not installed") from err
    try:
        device = jax.devices("gpu")[0]
    except RuntimeError as err:
        raise BackendUnavailable("JAX finds no CUDA device") from err
    jax.config.update("jax_enable_x64", True)
    return Backend("jax", xp, lambda a: jax.device_put(a, device), np.asarray)


def _cupy() -> Backend:
    try:
        import array_api_compat.cupy as xp
        import cupy
    except ImportError as err:
        raise BackendUnavailable("CuPy is not installed") from err
    if not cupy.is_available():
        raise BackendUnavailable("CuPy finds no CUDA device")
    return Backend("cupy", xp, cupy.asarray, cupy.asnumpy)


def _torch() -> Backend:
    try:
        import array_api_compat.torch as xp
        import torch
    except ImportError as err:
        raise BackendUnavailable("PyTorch is not installed") from err
    if not torch.cuda.is_available():
        raise BackendUnavailable("PyTorch finds no CUDA device")
    return Backend(
        "torch",
        xp,
        lambda a: torch.as_tensor(a, device="cuda"),
        lambda a: np.asarray(a.cpu().numpy()),
    )


BACKENDS: dict[str, Callable[[], Backend]] = {
    "jax": _jax,
    "cupy": _cupy,
    "torch": _torch,
    "numpy": _numpy,
}


def choose(name: str = "auto") -> Backend:
    """The backend of that name, or the first one that works here: a GPU before the CPU."""
    if name != "auto":
        if name not in BACKENDS:
            raise ValueError(f"no backend {name!r}: one of auto, {', '.join(BACKENDS)}")
        return BACKENDS[name]()
    for load in BACKENDS.values():
        try:
            return load()
        except BackendUnavailable:
            continue
    raise AssertionError("NumPy is always there")
