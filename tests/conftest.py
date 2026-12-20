import pytest
from backend.api import App
from backend.store import Local


@pytest.fixture
def app(tmp_path):
    clock = [1800010000]  # Daytime in India
    app = App(Local(tmp_path), b"test-only", clock=lambda: clock[0])
    app.advance = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    app.bootstrap()
    return app
