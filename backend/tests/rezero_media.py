"""Re:Zero AniList media and a search stub emulating AniList as observed on 2026-11-10.

AniList GraphQL search (`sort: SEARCH_MATCH`) answered:

| Query | Result ids |
|---|---|
| `ReZero kara Hajimeru Isekai Seikatsu` (and with `Season 4`, `4th Season`) | none |
| `ReZero Season 4` | none |
| `Rezero` | 21355 (synonym `ReZero`) |
| `Re Zero kara Hajimeru Isekai Seikatsu Season 4` | 189046 |
| `Re:Zero kara Hajimeru Isekai Seikatsu 4th Season` | 189046 |
| `Re Zero kara Hajimeru Isekai Seikatsu` | 21355, 163134, 119661, 189046, 108632, 100049 |

Every query word has to occur in one title or synonym of an entry,
apparently as a word prefix (`4` finds `4th`).
"""

from __future__ import annotations

from typing import Any

from playerctl_web.anilist import catalog as anilist_catalog


def _media(mid: int, romaji: str, english: str | None, synonyms: list[str]) -> dict[str, Any]:
    return {
        "id": mid,
        "siteUrl": f"https://anilist.co/anime/{mid}",
        "title": {"romaji": romaji, "english": english},
        "synonyms": synonyms,
    }


# In AniList's SEARCH_MATCH order for `Re Zero kara Hajimeru Isekai Seikatsu`.
FRANCHISE: list[dict[str, Any]] = [
    _media(
        21355,
        "Re:Zero kara Hajimeru Isekai Seikatsu",
        "Re:ZERO -Starting Life in Another World-",
        ["ReZero", "Re Zero"],
    ),
    _media(
        163134,
        "Re:Zero kara Hajimeru Isekai Seikatsu 3rd Season",
        "Re:ZERO -Starting Life in Another World- Season 3",
        [],
    ),
    _media(
        119661,
        "Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season Part 2",
        "Re:ZERO -Starting Life in Another World- Season 2 Part 2",
        ["Re:Zero kara Hajimeru Isekai Seikatsu (2021)"],
    ),
    _media(
        189046,
        "Re:Zero kara Hajimeru Isekai Seikatsu 4th Season",
        "Re:ZERO -Starting Life in Another World- Season 4",
        [],
    ),
    _media(
        108632,
        "Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season",
        "Re:ZERO -Starting Life in Another World- Season 2",
        ["Re:Zero kara Hajimeru Isekai Seikatsu (2020)"],
    ),
    _media(
        100049,
        "Re:Zero kara Hajimeru Isekai Seikatsu OVAs",
        "Re:ZERO -Starting Life in Another World- OVAs",
        ["Re:Zero kara Hajimeru Isekai Seikatsu: Hyouketsu no Kizuna"],
    ),
    _media(
        210687,
        "Re:Zero kara Hajimeru Kyuukei Jikan (Break Time) 4th Season",
        None,
        ["Re:ZERO ~Starting Break Time From Zero~ Season 4"],
    ),
]

RELATIONS = """\
- 31240|11209|21355:26-38 -> 39587|42198|108632:1-13!
- 31240|11209|21355:39-50 -> 42203|43247|119661:1-12!
- 39587|42198|108632:14-25 -> 42203|43247|119661:1-12!
- 31240|11209|21355:51-66 -> 54857|47235|163134:1-16!
- 31240|11209|21355:67-85 -> 61316|49746|189046:1-19!
"""


def by_id(mid: int) -> dict[str, Any]:
    return next(m for m in FRANCHISE if m["id"] == mid)


def _names(media: dict[str, Any]) -> list[str]:
    titles = [t for t in media["title"].values() if t]
    return titles + list(media.get("synonyms") or [])


def _name_has_every_word(name: str, query_words: list[str]) -> bool:
    name_words = anilist_catalog._fold(name).split()
    return all(any(w.startswith(q) for w in name_words) for q in query_words)


def fake_search(query: str) -> list[dict[str, Any]]:
    query_words = anilist_catalog._fold(query).split()
    return [
        m
        for m in FRANCHISE
        if any(_name_has_every_word(name, query_words) for name in _names(m))
    ]
