"""Smoke tests checking that the project skeleton is importable."""

from core import config


def test_config_loads():
    assert config.DATABASE_PATH.name.endswith(".db")


def test_packages_importable():
    import agent  # noqa: F401
    import engine  # noqa: F401
