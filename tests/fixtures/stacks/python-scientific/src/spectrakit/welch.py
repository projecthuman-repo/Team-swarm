"""Welch's method: the averaged periodograms of overlapping, windowed segments."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy.signal import get_window

from spectrakit.backend import Host, choose


@dataclass(frozen=True)
class Spectrum:
    """One-sided power spectral density, in signal units squared per hertz."""

    frequencies: Host  # (n_frequencies,)
    density: Host  # (..., n_frequencies), one row a channel

    @property
    def resolution(self) -> float:
        return float(self.frequencies[1] - self.frequencies[0])


def welch(
    signal: npt.ArrayLike,
    *,
    rate: float,
    segment: int = 256,
    overlap: float = 0.5,
    window: str = "hann",
    backend: str = "auto",
) -> Spectrum:
    """The spectrum of each channel of `signal`, whose last axis is time.

    `segment` is the length of one segment in samples, `overlap` the part of it that the next
    one shares. The mean of every segment is taken out before it is windowed. Samples behind the
    last whole segment are not used.
    """
    data = np.asarray(signal, dtype=np.float64)
    if data.ndim == 0 or data.shape[-1] < segment:
        raise ValueError(f"a signal needs at least one segment of {segment} samples")
    if segment < 2 or not 0 <= overlap < 1:
        raise ValueError("segment is 2 or more, overlap from 0 to below 1")
    if not rate > 0:
        raise ValueError("rate is positive, in samples per second")

    engine = choose(backend)
    xp = engine.xp
    taper = get_window(window, segment)
    step = segment - int(segment * overlap)
    starts = range(0, data.shape[-1] - segment + 1, step)

    x = engine.to_device(data)
    pieces = xp.stack([x[..., s : s + segment] for s in starts], axis=-2)
    pieces = pieces - xp.mean(pieces, axis=-1, keepdims=True)
    spectra = xp.fft.rfft(pieces * engine.to_device(taper), axis=-1)
    power = engine.to_host(xp.mean(xp.abs(spectra) ** 2, axis=-2))

    # one side stands for both, but for zero and, in an even segment, the Nyquist frequency
    sides = np.full(power.shape[-1], 2.0)
    sides[0] = 1.0
    if segment % 2 == 0:
        sides[-1] = 1.0
    density = power * sides / (rate * np.sum(taper**2))
    return Spectrum(np.fft.rfftfreq(segment, d=1.0 / rate), density)
