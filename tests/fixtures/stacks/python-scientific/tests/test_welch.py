import numpy as np
import pytest
from numpy.testing import assert_allclose
from scipy import signal

from spectrakit import welch
from spectrakit.backend import Host

from .conftest import RATE


@pytest.mark.parametrize("segment", [255, 256])  # without and with a Nyquist frequency
@pytest.mark.parametrize("window", ["hann", "blackman", "boxcar"])
def test_it_is_what_scipy_computes(recording: Host, segment: int, window: str) -> None:
    ours = welch(recording, rate=RATE, segment=segment, window=window, backend="numpy")
    f, theirs = signal.welch(
        recording, fs=RATE, window=window, nperseg=segment, noverlap=segment // 2
    )
    assert_allclose(ours.frequencies, f, rtol=1e-12)
    # the taken-out mean leaves rounding noise where the truth is zero
    assert_allclose(ours.density, theirs, rtol=1e-9, atol=1e-12 * float(np.max(theirs)))


def test_the_density_integrates_to_the_variance() -> None:
    """Parseval, for white noise of a known variance; 2 % is five standard errors."""
    noise = np.random.default_rng(7).normal(scale=1.5, size=200_000)
    spectrum = welch(noise, rate=RATE, segment=512, backend="numpy")
    assert spectrum.density.sum() * spectrum.resolution == pytest.approx(1.5**2, rel=0.02)


def test_the_rate_scales_frequencies_and_density(recording: Host) -> None:
    slow = welch(recording, rate=100.0, backend="numpy")
    fast = welch(recording, rate=200.0, backend="numpy")
    assert_allclose(fast.frequencies, 2 * slow.frequencies)
    assert_allclose(fast.density, slow.density / 2)


def test_every_leading_axis_is_a_channel(recording: Host) -> None:
    batch = np.stack([recording, 2 * recording])
    both = welch(batch, rate=RATE, backend="numpy").density
    assert both.shape == (2, 3, 129)
    assert_allclose(both[1], 4 * both[0])


@pytest.mark.parametrize(
    ("samples", "options", "why"),
    [
        (100, {}, "at least one segment"),
        (300, {"overlap": 1.0}, "overlap"),
        (300, {"rate": 0.0}, "rate"),
    ],
)
def test_what_has_no_spectrum(samples: int, options: dict[str, float], why: str) -> None:
    with pytest.raises(ValueError, match=why):
        welch(np.zeros(samples), backend="numpy", **{"rate": RATE, **options})  # type: ignore[arg-type]
