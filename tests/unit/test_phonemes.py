"""The way from words to the letters of the voice model, with the real espeak-ng."""

import espeakng_loader
import pytest

from app.sound.phonemes import Espeak, phonemes
from app.sound.words import speak


@pytest.fixture(scope="module")
def espeak():
    return Espeak(espeakng_loader.get_library_path(), espeakng_loader.get_data_path())


def test_wave_a_is_not_wave_uh(espeak):
    sounds, starts = phonemes(speak("Wave A is a wave."), espeak)
    assert sounds == "wˈAv ˈA ɪz ə wˈAv."
    assert [sounds[i:].split()[0] for i in starts] == ["wˈAv", "ˈA", "ɪz", "ə", "wˈAv.", "."]


def test_only_letters_that_the_model_knows(espeak):
    from kokoro_onnx.config import DEFAULT_VOCAB

    for text in (
        "At 10,000 Hz the button is 0.62 mm away, not 50 cm.", "Do it better: a little later, in a second.",
        "Is the measure right? It isn't, and nothing changes!", "They arrive at a third of the usual noise level.",
    ):  # fmt: skip
        sounds, starts = phonemes(speak(text), espeak)
        assert set(sounds) <= set(DEFAULT_VOCAB), set(sounds) - set(DEFAULT_VOCAB)
        assert starts == sorted(starts)
        assert "ɹɹ" not in sounds


def test_a_hint_with_ay_sounds_like_day(espeak):
    sounds, _ = phonemes(speak("Fourier was right.", {"fourier": "foor-ee-ay"}), espeak)
    assert "A" in sounds.split(" wʌz")[0]
