import json
import shutil
import tempfile
from pathlib import Path
from unittest.mock import Mock

import psutil
import pytest

from erp import launcher


@pytest.fixture
def tmp_path():
    # Keep test files beside the suite; some Windows setups restrict pytest's
    # default %TEMP% directory ACLs.
    path = Path(tempfile.mkdtemp(prefix="launcher-test-", dir=Path(__file__).parent))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def test_stop_previous_without_pid_file(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "PIDFILE", tmp_path / "missing.json")
    launcher.stop_previous()


def test_stop_previous_with_dead_pid(tmp_path, monkeypatch):
    pidfile = tmp_path / "api.pid.json"
    pidfile.write_text(json.dumps({"pid": 99999999, "created": 1}))
    monkeypatch.setattr(launcher, "PIDFILE", pidfile)
    launcher.stop_previous()
    assert not pidfile.exists()


def test_stop_previous_does_not_kill_reused_pid(tmp_path, monkeypatch):
    pidfile = tmp_path / "api.pid.json"
    pidfile.write_text(json.dumps({"pid": 1234, "created": 10}))
    monkeypatch.setattr(launcher, "PIDFILE", pidfile)
    process = Mock()
    process.create_time.return_value = 12
    monkeypatch.setattr(launcher.psutil, "Process", Mock(return_value=process))
    kill = Mock()
    monkeypatch.setattr(launcher, "kill_tree", kill)
    launcher.stop_previous()
    kill.assert_not_called()


def test_stop_previous_handles_access_denied(tmp_path, monkeypatch):
    pidfile = tmp_path / "api.pid.json"
    pidfile.write_text(json.dumps({"pid": 1234, "created": 10}))
    monkeypatch.setattr(launcher, "PIDFILE", pidfile)
    process = Mock()
    process.create_time.side_effect = psutil.AccessDenied(1234)
    monkeypatch.setattr(launcher.psutil, "Process", Mock(return_value=process))
    launcher.stop_previous()
    assert not pidfile.exists()


def test_wait_ready_returns_false_when_process_exits():
    process = Mock()
    process.poll.return_value = 1
    assert launcher.wait_ready(process, "http://127.0.0.1:1234") is False
