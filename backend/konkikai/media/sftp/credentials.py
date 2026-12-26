"""The login for the SFTP server.

The username is the setting `downloads.ftp_user`,
and its password is in the keyring of the system:
the Credential Manager on Windows, the Secret Service (GNOME Keyring, KWallet) on Linux.
Without a username or a saved password, the login comes from `~/.netrc`.
A machine there may be the bare host, `host:port` or `sftp://host:port` (as used by lftp).
"""

from __future__ import annotations

import logging
import netrc

from konkikai.media.sftp import settings

logger = logging.getLogger(__name__)


class NoLoginError(RuntimeError):
    pass


class KeyringUnavailableError(RuntimeError):
    pass


def login(host: str, port: int) -> tuple[str, str]:
    """Return username and password, or raise `NoLoginError`."""
    user = settings.user()
    if user:
        try:
            password = _saved_password(host, port, user)
        except KeyringUnavailableError as e:
            logger.warning("%s", e)
            password = None
        if password:
            return user, password
    auth = _netrc_login(host, port)
    if auth and user in {"", auth[0]}:
        return auth
    missing = f"password for {user} on {host}" if user else f"login for {host}"
    raise NoLoginError(f"No {missing}, enter it under Settings, Library, or in ~/.netrc")


def has_saved_password(host: str, port: int) -> bool:
    user = settings.user()
    return bool(host and user and _saved_password(host, port, user))


def save_password(host: str, port: int, password: str) -> None:
    """Save the password of the configured user for this server; `""` removes it."""
    user = settings.user()
    if not host or not user:
        raise ValueError("enter the host and the username first")
    if len(password.splitlines()) > 1:
        raise ValueError("the password must not contain line breaks")
    import keyring

    service = _service(host, port)
    try:
        if password:
            keyring.set_password(service, user, password)
        elif keyring.get_password(service, user) is not None:
            keyring.delete_password(service, user)
    except Exception as e:
        raise _unavailable(e) from e


def _service(host: str, port: int) -> str:
    # Names the server, so that its password is never sent to another one.
    return f"konkikai sftp://{host}:{port}"


def _saved_password(host: str, port: int, user: str) -> str | None:
    import keyring

    try:
        return keyring.get_password(_service(host, port), user)
    except Exception as e:
        raise _unavailable(e) from e


def _unavailable(e: Exception) -> KeyringUnavailableError:
    # The backends also raise errors of the system's libraries, not only `KeyringError`.
    return KeyringUnavailableError(f"cannot use the system keyring: {e}")


def _netrc_machine_host(machine: str) -> str:
    """Host part of a `.netrc` machine such as `sftp://host:22/`."""
    host = machine.lower().split("://", 1)[-1].split("/", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _netrc_login(host: str, port: int) -> tuple[str, str] | None:
    try:
        nrc = netrc.netrc()
    except (FileNotFoundError, netrc.NetrcParseError) as e:
        logger.warning("netrc unavailable: %s", e)
        return None
    bare = host.split(":", maxsplit=1)[0]
    # Strip accidental scheme left on host
    for prefix in ("sftp://", "ftp://", "https://", "http://"):
        if bare.lower().startswith(prefix):
            bare = bare[len(prefix) :].split("/")[0]
    candidates = [
        host,
        bare,
        f"{bare}:{port}",
        f"sftp://{bare}",
        f"sftp://{bare}:{port}",
        f"sftp://{host}",
        # Common machine line from the user's lftp/netrc setup
        f"sftp://{bare}:22",
    ]
    try:
        for machine in list((nrc.hosts or {}).keys()):
            if _netrc_machine_host(machine) == bare.lower() and machine not in candidates:
                candidates.append(machine)
    except Exception:
        pass
    for candidate in candidates:
        auth = nrc.authenticators(candidate)
        if auth:
            login, _account, password = auth
            if login and password is not None:
                return login, password
    return None
