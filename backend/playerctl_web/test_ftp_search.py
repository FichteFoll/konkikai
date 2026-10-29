"""SFTP download bookkeeping and curl credential handling."""

from __future__ import annotations

import netrc

from playerctl_web import ftp_search


def test_netrc_quote_round_trips_whitespace_quotes_and_backslashes(tmp_path):
    password = 'pa ss"wo\\rd'
    path = tmp_path / "netrc"
    path.write_text(
        f"machine host login {ftp_search._netrc_quote('user')} "
        f"password {ftp_search._netrc_quote(password)}\n"
    )
    path.chmod(0o600)
    assert netrc.netrc(str(path)).authenticators("host") == ("user", "", password)
