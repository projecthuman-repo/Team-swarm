import sys

import array_api_strict
import numpy as np
import pytest
from numpy.testing import assert_allclose

from spectrakit import Backend, BackendUnavailable, choose, welch
from spectrakit.backend import BACKENDS, Host

from .conftest import RATE


@pytest.fixture
def no_gpu_library(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("jax", "cupy", "torch"):
        monkeypatch.setitem(sys.modules, name, None)  # what an import then says: ImportError


@pytest.mark.usefixtures("no_gpu_library")
def test_without_a_gpu_library_the_cpu_computes(recording: Host) -> None:
    assert choose().name == "numpy"
    assert welch(recording, rate=RATE).density.shape == (3, 129)


@pytest.mark.usefixtures("no_gpu_library")
@pytest.mark.parametrize("name", ["jax", "cupy", "torch"])
def test_a_library_asked_for_by_name_is_not_replaced(name: str) -> None:
    with pytest.raises(BackendUnavailable, match="not installed"):
        choose(name)


def test_an_unknown_backend() -> None:
    with pytest.raises(ValueError, match="mlx"):
        choose("mlx")


def test_the_arithmetic_holds_on_another_device(
    recording: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The array API standard and nothing beside it, on a device whose arrays NumPy cannot read:
    what a GPU library asks for, without a GPU."""
    xp = array_api_strict
    there, here = xp.Device("device1"), xp.Device("CPU_DEVICE")
    strict = Backend(
        "strict",
        xp,
        lambda a: xp.asarray(a, device=there),
        lambda a: np.asarray(a.to_device(here), dtype=np.float64),
    )
    monkeypatch.setitem(BACKENDS, "strict", lambda: strict)
    ours = welch(recording, rate=RATE, backend="strict")
    assert_allclose(ours.density, welch(recording, rate=RATE, backend="numpy").density)


@pytest.mark.gpu
@pytest.mark.parametrize("name", ["jax", "cupy", "torch"])
def test_a_gpu_computes_what_the_cpu_does(name: str, recording: Host) -> None:
    pytest.importorskip(name)
    try:
        choose(name)
    except BackendUnavailable as why:
        pytest.skip(str(why))
    ours = welch(recording, rate=RATE, backend=name)
    cpu = welch(recording, rate=RATE, backend="numpy")
    assert_allclose(ours.density, cpu.density, rtol=1e-9, atol=1e-12 * float(cpu.density.max()))
