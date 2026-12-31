"""Writes a sentence the way it is spoken: numbers, units and signs become words. No list of words to read aloud is
ever complete, so a sign without a rule is an error with a name, never a guess.

The result keeps the place of every word in the caption, so that captions can follow the voice.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..fonts import plain


class Unspeakable(ValueError):
    """These parts of a text have no rule."""


@dataclass(frozen=True, slots=True)
class Word:
    """A spoken word, or a mark that makes a pause."""

    text: str
    source: int  # number of the word in the caption, counted from 0
    letter: bool = False  # "A" as the name of the letter, not the article

    @property
    def mark(self) -> bool:
        return self.text in PAUSES


type Said = str | tuple[str]  # a tuple is the letter A
PAUSES = frozenset(".,;:!?—")
# No sentence ends behind these, although a full stop does.
_ABBREVIATIONS = {
    "e.g.": "for example", "i.e.": "that is", "vs.": "versus", "etc.": "et cetera", "approx.": "approximately",
    "ca.": "about", "no.": "number", "fig.": "figure", "dr.": "doctor", "mr.": "mister", "mrs.": "missis",
    "ms.": "miz", "prof.": "professor", "st.": "saint",
}  # fmt: skip
_SPLIT = re.compile(r"(?<=[.!?])\s+")

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen"
).split()
_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
_POWERS = ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred"))
_MAX = 10**15
_ORDINALS = {
    "one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth",
    "twelve": "twelfth",
}  # fmt: skip
_FRACTIONS = {2: "half", 3: "third", 4: "quarter", **{n: "" for n in range(5, 11)}}

_PREFIXES = {
    "T": "tera", "G": "giga", "M": "mega", "k": "kilo", "h": "hecto", "d": "deci", "c": "centi", "m": "milli",
    "µ": "micro", "n": "nano", "p": "pico",
}  # fmt: skip
_BASES = {  # symbol: (one, many, prefixes in use)
    "Hz": ("hertz", "hertz", "kMGT"),
    "V": ("volt", "volts", "kmMµ"),
    "A": ("ampere", "amperes", "kmµn"),
    "W": ("watt", "watts", "kmMGTµ"),
    "Wh": ("watt hour", "watt hours", "kMGT"),
    "VA": ("volt ampere", "volt amperes", "kM"),
    "J": ("joule", "joules", "kMGm"),
    "N": ("newton", "newtons", "kMm"),
    "Nm": ("newton meter", "newton meters", "k"),
    "Pa": ("pascal", "pascals", "hkMGmµ"),
    "bar": ("bar", "bar", "m"),
    "s": ("second", "seconds", "mµnp"),
    "min": ("minute", "minutes", ""),
    "h": ("hour", "hours", ""),
    "m": ("meter", "meters", "kcdmµnp"),
    "g": ("gram", "grams", "kmµ"),
    "t": ("ton", "tons", ""),
    "l": ("liter", "liters", "mc"),
    "L": ("liter", "liters", "m"),
    "K": ("kelvin", "kelvins", "m"),
    "Ω": ("ohm", "ohms", "kMm"),
    "F": ("farad", "farads", "mµnp"),
    "H": ("henry", "henries", "mµn"),
    "C": ("coulomb", "coulombs", "mµn"),
    "T": ("tesla", "teslas", "mµ"),
    "lm": ("lumen", "lumens", "k"),
    "lx": ("lux", "lux", "k"),
    "dB": ("decibel", "decibels", ""),
    "rpm": ("revolution per minute", "revolutions per minute", ""),
    "°C": ("degree Celsius", "degrees Celsius", ""),
    "°F": ("degree Fahrenheit", "degrees Fahrenheit", ""),
    "°": ("degree", "degrees", ""),
    "%": ("percent", "percent", ""),
}
_UNITS = {
    prefix + symbol: (_PREFIXES.get(prefix, "") + one, _PREFIXES.get(prefix, "") + many)
    for symbol, (one, many, prefixes) in _BASES.items()
    for prefix in ("", *prefixes)
}
# Without a number in front, the others could be a letter, a name or a word.
_CLEAR_UNITS = frozenset(
    unit for unit in _UNITS if len(unit) > 1 and unit not in ("min", "bar", "Pa", "VA", "mA", "mW", "Nm", "mm", "nm")
    and not unit.startswith("°")
) | {"mm", "nm", "mW", "mA", "Ω"}  # fmt: skip
_SYMBOLS = {
    "=": "equals", "+": "plus", "−": "minus", "×": "times", "·": "times", "÷": "divided by", "<": "is less than",
    ">": "is more than", "≤": "is at most", "≥": "is at least", "≈": "is about", "≠": "is not", "±": "plus or minus",
    "√": "the square root of", "&": "and", "%": "percent", "∞": "infinity", "°": "degrees", "½": "one half",
    "⅓": "one third", "⅔": "two thirds", "¼": "one quarter", "¾": "three quarters", "²": "squared", "³": "cubed",
    "→": "to",
}  # fmt: skip
_GREEK = {
    unicodedata.lookup(f"GREEK SMALL LETTER {name}"): name.lower().replace("lamda", "lambda")
    for name in (
        "ALPHA BETA GAMMA DELTA EPSILON ZETA ETA THETA IOTA KAPPA LAMDA MU NU XI OMICRON PI RHO SIGMA TAU UPSILON "
        "PHI CHI PSI OMEGA"
    ).split()
} | {"Δ": "delta", "Σ": "sigma", "Φ": "phi", "Ψ": "psi", "Θ": "theta", "Λ": "lambda", "Γ": "gamma", "Π": "pi"}
GREEK = "".join(_GREEK)
_SILENT = frozenset("()[]\"'“”„‘’«»…")  # brackets become short pauses, quotation marks nothing
_BRACKETS = frozenset("()[]")

# After these a capital A at the start of a sentence is the letter: no article stands before them.
_AFTER_LETTER = frozenset(
    "and or plus minus is was has had equals alone then now with stays comes goes leads lags follows moves meets "
    "leaves arrives starts stops shifts slides runs falls rises grows shrinks also again to in on at as but does can "
    "cannot will must may should would could only never always".split()
)
_AFTER_VERB = frozenset("the a an by b c no up down behind ahead first late half one two more less its it to".split())
# "A 12 V battery" is a twelve volt battery, but "the 12 V of it" are twelve volts.
_BEFORE_NOUN = frozenset("a an the this that each every one no its your our".split())
_NO_NOUN = frozenset(
    "of is are was were be and or to in at on by for from per than with as but when while if that which stay become "
    "remain mean add make".split()
)
_SAID_AS_WORD = frozenset(
    "nasa radar laser sonar lidar maglev ram all and any are both but can do down every for go good in is it less more must never no none not now of off on one "
    "only or out same six so stop ten than that the this three to too two up very wave why wrong yes you zero".split()
)

_LETTER = r"[^\W\d_²³¹½⅓⅔¼¾]"
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,3}(?:\ \d{3})+(?!\d)|\d+)(?:\.\d+)?|\.\d+"
_UNIT = "|".join(sorted(map(re.escape, _UNITS), key=len, reverse=True))
_TOKEN = re.compile(
    rf"""
    (?P<space>\s+)
  | (?P<number>(?:(?<![\w.,])|(?<=\d[x×]))(?P<sign>[-−+±≈~]\ ?)?(?P<value>{_NUMBER})
        (?:
            (?P<ordinal>st|nd|rd|th)(?!\w)
          | /(?P<over>\d+)(?![\w/.,]\d)(?!\w)
          | (?P<range>-|\ ?–\ ?)(?={_NUMBER})
          | \ ?(?P<part>[½⅓⅔¼¾])
          | \ ?(?P<times>[x×])(?!{_LETTER})
          | (?P<join>[ \-]?)(?P<unit>{_UNIT})(?P<power>[²³])?(?:/(?P<per>{_UNIT})(?P<perpower>[²³])?)?(?![\w°])
          | (?!\d)
        ))
  | (?P<mixed>(?={_LETTER}*\d)(?:{_LETTER}|\d)+(?:\.\d+)*)
  | (?P<word>{_LETTER}+(?:[-'’]{_LETTER}+)*)
  | (?P<hyphen>-(?=\w))
  | (?P<dash>[—–]|-)
  | (?P<slash>(?<={_LETTER})/(?={_LETTER}))
  | (?P<pause>[.,;:!?…])
  | (?P<other>.)
    """,
    re.VERBOSE,
)


def sentences(text: str) -> list[str]:
    """Like the captions of a silent film, but "approx. 5 m" stays together."""
    found: list[str] = []
    for part in _SPLIT.split(plain(text)):
        if found and found[-1].rsplit(" ", 1)[-1].lstrip("(").lower() in _ABBREVIATIONS:
            found[-1] += f" {part}"
        else:
            found.append(part)
    return found


def spoken(words: Iterable[Word]) -> str:
    """For people to read."""
    text = ""
    for word in words:
        text += word.text if word.mark else f" {word.text}"
    text = text.strip()
    return text[:1].upper() + text[1:]


def speak(sentence: str, hints: Mapping[str, str] | None = None) -> list[Word]:
    """The words of one sentence. `hints` maps words, in small letters, to another spelling for the voice."""
    caption = plain(sentence)
    text = re.sub(r"(?<=\d) (?=[%°])", "", caption).translate({0x03BC: "µ", 0x2126: "Ω"})
    source = _sources(text, caption)
    out: list[Word] = []
    unknown: list[str] = []
    at = 0
    while at < len(text):
        found, length = _special(text, at, hints or {})
        if not length:
            match = _TOKEN.match(text, at)
            length = len(match.group())
            try:
                found = _say(match, out)
            except Unspeakable as error:
                unknown.append(str(error))
        for item in found:
            word = Word(item, source[at]) if isinstance(item, str) else Word(item[0], source[at], letter=True)
            if not word.mark or (out and not out[-1].mark):
                out.append(word)
            elif out and word.text in ".!?":  # no two pauses in a row; the stronger one stays
                out[-1] = Word(word.text, out[-1].source)
        at += length
    if unknown:
        raise Unspeakable(", ".join(dict.fromkeys(unknown)))
    if not out:
        raise Unspeakable(sentence[:40])
    if out[-1].text not in ".!?":
        end = Word(".", out[-1].source)
        out = [*out[:-1], end] if out[-1].mark else [*out, end]
    return out


def _sources(text: str, caption: str) -> list[int]:
    """For every character the number of its word in the caption, where "5 %" is two words and not one."""
    numbers, word, i = [], 0, 0
    for c in text:
        if caption[i] == " " and c != " ":
            word, i = word + 1, i + 1
        numbers.append(word)
        word += c == " "
        i += 1
    return numbers


def _special(text: str, at: int, hints: Mapping[str, str]) -> tuple[list[Said], int]:
    """A word from the list of the brief, or an abbreviation."""
    if at and (text[at - 1].isalnum() or text[at - 1] in "-'’"):
        return [], 0
    raw = re.compile(r"[^\s,;:!?()\"“”…/]*").match(text, at).group()
    for word in (raw, raw.rstrip(".'’")):
        if word.lower() in hints:
            return [*hints[word.lower()].split()], len(word)
        if word[-2:].lower() in ("'s", "’s") and word[:-2].lower() in hints:
            return [*f"{hints[word[:-2].lower()]}'s".split()], len(word)
    if raw.lower() in _ABBREVIATIONS:
        end = ["."] if at + len(raw) == len(text) else []
        return [*_ABBREVIATIONS[raw.lower()].split(), *end], len(raw)
    return [], 0


def _say(match: re.Match[str], before: list[Word]) -> list[Said]:
    kind, raw, text = match.lastgroup, match.group(), match.string
    if match["number"] is not None:
        return _say_number(match)
    if kind in ("space", "hyphen"):
        return []
    if kind == "slash":
        left, right = re.search(r"\w*$", text[: match.start()]).group(), re.match(r"\w*", text[match.end() :]).group()
        if any(len(side) == 1 and side.islower() for side in (left, right)):  # m/s without a number
            raise Unspeakable(f"{left}/{right}")
        return []
    if kind == "dash":
        return ["—"] if before else []
    if kind == "pause":
        around = re.search(r"\d*$", text[: match.start()]).group(), re.match(r"\d*", text[match.end() :]).group()
        if raw in ",:" and all(around):  # 1,5 and 10:30 have more than one reading
            raise Unspeakable(raw.join(around))
        return ["—" if raw == "…" else raw]
    if kind == "mixed":
        return _say_mixed(raw)
    if kind == "word":
        parts = raw.split("-")
        if len(parts) > 1 and any(len(part) == 1 or part.isupper() for part in parts):
            return [said for part in parts for said in _say_word(part, "", [Word("-", 0)])]
        return _say_word(raw, text[match.end() :], before)
    if raw in _BRACKETS:
        return [","]
    if raw in _SILENT:
        return []
    if raw in _SYMBOLS:
        return [*_SYMBOLS[raw].split()]
    raise Unspeakable(raw)


def _say_word(raw: str, rest: str, before: list[Word]) -> list[Said]:
    if any(c in _GREEK for c in raw):  # also in the middle, as in ΔT
        return [said for part in re.findall(rf"[{GREEK}]|[^{GREEK}]+", raw) for said in _say_greek(part)]
    if raw in _CLEAR_UNITS:
        return [*_UNITS[raw][1].split()]
    if raw in "Aa":
        starts = not before or before[-1].text in ".!?:—"
        return [("A",)] if _is_letter_a(raw, rest, starts=starts) else ["a"]
    if len(raw) == 1:
        return [raw.upper()]
    many = raw[-1] == "s" and raw[:-1].isupper() and len(raw) > 2  # LEDs
    capitals = raw[:-1] if many else raw
    if len(capitals) <= 5 and capitals.isupper() and capitals.lower() not in _SAID_AS_WORD:
        letters = [("A",) if c == "A" else c for c in capitals]
        return [*letters[:-1], f"{capitals[-1]}s"] if many else letters
    return [raw.lower() if raw.isupper() else raw]


def _say_greek(part: str) -> list[Said]:
    return [_GREEK[part]] if part in _GREEK else _say_word(part, "", [Word("-", 0)])


def _is_letter_a(raw: str, rest: str, *, starts: bool) -> bool:
    """Wave A is noise. A fourth wire carries the rest."""
    after = re.findall(r"[\w'’]+|[^\w\s\"“”]", rest)[:2]
    if not after or not after[0][0].isalnum():  # no article stands at the end of a phrase
        return True
    if raw == "a" or not starts:
        return raw == "A"
    verb = after[0].endswith("s") and not after[0].endswith(("ss", "us", "is", "as", "ns"))
    return after[0].lower() in _AFTER_LETTER or (verb and after[-1].lower() in _AFTER_VERB)


def _say_mixed(raw: str) -> list[Said]:
    """H2O, CO2, R1, v1.2."""
    out: list[Said] = []
    for part in re.findall(r"\d+|\.|[^\d.]+", raw):
        if part.isdigit():
            out += cardinal(int(part)).split() if len(part) < 16 else [_ONES[int(d)] for d in part]
        elif part == ".":
            out.append("point")
        elif len(part) <= 3:
            out += [("A",) if c in "Aa" else c.upper() for c in part]
        else:
            out.append(part)
    return out


def _say_number(match: re.Match[str]) -> list[Said]:
    raw = match["value"]
    digits = raw.replace(",", "").replace(" ", "")
    out: list[Said] = []
    if sign := (match["sign"] or "").strip():
        out += {"-": "minus", "−": "minus", "+": "plus", "±": "plus or minus", "≈": "about", "~": "about"}[sign].split()
    whole, _, decimals = digits.partition(".")
    if int(whole or 0) >= _MAX or len(decimals) > 12:
        raise Unspeakable(raw)
    if match["ordinal"]:
        if decimals:
            raise Unspeakable(match.group().strip())
        return out + ordinal(int(whole)).split()
    if match["over"]:
        return out + _fraction(match.group().strip(), whole, decimals, int(match["over"]))
    if _is_year(match, raw):
        out += _year(int(raw)).split()
    else:
        out += decimal(whole, decimals).split()
    if match["range"]:
        return [*out, "to"]
    if part := match["part"]:
        return [*out, "and", *("a half" if part == "½" else _SYMBOLS[part]).split()]
    if match["times"]:
        return [*out, "times"]
    if unit := match["unit"]:
        out += _unit(unit, match["power"], one=digits == "1" or _describes(match)).split()
        if per := match["per"]:
            out += ["per", *_unit(per, match["perpower"], one=True).split()]
    return out


def _describes(match: re.Match[str]) -> bool:
    """The size stands in front of the thing that has it: a 90° turn, a 5-mm drill."""
    if match["join"] == "-":
        return True
    before = re.search(r"(\w*)\s*$", match.string[: match.start()]).group(1).lower()
    after = re.match(r"[ -]([a-z]+)", match.string[match.end() :])
    return before in _BEFORE_NOUN and after is not None and after.group(1) not in _NO_NOUN


def _unit(symbol: str, power: str | None, *, one: bool) -> str:
    name = _UNITS[symbol][0 if one else 1]
    if not power:
        return name
    if symbol.endswith("m"):
        return f"{'square' if power == '²' else 'cubic'} {name}"
    return f"{name} {'squared' if power == '²' else 'cubed'}"


def _is_year(match: re.Match[str], raw: str) -> bool:
    """1969 is a year after "in", but 1,969 or 1969 Hz never is."""
    if len(raw) != 4 or not raw.isdigit() or match["unit"] or match["times"] or not 1100 <= int(raw) <= 2099:
        return False
    before = match.string[: match.start()].rstrip().rsplit(" ", 1)[-1].strip("(,").lower()
    return before in ("in", "since", "from", "until", "by", "of", "year", "before", "after", "around", "to")


def _year(year: int) -> str:
    century, rest = divmod(year, 100)
    if rest == 0:
        return cardinal(year) if century % 10 == 0 else f"{cardinal(century)} hundred"
    if century == 20 and rest < 10:
        return cardinal(year)
    return f"{cardinal(century)} {'oh ' if rest < 10 else ''}{cardinal(rest)}"


def _fraction(raw: str, whole: str, decimals: str, over: int) -> list[Said]:
    if decimals or not whole or over == 0:
        raise Unspeakable(raw)
    top = int(whole)
    if (top, over) == (24, 7):
        return ["twenty", "four", "seven"]
    if over in _FRACTIONS and top < over:
        name = _FRACTIONS[over] or ordinal(over)
        return [*cardinal(top).split(), name if top == 1 else {"half": "halves"}.get(name, f"{name}s")]
    return [*cardinal(top).split(), "over", *cardinal(over).split()]


def cardinal(number: int) -> str:
    if number < 20:
        return _ONES[number]
    if number < 100:
        tens, ones = divmod(number, 10)
        return _TENS[tens] + (f" {_ONES[ones]}" if ones else "")
    for size, name in _POWERS:
        if number >= size:
            many, rest = divmod(number, size)
            return f"{cardinal(many)} {name}" + (f" {cardinal(rest)}" if rest else "")
    raise AssertionError(number)


def ordinal(number: int) -> str:
    *front, last = cardinal(number).split()
    last = _ORDINALS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else f"{last}th")
    return " ".join([*front, last])


def decimal(whole: str, decimals: str) -> str:
    """0.62 is "zero point six two": every digit behind the point on its own."""
    text = cardinal(int(whole or 0))
    return f"{text} point {' '.join(_ONES[int(d)] for d in decimals)}" if decimals else text
