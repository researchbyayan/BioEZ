import pytest


@pytest.fixture(autouse=True)
def no_model_decisions(monkeypatch):
    # Existing tests count model calls; model decisions are tested on their own.
    monkeypatch.setenv('BIOEZ_MODEL_DECISIONS', '0')
