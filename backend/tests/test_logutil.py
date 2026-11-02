import pytest

from playerctl_web.logutil import fmt_duration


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
