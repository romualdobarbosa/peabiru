"""Fixes the case and the spaces of the names of the GTFS.

SPTrans publishes the names with the first letter of each word in upper case
and the rest in lower case, whatever the word is: "Cid. Kemel Ii", "Cem. Da
Saudade", "Jd. âNgela". Only case and spaces change here. Spelling and
abbreviations stay as they came.
"""

import re

_PREPOSITIONS = frozenset({"da", "das", "de", "do", "dos", "e"})

# Those read letter by letter or with up to three letters. The ones read as a
# word stay as a word: Masp, Sesc, Cohab.
_UPPER = frozenset({"AACD", "CDHU", "CEU", "CPTM", "SP", "TEA", "USP", "IIB"})

# From 1 to 39. With L, C, D and M, words such as "Mil" would be numerals.
_ROMAN = re.compile(r"(?=[IVX])X{0,3}(IX|IV|V?I{0,3})")

_LETTER = r"[^\W\d_]"
_DOT_WITHOUT_SPACE = re.compile(rf"\.(?={_LETTER})")
# Not after a digit, for the ordinals: "3a.".
_WORD = re.compile(rf"(?<![^\W_]){_LETTER}+")
_PART_START = re.compile(r"(^|[/(]| - )$")
_MORE_WORDS = re.compile(rf"[ -]{_LETTER}")


def tidy_name(name: str) -> str:
    """Returns the name with the case and the spaces of Portuguese."""
    name = " ".join(_DOT_WITHOUT_SPACE.sub(". ", name).split())
    return _WORD.sub(_fix_word, name)


def _fix_word(match: re.Match[str]) -> str:
    word = match.group()
    name = match.string
    if (
        word.lower() in _PREPOSITIONS
        and not _PART_START.search(name[: match.start()])
        and _MORE_WORDS.match(name, match.end())
    ):
        return word.lower()
    upper = word.upper()
    if upper in _UPPER or _ROMAN.fullmatch(upper):
        return upper
    return word.capitalize() if word[0].islower() else word
