"""Tests for the step 11 changes. Nothing is sent: Telegram and the feeds are faked."""
import pytest

import notify
import rss_poll


@pytest.fixture
def sent(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("TG_TOKEN=from-file\nTG_CHAT=1\n", encoding="utf-8")
    monkeypatch.setattr(notify, "ENV_PATH", env_file)
    for name in ("TG_TOKEN", "TG_CHAT", "PHONE_DEALS_RUNNER", "PHONE_DEALS_DATA_DIR"):
        monkeypatch.delenv(name, raising=False)
    calls = []
    monkeypatch.setattr(notify, "call_api", lambda token, method, params: calls.append((token, params)))
    return calls


def test_env_file_is_used_without_variables(sent):
    notify.send("hello")
    assert sent == [("from-file", {"chat_id": "1", "text": "[laptop] hello"})]


def test_environment_variables_override_env_file(sent, monkeypatch):
    monkeypatch.setenv("TG_TOKEN", "from-variable")
    monkeypatch.setenv("TG_CHAT", "2")
    monkeypatch.setenv("PHONE_DEALS_RUNNER", "cloud")
    notify.send("hello")
    assert sent == [("from-variable", {"chat_id": "2", "text": "[cloud] hello"})]


def test_data_folder_can_be_moved(sent, tmp_path, monkeypatch):
    assert rss_poll.data_dir() == rss_poll.BASE
    folder = tmp_path / "cloud"  # does not exist yet, as on the first cloud run
    monkeypatch.setenv("PHONE_DEALS_DATA_DIR", str(folder))
    monkeypatch.setattr(rss_poll, "load_config", lambda: {"feeds": []})
    monkeypatch.setattr(rss_poll, "load_refs", dict)
    rss_poll.main()
    assert (folder / "state.json").exists()
    assert (folder / "log" / "poll.log").exists()


def test_public_run_log_never_shows_a_listing(monkeypatch, capsys, tmp_path):
    # Public repository: without Telegram secrets the cloud run must not print the alert text.
    monkeypatch.setattr(notify, "ENV_PATH", tmp_path / "missing.env")
    for name in ("TG_TOKEN", "TG_CHAT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PHONE_DEALS_RUNNER", "used")
    assert notify.send("BUY-CHECK: iPhone 15 Pro secret listing") is False
    assert "secret listing" not in capsys.readouterr().out
