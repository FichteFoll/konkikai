"""The SFTP login from the settings, the system keyring and `.netrc`."""

from __future__ import annotations

import pytest
from keyring.errors import KeyringError

from konkikai import config
from konkikai.media.sftp import connection, credentials
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

LAN = {ENV_KEY: "lan"}
LOCAL = {ENV_KEY: "local"}


@pytest.fixture(autouse=True)
def netrc_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name in ("SFTP_HOST", "FTP_HOST", "SFTP_PORT", "FTP_PORT"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / ".netrc"
    path.write_text("machine files.example login bob password from-netrc\n", encoding="utf-8")
    path.chmod(0o600)
    return path


@pytest.fixture
def client():
    return server.app.test_client()


def _configure(host="files.example", user="alice"):
    config.write_app_settings({"ftpHost": host, "ftpUser": user})


def _login():
    return credentials.login(*connection.parse_endpoint())


def _save(password):
    credentials.save_password(*connection.parse_endpoint(), password)


def _break(keyring, monkeypatch):
    def fail(*_):
        raise KeyringError("locked")

    for method in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, method, fail)


def test_the_saved_password_is_used():
    _configure()
    _save(" secret ")

    assert _login() == ("alice", " secret ")


def test_without_a_username_the_login_comes_from_netrc():
    _configure(user="")

    assert _login() == ("bob", "from-netrc")


def test_netrc_supplies_the_password_of_the_configured_user_only():
    _configure(user="bob")
    assert _login() == ("bob", "from-netrc")

    _configure(user="alice")
    with pytest.raises(credentials.NoLoginError, match="alice"):
        _login()


@pytest.mark.parametrize("host", ["other.example", "files.example:2222"])
def test_a_password_is_never_sent_to_another_server(netrc_file, host):
    netrc_file.unlink()
    _configure()
    _save("secret")

    _configure(host=host)

    with pytest.raises(credentials.NoLoginError):
        _login()


def test_an_unusable_keyring_falls_back_to_netrc(memory_keyring, monkeypatch):
    _configure(user="bob")
    _break(memory_keyring, monkeypatch)

    assert _login() == ("bob", "from-netrc")


def test_the_password_can_be_saved_and_removed_but_not_read(client):
    _configure()

    def state():
        return client.get("/api/ftp/password", environ_base=LOCAL).get_json()

    assert state() == {"ok": True, "saved": False}

    response = client.post("/api/ftp/password", json={"password": "secret"}, environ_base=LOCAL)
    assert response.get_json() == {"ok": True, "saved": True}
    assert state() == {"ok": True, "saved": True}
    assert "secret" not in config.config_path().read_text(encoding="utf-8")

    for _ in range(2):  # removing an absent password succeeds as well
        response = client.post("/api/ftp/password", json={"password": ""}, environ_base=LOCAL)
        assert response.get_json() == {"ok": True, "saved": False}


def test_lan_clients_can_neither_save_nor_query_the_password(client, memory_keyring):
    _configure()

    response = client.post("/api/ftp/password", json={"password": "x"}, environ_base=LAN)

    assert response.status_code == 403
    assert not memory_keyring.passwords
    assert client.get("/api/ftp/password", environ_base=LAN).status_code == 403


@pytest.mark.parametrize(("host", "user"), [("", "alice"), ("files.example", "")])
def test_saving_a_password_needs_a_host_and_a_username(client, host, user):
    _configure(host, user)

    response = client.post("/api/ftp/password", json={"password": "x"}, environ_base=LOCAL)

    assert response.status_code == 400
    assert "username" in response.get_json()["error"]


@pytest.mark.parametrize("password", [None, 5, "two\nlines"])
def test_invalid_passwords_are_rejected(client, password):
    _configure()

    response = client.post("/api/ftp/password", json={"password": password}, environ_base=LOCAL)

    assert response.status_code == 400


def test_an_unusable_keyring_is_reported_when_saving(client, memory_keyring, monkeypatch):
    _configure()
    _break(memory_keyring, monkeypatch)

    response = client.post("/api/ftp/password", json={"password": "x"}, environ_base=LOCAL)

    assert response.status_code == 500
    assert "keyring" in response.get_json()["error"]


@pytest.mark.parametrize(
    ("path", "body"),
    [("/api/settings", {"ftpUser": "carol"}), ("/api/ftp/password", {"password": "new"})],
)
def test_a_changed_login_closes_the_open_session(client, monkeypatch, path, body):
    _configure()
    closed = []
    monkeypatch.setattr(connection, "close_session", lambda: closed.append(True))

    client.post(path, json=body, environ_base=LOCAL)

    assert closed
