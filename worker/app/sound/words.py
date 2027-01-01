"""Writes a sentence the way it is spoken: numbers, units and signs become words. What the worker knows by heart is in
lexicon.py. No such list is ever complete. So a sign, or a unit behind a number, without a rule is an error with a
name, and a word that may sound wrong is a doubt that the maker of the brief gets to read.

The result keeps the place of every word in the caption, so that captions can follow the voice.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..fonts import plain
from . import lexicon
from .lexicon import GREEK, RAISED, SHORT_WORDS, SYMBOLS, UNITS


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
_SPLIT = re.compile(r"(?:(?<=[.!?])|(?<=[.!?][\"”’')\]]))\s+")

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
_SILENT = frozenset("()[]\"'“”„‘’«»…")  # brackets become short pauses, quotation marks nothing
_BRACKETS = frozenset("()[]")

# After these a capital A at the start of a sentence is the letter: no article stands before them.
_AFTER_LETTER = frozenset(
    "and or plus minus is was has had equals alone then now with also again to in on at as but does can cannot will "
    "must may should would could only never always became went fell rose grew came got took stood met ran lost won "
    "began left".split()
)
_AFTER_VERB = frozenset("the a an by b c no up down behind ahead first late half one two more less its it to".split())
# They end in s like a verb, but "A lens" is no wave named A.
_NO_VERB = frozenset(
    "lens series species means news sports sales savings systems thousands millions billions hundreds tens dozens "
    "seconds minutes hours days weeks months years headphones glasses earbuds always perhaps besides sometimes".split()
)
# "A 12 V battery" is a twelve volt battery, but "the 12 V of it" are twelve volts.
_BEFORE_NOUN = frozenset("a an the this that each every one no its your our".split())
_NO_NOUN = frozenset(
    "of is are was were be and or to in at on by for from per than with as but when while if that which stay become "
    "remain mean add make".split()
)
_COLD = re.compile(r"kelvin|temperature|cool|cold|cryo|freez|superconduct|helium|absolute zero", re.IGNORECASE)
_PULL = re.compile(r"accelerat|g-force|gravit|pilot|centrifug|pull", re.IGNORECASE)  # with these, 9 g is no mass
_CHARGE = {"C": re.compile(r"coulomb|electric charge", re.I), "F": re.compile(r"farad|capacit", re.I)}
_CLOCK = frozenset("at until till by from before after around to since about".split())
_SPANS = frozenset("in since from until by of year before after around to early late mid during".split())
_ODD_UNITS = frozenset(unit.lower() for unit in UNITS if len(unit) > 1)
_ELEMENTS = re.compile(
    r"(?:A[glrsu]|B[aei]?|C[adelorsu]?|Dy|E[ru]|F[e]?|G[ade]|H[efg]?|I[nr]?|K|L[iau]|M[gno]|N[abdeip]?|O|P[bdtu]?|"
    r"R[behu]|S[bceimnr]?|T[aeil]|U|V|W|Xe|Y[b]?|Z[nr])+"
)

_FINE = "²³¹⁰⁴-⁹⁺⁻₀-₉½⅓⅔¼¾"
_LETTER = rf"[^\W\d_{_FINE}]"
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,3}(?:\ \d{3})+(?!\d)|\d+)(?:\.\d+)?|\.\d+"
_UNIT = (
    "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True)) + r"|in(?=\ (?:wide|long|high|tall|thick|deep)\b)"
)
_TOKEN = re.compile(
    rf"""
    (?P<space>\s+)
  | (?P<number>(?:(?<![\w.,])|(?<=\d[x×]))(?P<sign>[-−+±≈~]\ ?)?(?P<value>{_NUMBER})
        (?:
            (?P<ordinal>st|nd|rd|th)(?!\w)
          | /(?P<over>\d+)(?:\ ?(?P<overunit>{_UNIT})(?![\w°/])|(?![\w/.,]\d)(?!\w))
          | (?P<range>-|\ ?–\ ?)(?={_NUMBER})
          | \ ?(?P<part>[½⅓⅔¼¾])
          | \ ?(?P<times>[x×])(?!{_LETTER})
          | (?P<join>[ \-]?)(?P<unit>{_UNIT})(?P<power>[²³])?(?:[·⋅](?P<unit2>{_UNIT}))?
            (?:/(?:\((?P<per1>{_UNIT})[·⋅\ ]?(?P<per2>{_UNIT})\)|(?P<per>{_UNIT})(?P<perpower>[²³])?))?(?![\w°])
          | (?!\d)
        ))
  | (?P<bare>(?<![\w/])(?P<top>{_UNIT})(?P<toppower>[²³])?/(?P<low>{_UNIT})(?P<lowpower>[²³])?(?![\w/°]))
  | (?P<area>(?<![\w/])(?P<side>[kcdmµn]?m|ft|in)(?P<sidepower>[²³])(?![\w/]))
  | (?P<raised>(?<=\d)(?P<power10>[⁺⁻]?[²³¹⁰⁴-⁹]+)\ (?P<powerunit>{_UNIT})(?![\w/°·⋅²³])|[⁺⁻]?[²³¹⁰⁴-⁹]+)
  | (?P<mixed>(?={_LETTER}*\d)(?:{_LETTER}|\d)+(?:\.\d+)*)
  | (?P<word>{_LETTER}+(?:[-'’]{_LETTER}+)*)
  | (?P<hyphen>-(?=\w))
  | (?P<dash>[—–]|-)
  | (?P<slash>(?<={_LETTER})/(?={_LETTER}|\d))
  | (?P<pause>[.,;:!?…])
  | (?P<other>.)
    """,
    re.VERBOSE,
)


def sentences(text: str) -> list[str]:
    """Like the captions of a silent film, but "approx. 5 m" stays together."""
    found: list[str] = []
    for part in _SPLIT.split(plain(text)):
        if found and not _ends(found, part):
            found[-1] += f" {part}"
        else:
            found.append(part)
    return found


def _ends(before: list[str], after: str) -> bool:
    """Whether the full stop at the end of the last sentence so far really ends it."""
    *front, last = before[-1].split(" ")
    last, small = last.lstrip("(\"“'"), last.lstrip("(\"“'").lower()
    if last[-1:] in "\"”’')]":
        return not after[:1].islower()  # He asks "Why?" and leaves.
    if small in lexicon.ABBREVIATIONS:
        return small == "etc." and after[:1].isupper()
    if small in lexicon.BEFORE_NUMBER:  # Is it magic? No. It is a wave.
        answer = not front and len(before) > 1 and before[-2].endswith("?")
        return answer or not after[:1].isdigit() or bool(front and front[-1][-1:].isdigit())
    if last in lexicon.TITLES:  # St. Louis, but Main St. ends
        return not after[:1].isupper() or (last == "St." and bool(front) and front[-1][:1].isupper() and len(front) > 1)
    if small in ("a.m.", "p.m."):
        return not after[:1].islower()
    if re.fullmatch(r"(?:[A-Z]\.){2,}", last):
        return after.split(" ")[0].strip(".,;:!?'’\"”") in lexicon.STARTERS
    return True


def spoken(words: Iterable[Word]) -> str:
    """For people to read."""
    text = ""
    for word in words:
        text += word.text if word.mark else f" {word.text}"
    text = text.strip()
    return text[:1].upper() + text[1:]


def speak(sentence: str, hints: Mapping[str, str] | None = None, doubts: list[str] | None = None) -> list[Word]:
    """The words of one sentence. `hints` maps words, in small letters, to another spelling for the voice.

    `doubts` takes the words that may sound wrong, each with the way it is read.
    """
    caption = plain(sentence)
    text = re.sub(r"(?<=\d) (?=[%°])", "", caption).translate({0x03BC: "µ", 0x2126: "Ω", 0x2033: "″"})
    text = re.sub(rf"(?<={_LETTER})[₀-₉]+", lambda m: m.group().translate(lexicon.LOWERED), text)  # CO₂
    text = re.sub(r'(?<=\d)"', lambda m: '"' if text[: m.start()].count('"') % 2 else "″", text)  # 6.7" wide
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
                found = _say(match, out, doubts if doubts is not None else [])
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
    """What is known as a whole: a word from the list of the brief, an abbreviation, a word with a sound of its own,
    or a group of digits that is no plain number."""
    if at and (text[at - 1].isalnum() or text[at - 1] in "-'’.,/"):
        return [], 0
    raw = re.compile(r"[^\s,;:!?()\"“”…/]*").match(text, at).group()
    for word in (raw, raw.rstrip(".'’")):
        if word.lower() in hints:
            return [*hints[word.lower()].split()], len(word)
        if word[-2:].lower() in ("'s", "’s") and word[:-2].lower() in hints:
            return [*f"{hints[word[:-2].lower()]}'s".split()], len(word)
    rest = text[at + len(raw) :]
    for said, kept in _known(raw, text[:at], rest):
        # The full stop of an abbreviation at the end is that of the sentence, too.
        return [*said, *(["."] if raw.endswith(".") and not rest.strip("\"”’') ") else [])], len(kept)
    for pattern, rule in _GROUPS:
        if (match := pattern.match(text, at)) and (said := rule(match)):
            stop = ["."] if match.group().endswith(".") and not text[match.end() :].strip() else []
            return [*said.split(), *stop], len(match.group())
    return [], 0


def _known(raw: str, before: str, rest: str) -> Iterable[tuple[list[Said], str]]:
    small, number = raw.lower(), re.match(r" ?\d", rest) is not None
    if small in lexicon.ABBREVIATIONS:
        yield lexicon.ABBREVIATIONS[small].split(), raw
    if small in lexicon.BEFORE_NUMBER and number and before.rstrip()[-1:] != "?":
        yield lexicon.BEFORE_NUMBER[small].split(), raw
    if raw in lexicon.TITLES and re.match(r" [A-Z]", rest):
        yield [lexicon.TITLES[raw]], raw
    if re.fullmatch(r"(?:[A-Z]\.){2,}", raw):  # U.S.
        yield [("A",) if c == "A" else c for c in raw.replace(".", "")], raw
    for word in (raw.rstrip(".'’"), re.sub(r"['’]s$", "", raw.rstrip(".'’")), re.sub(r"s$", "", raw.rstrip("."))):
        if word in lexicon.SOUNDS:
            tail = raw.rstrip(".'’")[len(word) :]
            yield [*lexicon.SOUNDS[word].split()[:-1], lexicon.SOUNDS[word].split()[-1] + tail], word + tail


def _decade(match: re.Match[str]) -> str:
    century, years = match[1] or "", int(match[2])
    if not century and not (match.group()[0] in "'’" or re.search(r"\b[Tt]he $", match.string[: match.start()])):
        return ""  # 60s are seconds
    if years == 0:
        return f"{cardinal(int(century))} hundreds" if century and int(century) % 10 else "two thousands"
    tens = {10: "tens"}.get(years) or _TENS[years // 10][:-1] + "ies"
    return f"{cardinal(int(century))} {tens}" if century else tens


def _clock(match: re.Match[str]) -> str:
    """5 pm is an hour behind "at". Elsewhere it may be a length."""
    half = match[2].replace(".", "").lower()
    before = re.search(r"(\w*)\W*$", match.string[: match.start()]).group(1).lower()
    if not 1 <= int(match[1]) <= 12 or (match[2] == "pm" and before not in _CLOCK):
        return ""
    return f"{cardinal(int(match[1]))} {half[0].upper()} M"


def _screen(match: re.Match[str]) -> str:
    """4K is a number of pixels, 4 K is a temperature, if nothing else says so."""
    after = re.match(r"[ -]*(\w*)", match.string[match.end() :]).group(1).lower()
    pixels = after in lexicon.SCREENS or (not match[2] and not _COLD.search(match.string))
    return f"{cardinal(int(match[1]))} K" if pixels else ""


def _product(match: re.Match[str]) -> str:
    """A Boeing 787-9 is a seven eighty seven dash nine."""
    if match[1].lower() not in lexicon.PRODUCTS:
        return ""
    name = " ".join(match[1]) if match[1].isupper() else match[1]
    return f"{name} {_pairs(match[2])}" + (f" dash {cardinal(int(match[3]))}" if match[3] else "")


_CELLS = {"18650": "eighteen six fifty", "21700": "twenty one seven hundred", "4680": "forty six eighty"}
_GROUPS = (
    (re.compile(r"['’]?(1\d|20)?(\d0)['’]?s(?!\w)"), _decade),
    (re.compile(r"(\d{1,2}) ?([ap]\.m\.|[ap]m|[AP]M)(?!\w)"), _clock),
    (re.compile(r"(2|3|4|5|6|8|10|12|16)( ?)K(?![\w/·²³°])"), _screen),
    (re.compile(r"([A-Za-z]+) (\d{3,4})(?:-(\d{1,2}))?(?![\w,]|\.\d)"), _product),
    (re.compile(r"(\d{3,4})p(?!\w)"), lambda m: f"{lexicon.SCREEN_LINES[m[1]]} P" if m[1] in lexicon.SCREEN_LINES else ""),
    (re.compile(r"(\d{4,5})(?= (?:cell|batter))"), lambda m: _CELLS.get(m[1], "")),
    (re.compile(r"(10{1,3})s (?=of )"), lambda m: {2: "tens ", 3: "hundreds ", 4: "thousands "}[len(m[1])]),
    (re.compile(r"\d+(?:\.\d+){2,}(?!\w)"), lambda m: " point ".join(cardinal(int(n)) for n in m.group().split("."))),
    (re.compile(r"log(2|10)(?!\w)"), lambda m: f"log base {cardinal(int(m[1]))}"),
)  # fmt: skip


def _say(match: re.Match[str], before: list[Word], doubts: list[str]) -> list[Said]:
    kind, raw, text = match.lastgroup, match.group(), match.string
    if match["number"] is not None:
        return _say_number(match)
    if kind in ("space", "hyphen"):
        return []
    if kind == "bare":
        return _say_bare(match)
    if kind == "area":
        return _unit(match["side"], match["sidepower"], one=False).split()
    if kind == "raised":
        front, unit = text[: match.start()], match["powerunit"]
        if not unit:
            return _say_raised(raw, front)
        if unit in _CHARGE and not _CHARGE[unit].search(text):
            raise Unspeakable(f"{raw.strip()} (write °{unit} or the word)")
        return [*_say_raised(match["power10"], front), *_unit(unit, None, one=False).split()]  # 10⁻³ s
    if kind == "slash":
        left, right = re.search(r"\w*$", text[: match.start()]).group(), re.match(r"\w*", text[match.end() :]).group()
        if len(left) == 1 and ("=" in text or right.isdigit() or left in GREEK):  # I = V/R, λ/4
            return ["over"]
        if right.isdigit() or any(len(side) == 1 and side.islower() for side in (left, right)):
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
        if text[: match.start()][-1:].isdigit():  # 2N3904
            raise Unspeakable(_whole(text, match.start()))
        return _say_mixed(raw)
    if kind == "word":
        return _say_words(match, before, doubts)
    if raw in _BRACKETS:
        return [","]
    if raw in _SILENT:
        return []
    if raw in SYMBOLS:
        return [*SYMBOLS[raw].split()]
    raise Unspeakable(raw)


def _whole(text: str, at: int) -> str:
    """The number and what hangs on it, to name both in a message."""
    return re.search(r"[\w.,]*[ -]?$", text[:at]).group() + re.match(r"[\w'’]*", text[at:]).group()


def _say_words(match: re.Match[str], before: list[Word], doubts: list[str]) -> list[Said]:
    raw, text, rest = match.group(), match.string, match.string[match.end() :]
    if behind := re.search(r"\d([ -]?)$", text[: match.start()]):
        _check_behind_number(raw, text, match.start(), rest, doubts, joined=not behind.group(1))
    if _in_formula(raw, text[: match.start()], rest):
        return [("A",) if c in "Aa" else GREEK.get(c, c.upper()) for c in raw]
    parts = raw.split("-")
    if len(parts) > 1 and any(len(part) == 1 or part.isupper() or _humps(part) for part in parts):
        return [said for part in parts for said in _say_word(part, "", [Word("-", 0)], doubts)]
    return _say_word(raw, rest, before, doubts)


def _check_behind_number(raw: str, text: str, at: int, rest: str, doubts: list[str], *, joined: bool) -> None:
    """A unit that is not in the list must not slip through as a word: "5 khz" or "200 foo"."""
    word = raw.split("-")[0].split("'")[0].split("’")[0]
    if any(c in GREEK for c in word) or word in lexicon.SOUNDS:
        return
    if joined:
        model = word == "B" and re.match(r"[ -](?:model|parameter|version)", rest)
        if word not in ("D", "G", "k", "K") and not model:
            raise Unspeakable(_whole(text, at))
        return
    if len(word) < 2 or len(word) > 5 or word.lower() in SHORT_WORDS:
        return
    if _spelled_many(word) and word[:-1] in UNITS:
        return
    typo = word.lower() in _ODD_UNITS  # kHZ, KW
    strange = not re.search("[aeiouy]", word.lower()) or (len(word) < 5 and _humps(word))
    if typo or (strange and not word.isupper() and not _spelled_many(word)):
        raise Unspeakable(_whole(text, at))
    if len(word) <= 3 and word.islower():
        doubts.append(f'"{_whole(text, at)}" is read with the word "{word}"')


def _in_formula(raw: str, before: str, rest: str) -> bool:
    """mc² and the ma in F = ma are letters, not words."""
    if not 2 <= len(raw) <= 4 or not raw.isalpha() or raw.lower() in SHORT_WORDS or raw in lexicon.SOUNDS:
        return False
    beside = before.rstrip()[-1:] in ("=", "½", "√") or rest.lstrip()[:1] == "=" or rest[:1] in RAISED
    return beside and (len(raw) < 4 or not re.search("[aeiouy]", raw.lower()) or _humps(raw))


def _humps(word: str) -> bool:
    """A capital inside a word: GaN, OpenAI, but not LED or LEDs."""
    return any(c.isupper() for c in word[1:]) and not word.isupper() and not _spelled_many(word)


def _spelled_many(word: str) -> bool:
    return word[-1:] == "s" and word[:-1].isupper() and (len(word) > 2 or word[0] in "BCDEFGKPQRTVXYZ")


def _say_word(raw: str, rest: str, before: list[Word], doubts: list[str]) -> list[Said]:
    if raw in lexicon.SOUNDS:
        return [*lexicon.SOUNDS[raw].split()]
    if any(c in GREEK for c in raw):  # also in the middle, as in ΔT
        letters = "".join(GREEK)
        parts = re.findall(rf"[{letters}]|[^{letters}]+", raw)
        return [said for part in parts for said in ([GREEK[part]] if part in GREEK else _spell(part))]
    if raw in lexicon.CLEAR_UNITS or (raw[:-1] in lexicon.CLEAR_UNITS and raw[-1] == "s" and raw[:-1].isupper()):
        return [*UNITS[raw if raw in UNITS else raw[:-1]][1].split()]
    if raw in "Aa":
        starts = not before or before[-1].text in ".!?:—"
        return [("A",)] if _is_letter_a(raw, rest, starts=starts) else ["a"]
    if raw in ("A's", "A’s"):
        return [("A's",)]
    if len(raw) == 1:
        return [raw.upper()]
    many = _spelled_many(raw)
    capitals = raw[:-1] if many else raw
    if len(capitals) <= 5 and capitals.isupper() and capitals.lower() not in lexicon.SAID_AS_WORD:
        if len(capitals) > 3 and re.search("[AEIOUY]", capitals) and capitals not in lexicon.SPELLED:
            doubts.append(f'"{capitals}" is read letter by letter')
        letters = _spell(capitals)
        last = f"{capitals[-1]}'s"  # for espeak: "GPUs" is not "G P us"
        return [*letters[:-1], (last,) if last[0] == "A" else last] if many else letters
    if _humps(raw):
        if len(raw) <= 6 and _ELEMENTS.fullmatch(raw):  # NaCl
            return _spell(raw)
        if not re.match(r"Ma?c[A-Z]", raw):
            parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|['’]\w+|.", raw)  # OpenAI, iPhone
            if len(parts) > 1:
                return [said for part in parts for said in _say_word(part, "", [Word("-", 0)], doubts)]
    return [raw.lower() if raw.isupper() else raw]


def _spell(letters: str) -> list[Said]:
    return [("A",) if c in "Aa" else c.upper() for c in letters]


def _is_letter_a(raw: str, rest: str, *, starts: bool) -> bool:
    """Wave A is noise. A gets smaller. A fourth wire carries the rest."""
    after = re.findall(r"[\w'’]+|[^\w\s\"“”]", rest)[:2]
    if not after or not after[0][0].isalnum():  # no article stands at the end of a phrase
        return True
    if raw == "a" or not starts:
        return raw == "A"
    first = after[0].lower()
    if first.endswith("ed") and len(first) > 4:  # A doubled, but: a delayed wave
        return after[-1].lower() in _AFTER_VERB or not after[-1][0].isalnum()
    verb = len(first) > 3 and first.endswith("s") and not first.endswith(("ss", "us", "is", "as", "os", "ics"))
    return first in _AFTER_LETTER or (verb and first not in _NO_VERB)


def _say_mixed(raw: str) -> list[Said]:
    """H2O, CO2, R1, v1.2."""
    out: list[Said] = []
    parts = re.findall(r"\d+|\.|[^\d.]+", raw)
    for i, part in enumerate(parts):
        if part.isdecimal():
            name = i == 1 and i == len(parts) - 1 and len(part) in (3, 4) and parts[0].isupper()  # A380
            out += _pairs(part).split() if name else _digits(part).split()
        elif part == ".":
            out.append("point")
        elif part in lexicon.SOUNDS:
            out += lexicon.SOUNDS[part].split()
        elif part.islower() and part in SHORT_WORDS and part != "a":
            out.append(part)
        elif len(part) <= 3 or _ELEMENTS.fullmatch(part):
            out += _spell(part)
        else:
            out.append(part)
    return out


def _digits(digits: str) -> str:
    return cardinal(int(digits)) if len(digits) < 16 else " ".join(_ONES[int(d)] for d in digits)


def _pairs(digits: str) -> str:
    """787 is seven eighty seven, 5090 is fifty ninety."""
    front, back = int(digits[:-2]), int(digits[-2:])
    if back == 0:
        return cardinal(int(digits)) if front % 10 == 0 else f"{cardinal(front)} hundred"
    return f"{cardinal(front)} {'oh ' if back < 10 else ''}{cardinal(back)}"


def _say_raised(raw: str, before: str) -> list[Said]:
    """10²³ is ten to the twenty three."""
    sign, digits = raw.strip("".join(RAISED)), "".join(RAISED.get(c, "") for c in raw)
    if not re.search(r"[^\W_]$|\)$", before) or (sign and not before[-1].isdecimal()):
        raise Unspeakable(f"{before[-1:]}{raw}".strip())
    if not sign and digits in ("2", "3"):
        return ["squared" if digits == "2" else "cubed"]
    return ["to", "the", *({"⁻": ["minus"]}.get(sign, [])), *_digits(digits).split()]


def _say_bare(match: re.Match[str]) -> list[Said]:
    """km/h without a number. But A/B is two letters, and AC/DC no fraction."""
    top, low = match["top"], match["low"]
    if top in lexicon.CLEAR_UNITS or low in ("s", "h", "min", "K", "kg", "m", "l", "L"):
        return [
            *_unit(top, match["toppower"], one=False).split(),
            "per",
            *_unit(low, match["lowpower"], one=True).split(),
        ]
    if "=" in match.string and len(top) == len(low) == 1:
        return [*_spell(top), "over", *_spell(low)]
    if top.isupper() and low.isupper():
        return [*_spell(top), *_spell(low)]
    raise Unspeakable(match.group())


def _say_number(match: re.Match[str]) -> list[Said]:
    raw, unit = match["value"], match["unit"]
    before = match.string[: match.start()]
    digits = raw.replace(",", "").replace(" ", "")
    out: list[Said] = []
    if sign := (match["sign"] or "").strip():
        out += lexicon.SIGNS[sign].split()
        last = (before.split() or [""])[-1]
        if sign == "≈" and (last in UNITS or re.search(r"^\w$|\d\S*$|[%°)]$", last)):  # 50 cm ≈ 1/2 a wave
            out = ["is", "about"]
    whole, _, decimals = digits.partition(".")
    if int(whole or 0) >= _MAX or len(decimals) > 12:
        raise Unspeakable(raw)
    if match["ordinal"]:
        if decimals:
            raise Unspeakable(match.group().strip())
        return out + ordinal(int(whole)).split()
    if match["over"]:
        return out + _say_over(match, whole, decimals)
    if _is_year(match, raw):
        out += _year(int(raw)).split()
    else:
        out += decimal(whole, decimals).split()
    if match["range"]:
        return [*out, "to"]
    if part := match["part"]:
        return [*out, "and", *("a half" if part == "½" else SYMBOLS[part]).split()]
    if match["times"]:
        return [*out, "times"]
    if unit:
        return out + _say_unit(match, one=digits == "1" or _describes(match))
    return out


def _say_unit(match: re.Match[str], *, one: bool) -> list[Said]:
    unit, text, whole = match["unit"], match.string, match.group().strip()
    alone = not (match["power"] or match["unit2"] or match["per"] or match["per1"])
    label = re.search(r"(\w+) $", text[: match.start()])
    if alone and unit in ("A", "C", "F", "K") and label and label.group(1).lower() in lexicon.LABELS:  # figure 5A
        return _spell(unit)
    if alone and unit in _CHARGE and not _CHARGE[unit].search(text):
        raise Unspeakable(f"{whole} (write °{unit} or the word)")
    if unit == "K" and not match["join"] and not _COLD.search(text) and not match["per"]:
        raise Unspeakable(whole)
    if alone and unit == "g" and _PULL.search(text):
        return ["G"]
    if second := match["unit2"]:
        out = [*_unit(unit, None, one=True).split(), *_unit(second, None, one=one).split()]
    else:
        out = [*_unit(unit, match["power"], one=one).split()]
    if per := match["per"]:
        if per == "mK" and unit.endswith("W"):  # W/mK, the conductivity of heat
            return [*out, "per", "meter", "kelvin"]
        out += ["per", *_unit(per, match["perpower"], one=True).split()]
    elif match["per1"]:
        out += ["per", *_unit(match["per1"], None, one=True).split(), *_unit(match["per2"], None, one=True).split()]
    return out


def _describes(match: re.Match[str]) -> bool:
    """The size stands in front of the thing that has it: a 90° turn, a 5-mm drill."""
    if match["join"] == "-":
        return True
    before = re.search(r"(\w*)\s*$", match.string[: match.start()]).group(1).lower()
    after = re.match(r"[ -]([A-Za-z]+)", match.string[match.end() :])
    return before in _BEFORE_NOUN and after is not None and after.group(1).lower() not in _NO_NOUN


def _unit(symbol: str, power: str | None, *, one: bool) -> str:
    name = ("inch", "inches")[not one] if symbol in ("in", "″") else UNITS[symbol][0 if one else 1]
    if not power:
        return name
    if symbol.endswith("m") or symbol in ("in", "ft"):
        return f"{'square' if power == '²' else 'cubic'} {name}"
    return f"{name} {'squared' if power == '²' else 'cubed'}"


def _is_year(match: re.Match[str], raw: str) -> bool:
    """1969 is a year after "in", but 1,969 or 1969 Hz never is."""
    if len(raw) != 4 or not raw.isdecimal() or match["unit"] or match["times"] or not 1100 <= int(raw) <= 2099:
        return False
    before = [word.strip("(,.").lower() for word in match.string[: match.start()].split()[-2:]]
    month = any(word in lexicon.MONTHS for word in before)  # May 5, 1969
    return bool(before) and (before[-1] in _SPANS or month or (before[-1] == "the" and int(raw) >= 1700))


def _year(year: int) -> str:
    century, rest = divmod(year, 100)
    if rest == 0:
        return cardinal(year) if century % 10 == 0 else f"{cardinal(century)} hundred"
    if century == 20 and rest < 10:
        return cardinal(year)
    return f"{cardinal(century)} {'oh ' if rest < 10 else ''}{cardinal(rest)}"


def _say_over(match: re.Match[str], whole: str, decimals: str) -> list[Said]:
    """1/2 m, 2/3, 24/7, and 50/60 Hz, which is one or the other."""
    raw, unit = match.group().strip(), match["overunit"]
    over = int(match["over"])
    if decimals or not whole or over == 0:
        raise Unspeakable(raw)
    top = int(whole)
    if (top, over) == (24, 7) and not unit:
        return ["twenty", "four", "seven"]
    if over in _FRACTIONS and top < over:
        name = _FRACTIONS[over] or ordinal(over)
        out = [*cardinal(top).split(), name if top == 1 else {"half": "halves"}.get(name, f"{name}s")]
        if not unit:
            return out
        one = _unit(unit, None, one=True)
        return [*out, "of", "an" if one[0] in "aeio" or one.startswith("hour") else "a", *one.split()]
    if unit:
        if not (10 <= top < over and top % 10 == over % 10 == 0):
            raise Unspeakable(raw)
        return [*cardinal(top).split(), "or", *cardinal(over).split(), *_unit(unit, None, one=False).split()]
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
