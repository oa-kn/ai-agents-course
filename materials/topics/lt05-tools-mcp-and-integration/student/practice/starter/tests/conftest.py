"""Спільні заготовки тестів: чистий календар, адаптер без справжніх пауз, прайс і сесія Олени (O-301).

Усі тести працюють без мережі й ключа: календар — навчальна імітація, модель — заглушка ScriptedLLM.
"""

import pytest

from lapka_tools.catalog import Catalog
from lapka_tools.clinic_api import ClinicBackend
from lapka_tools.clinic_client import ClinicClient, make_http
from lapka_tools.results import login
from lapka_tools.tools import Toolbox


@pytest.fixture
def backend():
    return ClinicBackend()


@pytest.fixture
def clinic(backend):
    """Паузи між повторами записуються, але не очікуються; випадкова складова — нуль."""
    return ClinicClient(make_http(backend.transport()), sleep=lambda s: None, rand=lambda: 0.0)


@pytest.fixture(scope="session")
def catalog():
    return Catalog()


@pytest.fixture
def olena():
    return login("O-301")


@pytest.fixture
def andrii():
    return login("O-302")


@pytest.fixture
def toolbox(catalog, clinic):
    return Toolbox(catalog, clinic)
