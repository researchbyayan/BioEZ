import pytest


@pytest.fixture(autouse=True)
def no_model_decisions(monkeypatch):
    # Existing tests count model calls; model decisions are tested on their own.
    monkeypatch.setenv('BIOEZ_MODEL_DECISIONS', '0')


@pytest.fixture(autouse=True)
def offline_catalog(monkeypatch):
    # Tests never reach models.dev: a catalogue without its own test client behaves as if the service were down.
    from bioez import catalog
    def offline():
        raise OSError('Tests do not use the network.')
    monkeypatch.setattr(catalog.Catalog.__init__, '__defaults__', (offline,))
