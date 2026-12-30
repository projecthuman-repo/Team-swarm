"""Power spectra of many-channel recordings, on the CPU or on a GPU."""

from spectrakit.backend import Backend, BackendUnavailable, choose
from spectrakit.bands import band_power, dominant_frequency
from spectrakit.welch import Spectrum, welch

__all__ = [
    "Backend",
    "BackendUnavailable",
    "Spectrum",
    "band_power",
    "choose",
    "dominant_frequency",
    "welch",
]
