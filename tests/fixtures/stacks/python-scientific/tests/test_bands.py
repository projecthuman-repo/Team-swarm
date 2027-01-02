import numpy as np
import pandas as pd
import pytest
from numpy.testing import assert_allclose

from spectrakit import Spectrum, band_power, dominant_frequency, welch
from spectrakit.backend import Host

from .conftest import RATE

BANDS = {"alpha": (8.0, 13.0), "beta": (13.0, 30.0)}


def test_the_power_of_a_wave_is_in_its_band(recording: Host) -> None:
    spectrum = welch(recording, rate=RATE, segment=500, backend="numpy")
    table = band_power(spectrum, BANDS, channels=["O1", "C3", "ref"])
    assert list(table.columns) == ["alpha", "beta"] and table.index.name == "channel"
    # a sine of amplitude a has the power a²/2, and the noise its share of the band
    noise = {name: 0.25 * (high - low) / (RATE / 2) for name, (low, high) in BANDS.items()}
    assert table.loc["O1", "alpha"] == pytest.approx(3.0**2 / 2 + noise["alpha"], rel=0.02)
    assert table.loc["C3", "beta"] == pytest.approx(2.0**2 / 2 + noise["beta"], rel=0.02)
    assert table.loc["ref"].to_numpy() == pytest.approx(list(noise.values()), rel=0.5)


def test_touching_bands_add_up() -> None:
    """Also where they touch between two bins."""
    spectrum = Spectrum(np.arange(6.0), np.array([[0.0, 1.0, 4.0, 2.0, 3.0, 0.0]]))
    parts = band_power(spectrum, {"low": (0.5, 2.3), "high": (2.3, 4.75), "both": (0.5, 4.75)})
    assert_allclose(parts["low"] + parts["high"], parts["both"], rtol=1e-12)


def test_a_table_for_one_channel() -> None:
    flat = Spectrum(np.arange(5.0), np.full(5, 2.0))
    expected = pd.DataFrame({"all": [8.0]}, index=pd.Index([0], name="channel"))
    pd.testing.assert_frame_equal(band_power(flat, {"all": (0.0, 4.0)}), expected)


@pytest.mark.parametrize("band", [(-1.0, 2.0), (2.0, 2.0), (3.0, 9.0)])
def test_a_band_outside_the_spectrum(band: tuple[float, float]) -> None:
    flat = Spectrum(np.arange(5.0), np.ones((1, 5)))
    with pytest.raises(ValueError, match="not within"):
        band_power(flat, {"x": band})


def test_the_peak_is_found_between_the_bins(recording: Host) -> None:
    spectrum = welch(recording, rate=RATE, backend="numpy")  # bins of almost 1 Hz
    assert_allclose(dominant_frequency(spectrum)[:2], [10.0, 22.3], atol=0.05)
