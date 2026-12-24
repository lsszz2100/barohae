"""Tests never touch the real mouse, keyboard, screen, network or settings."""

import pytest

from barohae.engine import typed_text
from barohae.engine.safety import acting

import brain_host


@pytest.fixture(autouse=True)
def _alone(tmp_path_factory, monkeypatch):
    lock = tmp_path_factory.mktemp("acting") / acting.FILE_NAME
    monkeypatch.setattr(acting, "lock_path", lambda: lock)
    monkeypatch.setenv("BAROHAE_DATA_DIR", str(tmp_path_factory.mktemp("data")))
    typed_text.forget_all()
    yield
    typed_text.forget_all()


@pytest.fixture(autouse=True)
def _key_names(request, monkeypatch):
    """The safety tests are written with Mac key names ("delete" is backspace there)."""
    if request.node.path.name == "test_safety_tasks_capture.py":
        brain_host.as_brain_host(monkeypatch, "macos")
