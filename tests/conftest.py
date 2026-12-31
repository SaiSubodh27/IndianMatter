"""Keep standard tests offline and avoid loading native checkpoints."""
import os
import pytest

@pytest.fixture(autouse=True)
def offline_native_models(monkeypatch):
    if os.getenv("RUN_NATIVE_MODEL_TESTS") != "1":
        monkeypatch.setenv("CHGNET_ENABLED", "0")
        monkeypatch.setenv("OPTIMADE_ENABLED", "0")
