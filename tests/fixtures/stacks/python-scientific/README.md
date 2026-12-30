# spectrakit

Power spectra of many-channel recordings (EEG, vibration, seismic): Welch's method, the power in
named frequency bands as a pandas table, and the strongest oscillation of each channel. The
arithmetic runs on NumPy, or on a GPU with PyTorch or CuPy.

```python
from spectrakit import band_power, welch

spectrum = welch(recording, rate=250.0, segment=512)  # the GPU, when there is one
band_power(spectrum, {"alpha": (8.0, 13.0), "beta": (13.0, 30.0)}, channels=["O1", "O2"])
```

## Set up and check

```sh
uv sync                    # with PyTorch and its CUDA libraries: some GB
uv sync --extra cupy       # CuPy beside it
uv run ruff check .
uv run mypy .
uv run pytest              # with a GPU
uv run pytest -m "not gpu" # without one
```

No GPU library has to be there: `spectrakit.backend` imports them when asked, and falls back to
NumPy. Tests that need a device are marked `gpu`, and skipped where a library or the device is
missing. What the CPU computes is compared with `scipy.signal.welch`, what a GPU computes with the
CPU.
