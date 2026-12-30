"""What is read off a spectrum: the power in named bands, and the strongest oscillation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd
from scipy.integrate import trapezoid

from spectrakit.backend import Host
from spectrakit.welch import Spectrum


def _integral(spectrum: Spectrum, low: float, high: float) -> Host:
    """The power from `low` to `high`. The density at an edge between two bins is interpolated,
    so that two bands that touch add up to the band of both."""
    f = spectrum.frequencies
    if not f[0] <= low < high <= f[-1]:
        raise ValueError(f"a band of {low} to {high} Hz is not within {f[0]} to {f[-1]} Hz")
    inside = f[(f > low) & (f < high)]
    grid = np.concatenate([[low], inside, [high]])
    rows = np.atleast_2d(spectrum.density)
    values = np.stack([np.interp(grid, f, row) for row in rows])
    return np.asarray(trapezoid(values, grid, axis=-1), dtype=np.float64)


def band_power(
    spectrum: Spectrum,
    bands: Mapping[str, tuple[float, float]],
    channels: Sequence[str] | None = None,
) -> pd.DataFrame:
    """A row for each channel, a column for each band, in signal units squared."""
    rows = np.atleast_2d(spectrum.density)
    if rows.ndim != 2:
        raise ValueError("band_power takes one recording: channels by frequencies")
    index = pd.Index(channels if channels is not None else range(rows.shape[0]), name="channel")
    if len(index) != rows.shape[0]:
        raise ValueError(f"{len(index)} names for {rows.shape[0]} channels")
    table = {name: _integral(spectrum, low, high) for name, (low, high) in bands.items()}
    return pd.DataFrame(table, index=index)


def dominant_frequency(spectrum: Spectrum) -> Host:
    """The frequency of each channel's highest peak, finer than the resolution: the top of the
    parabola through the logarithm of the peak and its two neighbours."""
    rows = np.atleast_2d(spectrum.density)
    if rows.shape[-1] < 3:
        raise ValueError("a peak needs three frequencies")
    peak = np.argmax(rows[:, 1:-1], axis=-1) + 1  # one with two neighbours
    at = np.arange(rows.shape[0])
    log = np.log(np.maximum(rows, np.finfo(np.float64).tiny))
    before, top, after = log[at, peak - 1], log[at, peak], log[at, peak + 1]
    bend = before - 2 * top + after
    flat = bend == 0
    shift = np.where(flat, 0.0, 0.5 * (before - after) / np.where(flat, 1.0, bend))
    return np.asarray(spectrum.frequencies[peak] + shift * spectrum.resolution, dtype=np.float64)
