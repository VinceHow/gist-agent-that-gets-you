"""Shared test setup: the suite stays offline whatever the machine's own settings file says, and in-process
memory and recipe stores start empty for every test."""
import os

import pytest

# The server reads the local settings file at import and keeps any value already in the environment. Pinning the
# calendar source here, before any app module loads, stops a real calendar mode on this machine (a workstation, a
# sign-in) from being used by tests that don't choose one themselves. Tests that need a mode still set it.
os.environ["GIST_CALENDAR"] = "fake"


@pytest.fixture(autouse=True)
def _clean_memory():
    from app import memory
    memory.forget_fake()
    memory.forget_fake_recipes()
    yield
    memory.forget_fake()
    memory.forget_fake_recipes()
