"""Спільні засоби тестів: заглушка моделі замість мережі й ключа."""

import pytest

from bug_report_clarifier.models import DEFAULT_COMPONENTS, ModelProposal

COMPONENTS = DEFAULT_COMPONENTS


class StubProposer:
    """Заглушка моделі: віддає заздалегідь задані відповіді або збої по черзі й рахує виклики."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0
        self.seen_components = None

    def propose(self, text, components):
        self.calls += 1
        self.seen_components = components
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return ModelProposal(**item)


@pytest.fixture
def stub():
    """Використання: proposer = stub({...}, ClarifyFailure("timeout"), ...)."""
    return StubProposer
