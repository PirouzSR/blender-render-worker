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
    ("text", "expected"),
    [
        # "No." is an answer, a number only in front of digits
        ("No.", "No."),
        ("Say no.", "Say no."),
        ("See no. 5 and fig. 2.", "See number five and figure two."),
        ("St. Louis is near.", "Saint Louis is near."),
        ("It opens at 5 p.m.", "It opens at five P M."),
        # units
        ("It stores 5,000 mAh.", "It stores five thousand milliamp hours."),
        ("Use 100 uF for 10 us.", "Use one hundred microfarads for ten microseconds."),
        ("At 200 psi and 5 mph.", "At two hundred P S I and five miles per hour."),
        ("It is 6 ft, 10 lbs.", "It is six feet, ten pounds."),
        ("60 fps at 5 Mbps.", "Sixty frames per second at five megabits per second."),
        ("It has 8 GB and 5 GBs.", "It has eight gigabytes and five gigabytes."),
        ("A 48 MP sensor at -20 dBm.", "A forty eight megapixel sensor at minus twenty D B M."),
        ('A 6.7" screen.', "A six point seven inch screen."),
        (
            'A 6.7" OLED screen and a 12 V DC motor.',
            "A six point seven inch oh-led screen and a twelve volt D C motor.",
        ),
        ('He said "it is 5" and left.', "He said it is five and left."),
        ("It is 5 in wide.", "It is five inches wide."),
        ("Only 0.3 W/mK.", "Only zero point three watts per meter kelvin."),
        ("Only 0.3 W/(m·K).", "Only zero point three watts per meter kelvin."),
        ("It takes 4,186 J/(kg·K).", "It takes four thousand one hundred eighty six joules per kilogram kelvin."),
        ("A torque of 5 N·m.", "A torque of five newton meters."),
        (
            "Speed in km/h or m/s, area in cm².",
            "Speed in kilometers per hour or meters per second, area in square centimeters.",
        ),
        ("It pulls 9 g.", "It pulls nine G."),
        ("It weighs 9 g.", "It weighs nine grams."),
        # pixels or a temperature
        ("A 4K screen and an 8K TV.", "A four K screen and an eight K T V."),
        ("Cooled to 4K it stops.", "Cooled to four kelvins it stops."),
        ("At 4 K it is liquid.", "At four kelvins it is liquid."),
        # times
        ("In the 1960s it flew.", "In the nineteen sixties it flew."),
        ("The 60s and the '90s.", "The sixties and the nineties."),
        ("After 60s it ends.", "After sixty seconds it ends."),
        ("At 5 pm it rings.", "At five P M it rings."),
        ("A gap of 5 pm.", "A gap of five picometers."),
        ("On May 5, 1969.", "On May five, nineteen sixty nine."),
        # powers, fractions and formulas
        ("There are 6×10²³ of them.", "There are six times ten to the twenty three of them."),
        ("Only 10⁻³ is left.", "Only ten to the minus three is left."),
        ("It takes 10⁻³ s at 10⁶ V.", "It takes ten to the minus three seconds at ten to the six volts."),
        ("That is 6×10²³ Hz or 10² m.", "That is six times ten to the twenty three hertz or ten squared meters."),
        (
            "It has 10⁶ m/s, and x² V is no unit.",
            "It has ten to the six meters per second, and X squared V is no unit.",
        ),
        ("E = mc² is true.", "E equals M C squared is true."),
        ("F = ma and V = IR.", "F equals M A and V equals I R."),
        ("I = V/R at λ/4.", "I equals V over R at lambda over four."),
        ("At 50/60 Hz.", "At fifty or sixty hertz."),
        ("It is 1/2 m long.", "It is one half of a meter long."),
        ("Version 1.2.3 is out.", "Version one point two point three is out."),
        ("CO₂ and H₂O.", "C O two and H two O."),
        # names
        ("A Boeing 787-9 and an A380.", "A Boeing seven eighty seven dash nine and an A three eighty."),
        ("The RTX 5090 at 1080p.", "The R T X fifty ninety at ten eighty P."),
        ("OLED, CMOS, SIM, NAND and DRAM.", "Oh-led, see-moss, sim, nand and D ram."),
        ("CERN's ring and two OLEDs.", "Surn's ring and two oh-leds."),
        ("OpenAI, SpaceX and NaCl.", "Open A I, Space X and N A C L."),
        ("Three LEDs and 5 GPUs.", "Three L E D's and five G P U's."),
        # the height is a value, so the sign is the verb
        ("50 cm ≈ 1/2 a wave.", "Fifty centimeters is about one half a wave."),
        ("It takes ≈ 5 ms.", "It takes about five milliseconds."),
    ],
)
def test_reads_what_technology_is_written_with(text, expected):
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
        ("A gets smaller, B grows.", [0]),
        ("A turns into B.", [0]),
        ("A hits zero.", [0]),
        ("A peaks here.", [0]),
        ("A doubled.", [0]),
        ("A's height stays.", [0]),
        ("A lens bends light.", []),
        ("A sports car stops.", []),
        ("A physics trick works.", []),
        ("A delayed wave comes.", []),
    ],
)
def test_tells_the_letter_a_from_the_article(text, letters):
    """ "Wave A" must not become "wave uh"."""
    words = [word for word in speak(text) if not word.mark]
    assert [i for i, word in enumerate(words) if word.letter] == letters


