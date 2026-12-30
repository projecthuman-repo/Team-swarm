import iniconfig


def test_the_environment_is_the_lockfiles():
    assert "/opt/swarm-deps/" in iniconfig.__file__
