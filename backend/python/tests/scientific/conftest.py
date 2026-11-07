"""
backend/python/tests/scientific/conftest.py

The council needs a language model. These tests check its wiring, so they use a test double that lives only here.
"""

import json

import pytest

from backend.python.compute.ai_runtime.registry.providers import ProviderRegistry

TEST_OUTPUT = "TEST DOUBLE OUTPUT: not a recommendation"


class TestDoubleProvider:
    __test__ = False

    def generate_completion(self, prompt, system_instruction=None, options=None):
        return json.dumps({"status": "success", "recommendation": TEST_OUTPUT, "rationale": "No model ran.", "confidence": 0.0})


@pytest.fixture(autouse=True)
def entailment_off(request, monkeypatch):
    """Tests of other checks do not load the entailment model. Its own tests turn it on with a stand-in."""
    if request.module.__name__.rsplit(".", 1)[-1] != "test_entailment":
        monkeypatch.setenv("PERSEPHONE_ENTAILMENT", "0")


@pytest.fixture(autouse=True)
def council_test_double(request, monkeypatch):
    if request.module.__name__.rsplit(".", 1)[-1] in ("test_multi_agents", "test_os"):
        monkeypatch.setattr(ProviderRegistry, "_ACTIVE_PROVIDER", "test-double")
        monkeypatch.setattr(ProviderRegistry, "get_provider", classmethod(lambda cls, name=None: TestDoubleProvider()))
