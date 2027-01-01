"""Words become the sound letters that the voice model was trained with.

espeak-ng says how a word sounds. Its library is called directly: the usual wrapper copies it to the temporary folder
first, and a container that forbids programs there (tmpfs with noexec, Docker's default) could not load it.
The table from espeak to the letters of the model was published by the maker of the model: misaki, Apache-2.0,
https://github.com/hexgrad/misaki (EN_PHONES.md and espeak.py).
"""

from __future__ import annotations

import ctypes
import re
from collections.abc import Sequence

from .words import Word

_UTF8, _IPA, _TIE = 1, 0x02, 0x80
_SYNCHRONOUS = 0x02
_FROM_ESPEAK = sorted(
    {
        "\u0303": "", "a^ɪ": "I", "a^ʊ": "W", "d^ʒ": "ʤ", "e": "A", "e^ɪ": "A", "r": "ɹ", "t^ʃ": "ʧ", "x": "k",
        "ç": "k", "ɐ": "ə", "ɔ^ɪ": "Y", "ə^l": "ᵊl", "ɚ": "əɹ", "ɬ": "l", "ʔ": "t", "ʔn": "tᵊn",
        "ʔn\u0329": "tᵊn", "ʔˌn\u0329": "tᵊn", "ʲ": "", "ʲo": "jo", "ʲə": "jə",
    }.items(),
    key=lambda pair: -len(pair[0]),
)  # fmt: skip
_AMERICAN = (("o^ʊ", "O"), ("ɜːɹ", "ɜɹ"), ("ɜː", "ɜɹ"), ("ɪə", "iə"), ("ː", ""), ("o", "ɔ"), ("ɾ", "T"), ("^", ""))
# How to write what espeak would read in another way. "ay" alone would sound like "eye".
_RESPELLED = {"ay": "eigh"}


class Espeak:
    def __init__(self, library: str, data: str, language: str = "en-us") -> None:
        self._library = ctypes.CDLL(library)
        if self._library.espeak_Initialize(_SYNCHRONOUS, 0, data.encode(), 0) <= 0:
            raise RuntimeError("espeak-ng does not start")
        if self._library.espeak_SetVoiceByName(language.encode()) != 0:
            raise RuntimeError(f"espeak-ng has no language {language}")
        self._say = self._library.espeak_TextToPhonemes
        self._say.restype = ctypes.c_char_p
        self._say.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]

    def __call__(self, text: str) -> str:
        rest, out = ctypes.pointer(ctypes.c_char_p(text.encode())), []
        while rest.contents.value is not None:
            out.append((self._say(rest, _UTF8, _IPA | _TIE | ord("^") << 8) or b"").decode())
        return " ".join(out)


def for_model(espeak_letters: str) -> str:
    text = " ".join(espeak_letters.split())
    for old, new in _FROM_ESPEAK:
        text = text.replace(old, new)
    text = re.sub(r"(\S)\u0329", r"ᵊ\1", text).replace("\u0329", "")
    for old, new in _AMERICAN:
        text = text.replace(old, new)
    return text.replace("əɹɹ", "əɹ")  # the table doubles the r in "arrive"


def _spelling(word: Word) -> str:
    if word.letter:
        return f"eigh{word.text[1:]}"  # also in "A's"
    return "-".join(_RESPELLED.get(part.lower(), part) for part in word.text.split("-"))


def phonemes(words: Sequence[Word], espeak: Espeak) -> tuple[str, list[int]]:
    """The sound letters of a sentence, and for every word the place where it starts in them.

    espeak joins short words, "of the" becomes one. So the place of a word is found by counting the groups that the
    words before it make on their own.
    """
    text, starts, phrase = "", [], []

    def close(mark: str) -> None:
        nonlocal text, phrase
        if phrase:
            groups = for_model(espeak(" ".join(phrase))).split()
            begin = len(text) + bool(text)
            places = [begin + sum(len(g) + 1 for g in groups[:i]) for i in range(len(groups))]
            for i in range(len(phrase)):
                before = len(espeak(" ".join(phrase[:i])).split()) if i else 0
                starts.append(places[min(before, len(places) - 1)])
            text += (" " if text else "") + " ".join(groups)
        text += mark
        phrase = []

    for word in words:
        if word.mark:
            close(word.text)
            starts.append(len(text) - 1)
        else:
            phrase.append(_spelling(word))
    close("")
    return text, starts
