"""Спільні заготовки тестів: свіжий сервіс перевізника, сесія Ірини (P-501), реєстр і описи інструментів.

Усі тести працюють без мережі й ключа: сервіс — навчальна імітація, модель — заглушка ScriptedLLM.
"""

import pytest

from reika_agent.railway import RailwayBackend
from reika_agent.results import Session
from reika_agent.tools import Toolbox, tool_descriptions


@pytest.fixture
def backend():
    return RailwayBackend()


@pytest.fixture
def irina():
    return Session("P-501")


@pytest.fixture
def toolbox(backend):
    return Toolbox(backend)


@pytest.fixture
def tools(toolbox):
    return toolbox.registry()


@pytest.fixture(scope="session")
def descs():
    return tool_descriptions()
