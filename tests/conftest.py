"""Shared test state: in-process memory and recipe stores start empty for every test."""
import pytest


@pytest.fixture(autouse=True)
def _clean_memory():
    from app import memory
    memory.forget_fake()
    memory.forget_fake_recipes()
    yield
    memory.forget_fake()
    memory.forget_fake_recipes()
