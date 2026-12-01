import pytest


@pytest.fixture(autouse=True)
def offline_osrm(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("A test attempted a live OSRM request.")

    monkeypatch.setattr("planner.routing.urlopen", unexpected_request)
