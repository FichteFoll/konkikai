import io
import logging

import pytest

from playerctl_web.logutil import ColorFormatter, fmt_duration, stream_supports_color


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (-3.0, "00:00"),
        (0.0, "00:00"),
        (472.6, "07:52"),
        (3599.9, "59:59"),
        (3600.0, "1:00:00"),
        (37325.0, "10:22:05"),
    ],
)
def test_fmt_duration(seconds: float, expected: str) -> None:
    assert fmt_duration(seconds) == expected


def _record(level: int, msg: str = "hello") -> logging.LogRecord:
    return logging.LogRecord("playerctl_web.x", level, __file__, 1, msg, None, None)


def test_color_formatter_colors_whole_line_by_level() -> None:
    fmt = ColorFormatter("%(levelname)-7s %(message)s")

    assert fmt.format(_record(logging.DEBUG)) == "\x1b[2mDEBUG   hello\x1b[0m"
    assert fmt.format(_record(logging.INFO)) == "\x1b[1mINFO   \x1b[22m hello"
    assert fmt.format(_record(logging.WARNING)) == (
        "\x1b[33m\x1b[1mWARNING\x1b[22m\x1b[33m hello\x1b[0m"
    )


def test_color_formatter_leaves_record_untouched() -> None:
    record = _record(logging.ERROR)
    ColorFormatter("%(levelname)s %(message)s").format(record)
    assert record.levelname == "ERROR"


@pytest.mark.parametrize(
    ("env", "tty", "expected"),
    [
        ({}, True, True),
        ({}, False, False),
        ({"NO_COLOR": "1"}, True, False),
        ({"FORCE_COLOR": "1"}, False, True),
        ({"NO_COLOR": "1", "FORCE_COLOR": "1"}, True, False),
        ({"TERM": "dumb"}, True, False),
    ],
)
def test_stream_supports_color(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], tty: bool, expected: bool
) -> None:
    for name in ("NO_COLOR", "FORCE_COLOR", "TERM"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    stream = io.StringIO()
    stream.isatty = lambda: tty
    assert stream_supports_color(stream) is expected
