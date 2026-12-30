import numpy as np
import pytest

from spectrakit.backend import Host

RATE = 250.0


@pytest.fixture
def recording() -> Host:
    """Three channels of eight seconds: a 10 Hz wave, a 22.3 Hz wave, and noise alone."""
    rng = np.random.default_rng(20250417)
    t = np.arange(2000) / RATE
    waves = np.stack(
        [3.0 * np.sin(2 * np.pi * 10.0 * t), 2.0 * np.cos(2 * np.pi * 22.3 * t), np.zeros_like(t)]
    )
    return np.asarray(waves + rng.normal(scale=0.5, size=waves.shape), dtype=np.float64)
