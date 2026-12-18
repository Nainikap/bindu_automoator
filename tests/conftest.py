import pytest

from bindu.abilities.backend import DryRunBackend
from bindu.abilities.registry import Context, load_all
from bindu.config import load_apps, load_commands, load_sites


@pytest.fixture
def backend():
    return DryRunBackend()


@pytest.fixture
def ctx(backend):
    load_all()
    sites, search = load_sites()
    return Context(backend, load_apps(), sites, search)


@pytest.fixture
def commands():
    return load_commands()
