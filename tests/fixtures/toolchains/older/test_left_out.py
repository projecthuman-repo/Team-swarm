import importlib.metadata as installed

import pytest


def test_what_the_profile_skips_is_not_there_and_the_rest_is():
    assert installed.version("python-dateutil") == "2.9.0.post0"
    with pytest.raises(installed.PackageNotFoundError):
        installed.version("six")
