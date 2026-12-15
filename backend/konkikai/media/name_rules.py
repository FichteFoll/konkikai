r"""
User-defined file name rules, applied to a file name before aniparse sees it.

The rules are `media.name_rules` in `config.toml`, a list of strings
applied in order, each to the output of the previous one.
A rule's first character is its type; the only type is `s`, a substitution:

    s<d>pattern<d>replacement<d>flags

- `<d>` is any character that is not alphanumeric, whitespace or a backslash,
  as in sed (`s|a|b|` works like `s/a/b/`).
- A backslash and the character after it are one unit in pattern and replacement.
  `\<d>` is a literal delimiter; every other unit is kept verbatim.
- The pattern is a Python `re` pattern.
- The replacement is literal text, backslashes included, except for
  `$n` (all digits after `$`), `${n}`, `${name}` and `$$` (a literal `$`).
  `$0` is the whole match. A referenced group must exist in the pattern.
- Flags: `g` replaces every match instead of only the first,
  `i` ignores case.

Example: `s/^(Example Show X) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/`.
It turns `Example Show X 15 - The Long Night v2.mkv` into `Example Show X - 15v2.mkv`;
without the ` - `, aniparse may read `Example Show X 15` as the title.

The rules are loaded from the file on first use and replaced by `save`,
so hand edits of the file take effect on the next start.
Invalid rules in the file are skipped with a warning.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from konkikai import config

logger = logging.getLogger(__name__)

_FLAGS = frozenset("gi")


class Rule(Protocol):
    @property
    def source(self) -> str: ...

    def apply(self, name: str) -> str: ...


@dataclass(frozen=True)
class _Group:
    ref: int | str


@dataclass(frozen=True)
class _Substitution:
    source: str
    pattern: re.Pattern[str]
    replacement: tuple[str | _Group, ...]
    count: int

    def apply(self, name: str) -> str:
        return self.pattern.sub(self._expand, name, count=self.count)

    def _expand(self, match: re.Match[str]) -> str:
        return "".join(
            piece if isinstance(piece, str) else match.group(piece.ref) or ""
            for piece in self.replacement
        )


def _split(body: str, delimiter: str) -> list[str]:
    """Split at unescaped delimiters, keeping every backslash unit verbatim."""
    parts = [""]
    i = 0
    while i < len(body):
        char = body[i]
        if char == "\\":
            parts[-1] += body[i : i + 2]
            i += 2
        elif char == delimiter:
            parts.append("")
            i += 1
        else:
            parts[-1] += char
            i += 1
    return parts


def _pattern(raw: str, delimiter: str, flags: int) -> re.Pattern[str]:
    escaped_delimiter = "\\" + delimiter
    units = re.findall(r"\\.|.", raw, re.DOTALL)
    text = "".join(re.escape(delimiter) if unit == escaped_delimiter else unit for unit in units)
    try:
        return re.compile(text, flags)
    except re.error as exc:
        raise ValueError(f"invalid pattern: {exc}") from None


def _group_ref(text: str) -> int | str:
    if text.isascii() and text.isdigit():
        return int(text)
    if text.isidentifier():
        return text
    raise ValueError(f'invalid group reference "${{{text}}}"')


def _replacement(raw: str, delimiter: str, pattern: re.Pattern[str]) -> tuple[str | _Group, ...]:
    pieces: list[str | _Group] = []
    literal = ""
    i = 0
    while i < len(raw):
        char = raw[i]
        if char == "\\":
            unit = raw[i : i + 2]
            literal += delimiter if unit == "\\" + delimiter else unit
            i += 2
            continue
        if char != "$":
            literal += char
            i += 1
            continue
        rest = raw[i + 1 :]
        if rest.startswith("$"):
            literal += "$"
            i += 2
            continue
        if digits := re.match("[0-9]+", rest):
            ref: int | str = int(digits.group())
            i += 1 + digits.end()
        elif rest.startswith("{"):
            end = rest.find("}")
            if end < 0:
                raise ValueError('unclosed "${" in replacement')
            if end == 1:
                raise ValueError('empty group reference "${}"')
            ref = _group_ref(rest[1:end])
            i += 2 + end
        else:
            raise ValueError('stray "$" in replacement, write "$$" for a literal "$"')
        if not _group_exists(pattern, ref):
            raise ValueError(f"replacement refers to missing group {ref}")
        if literal:
            pieces.append(literal)
            literal = ""
        pieces.append(_Group(ref))
    if literal:
        pieces.append(literal)
    return tuple(pieces)


def _group_exists(pattern: re.Pattern[str], ref: int | str) -> bool:
    if isinstance(ref, int):
        return ref <= pattern.groups
    return ref in pattern.groupindex


def _parse_flags(raw: str) -> tuple[int, int]:
    """The `re` flags and the substitution count."""
    for i, flag in enumerate(raw):
        if flag not in _FLAGS:
            raise ValueError(f'unknown flag "{flag}"')
        if flag in raw[:i]:
            raise ValueError(f'repeated flag "{flag}"')
    return (re.IGNORECASE if "i" in raw else 0), (0 if "g" in raw else 1)


def _parse_substitution(text: str) -> _Substitution:
    delimiter = text[1:2]
    if not delimiter or delimiter.isalnum() or delimiter.isspace() or delimiter == "\\":
        raise ValueError("s must be followed by a delimiter such as /")
    parts = _split(text[2:], delimiter)
    if len(parts) != 3:
        raise ValueError(
            f"expected s{delimiter}pattern{delimiter}replacement{delimiter}flags"
            " with exactly three delimiters"
        )
    raw_pattern, raw_replacement, raw_flags = parts
    flags, count = _parse_flags(raw_flags)
    pattern = _pattern(raw_pattern, delimiter, flags)
    return _Substitution(text, pattern, _replacement(raw_replacement, delimiter, pattern), count)


_RULE_TYPES: dict[str, Callable[[str], Rule]] = {"s": _parse_substitution}


def parse_rule(text: str) -> Rule:
    if not text:
        raise ValueError("empty rule")
    if len(text.splitlines()) > 1:
        raise ValueError("a rule must not contain line breaks")
    parse = _RULE_TYPES.get(text[0])
    if parse is None:
        raise ValueError(f'unknown rule type "{text[0]}"')
    return parse(text)


def compile_rules(lines: list[str]) -> list[Rule]:
    rules = []
    for n, line in enumerate(lines, start=1):
        try:
            rules.append(parse_rule(line))
        except ValueError as exc:
            raise ValueError(f"file name rule {n}: {exc}") from None
    return rules


def _cleaned(lines: list[str]) -> list[str]:
    return [line.strip() for line in lines if line.strip()]


# The revision and the rules are one immutable value, swapped under `_lock`,
# so a reader never pairs a revision with the rules of another one.
# The revision starts at the clock in milliseconds, so a restart is a change
# to every client, and stays below 2**53, so JavaScript numbers keep it exact.
_lock = threading.Lock()
_loaded = False
_state: tuple[int, tuple[Rule, ...]] = (time.time_ns() // 1_000_000, ())


def _swap(rules: list[Rule]) -> None:
    """Install `rules` with the next revision; the caller holds `_lock`."""
    global _state, _loaded
    _state = (_state[0] + 1, tuple(rules))
    _loaded = True


def install(lines: list[str]) -> None:
    rules = compile_rules(_cleaned(lines))
    with _lock:
        _swap(rules)


def save(lines: list[str]) -> list[str]:
    """Validate, store and install the rules; an invalid rule raises and writes nothing."""
    cleaned = _cleaned(lines)
    with _lock:
        rules = compile_rules(cleaned)
        stored = config.write_name_rules(cleaned)
        _swap(rules)
    return stored


def stored() -> tuple[list[str], str | None]:
    """The rules in `config.toml`, cleaned, and the error of the first invalid one."""
    lines = _cleaned(config.read_name_rules())
    try:
        compile_rules(lines)
    except ValueError as exc:
        return lines, str(exc)
    return lines, None


def revision() -> int:
    """The revision of the active rules; loads them first, so it never changes unannounced."""
    if not _loaded:
        _load()
    return _state[0]


def _rules_from_config() -> list[Rule]:
    try:
        lines = config.read_name_rules()
    except (config.ConfigError, OSError) as exc:
        logger.warning("file name rules not loaded: %s", exc)
        return []
    rules = []
    for line in _cleaned(lines):
        try:
            rules.append(parse_rule(line))
        except ValueError as exc:
            logger.warning("skipping file name rule %r: %s", line, exc)
    return rules


def _load() -> None:
    with _lock:
        if _loaded:
            return
        _swap(_rules_from_config())


# `_rev` is only part of the cache key.
@lru_cache(maxsize=8192)
def _apply_cached(name: str, _rev: int, rules: tuple[Rule, ...]) -> str:
    for rule in rules:
        name = rule.apply(name)
    return name


def apply(name: str) -> str:
    if not _loaded:
        _load()
    rev, rules = _state
    if not rules:
        return name
    return _apply_cached(name, rev, rules)