@pytest.mark.parametrize(
    ("text", "sign"),
    [
        ("It is 1,5 high.", "1,5"),
        ("At 10:30 it stops.", "10:30"),
        ("Take x^2 now.", "^"),
        ("5 * 3", "*"),
        ("At 5 khz it stops.", "5 khz"),
        ("It takes 5 KW.", "5 KW"),
        ("It makes 300 qps.", "300 qps"),
        ("It has 5M users.", "5M"),
        ("It is 20 C now.", "20 C"),
        ("The ratio is 7/3 V.", "7/3 V"),
        ("The base is ₇3 here.", "₇"),
    ],
)
def test_names_what_it_cannot_say(text, sign):
    """Above all a unit behind a number must not slip through as some word."""
    with pytest.raises(Unspeakable) as error:
        speak(text)
    assert sign in str(error.value)


def test_names_what_may_sound_wrong():
    doubts = []
    speak("TESLA sold 200 foo of it, and LEDs, and HDMI.", doubts=doubts)
    assert doubts == ['"TESLA" is read letter by letter', '"200 foo" is read with the word "foo"']
    speak("TESLA again.", {"tesla": "tesla"}, doubts := [])
    assert doubts == []


def test_hints_replace_whole_words_only():
    hints = {"fourier": "foor-ee-ay", "sin": "sine"}
    assert spoken(speak("Fourier's sin is no sinus.", hints)) == "Foor-ee-ay's sine is no sinus."


def test_words_keep_their_place_in_the_caption():
    """ "0.62 %" is two words in the caption and five in the ear."""
    words = speak("Only 0.62 % is left.")
    assert [(w.text, w.source) for w in words] == [
        ("Only", 0), ("zero", 1), ("point", 1), ("six", 1), ("two", 1), ("percent", 1), ("is", 3), ("left", 4), (".", 4),
    ]  # fmt: skip


@pytest.mark.parametrize(
    "parts",
    [
        ["It is approx. 5 m long.", "Then it ends."],
        ["Is it magic?", "No.", "It is a wave."],
        ["Is it magic?", "No.", "3 waves do it."],
        ["Say no.", "Then go."],
        ["See no. 5.", "It is 0.1 ms.", "Now it is silent."],
        ["It takes 5 min.", "3 people wait."],
        ["Dr. Ohm lived in the U.S. Army camp in the U.S.", "The rest is known."],
        ["It rings at 5 p.m. daily.", "It stops at 6 p.m.", "Then it waits."],
        ['He asks "Why?" and leaves.', 'She asks "How?"', "Nobody knows."],
        ["Waves, light etc. do it.", "Sound, light etc.", "All of it."],
    ],
)
def test_finds_the_ends_of_sentences(parts):
    assert sentences(" ".join(parts)) == parts
