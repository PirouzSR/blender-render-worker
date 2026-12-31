"""Numbers, units and signs have to be spoken as an engineer would read them aloud."""

import pytest

from app.sound.words import Unspeakable, sentences, speak, spoken


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The height is 1.41 times larger.", "The height is one point four one times larger."),
        ("Only 0.62 % is left.", "Only zero point six two percent is left."),
        ("At 1,000 Hz it is loud.", "At one thousand hertz it is loud."),
        ("At 10 000 Hz it hurts.", "At ten thousand hertz it hurts."),
        ("A hum of 100 Hz.", "A hum of one hundred hertz."),
        ("It turns 180 degrees.", "It turns one hundred eighty degrees."),
        ("It turns 180°.", "It turns one hundred eighty degrees."),
        ("It is 0.1 ms late.", "It is zero point one milliseconds late."),
        ("A gap of 50 cm.", "A gap of fifty centimeters."),
        ("A gap of 1 mm.", "A gap of one millimeter."),
        ("It takes 3 kW.", "It takes three kilowatts."),
        ("From 230 V to 5 A.", "From two hundred thirty volts to five amperes."),
        ("After 10 µs it is over.", "After ten microseconds it is over."),
        ("After 10 μs it is over.", "After ten microseconds it is over."),  # the Greek letter instead of the sign
        ("A × B = 2", "A times B equals two."),
        ("It is 2x as high.", "It is two times as high."),
        ("Built in 1969.", "Built in nineteen sixty nine."),
        ("The 3rd harmonic.", "The third harmonic."),
        ("Fall at 9.81 m/s².", "Fall at nine point eight one meters per second squared."),
        ("A 12 V battery and a 90° turn.", "A twelve volt battery and a ninety degree turn."),
        ("A 5-mm drill at 343 m/s.", "A five millimeter drill at three hundred forty three meters per second."),
        ("The 12 V of a battery.", "The twelve volts of a battery."),
        ("It runs 24/7.", "It runs twenty four seven."),
        ("It is ~5 m away.", "It is about five meters away."),
        ("It is approx. 5 m away.", "It is approximately five meters away."),
    ],
)
def test_reads_numbers_units_and_signs(text, expected):
    assert spoken(speak(text)) == expected


@pytest.mark.parametrize(
    ("text", "letters"),
    [
        ("Wave A is noise.", [1]),
        ("Now A is that sum.", [1]),
        ("A and B are two of them.", [0]),
        ("A plus B is zero.", [0]),
        ("A power line carries three currents.", []),
        ("A fourth wire carries the rest.", []),
        ("A low hum still cancels.", []),
        ("Say it is a tenth of a wave.", []),
    ],
)
def test_tells_the_letter_a_from_the_article(text, letters):
    """ "Wave A" must not become "wave uh"."""
    words = [word for word in speak(text) if not word.mark]
    assert [i for i, word in enumerate(words) if word.letter] == letters


@pytest.mark.parametrize(
    ("text", "sign"),
    [("It is 1,5 high.", "1,5"), ("At 10:30 it stops.", "10:30"), ("Take x^2 now.", "^"), ("5 * 3", "*")],
)  # fmt: skip
def test_names_what_it_cannot_say(text, sign):
    with pytest.raises(Unspeakable) as error:
        speak(text)
    assert sign in str(error.value)


def test_hints_replace_whole_words_only():
    hints = {"fourier": "foor-ee-ay", "sin": "sine"}
    assert spoken(speak("Fourier's sin is no sinus.", hints)) == "Foor-ee-ay's sine is no sinus."


def test_words_keep_their_place_in_the_caption():
    """ "0.62 %" is two words in the caption and five in the ear."""
    words = speak("Only 0.62 % is left.")
    assert [(w.text, w.source) for w in words] == [
        ("Only", 0), ("zero", 1), ("point", 1), ("six", 1), ("two", 1), ("percent", 1), ("is", 3), ("left", 4), (".", 4),
    ]  # fmt: skip


def test_an_abbreviation_does_not_end_a_sentence():
    assert sentences("It is approx. 5 m long. Then it ends.") == ["It is approx. 5 m long.", "Then it ends."]
