import itertools
import time

import pytest

from app.captions import CAPTION_EM_PX, MAX_LINE_PX, build_cues, sentence_blocks, slowest_reading_speed, to_srt
from app.encode import to_ass
from app.models import ProductionBrief


def check(cues, end, font):
    assert cues[0].start >= 0
    assert cues[-1].end <= end + 1e-6
    assert all(a.end <= b.start + 1e-6 and a.start < a.end for a, b in itertools.pairwise(cues))
    assert all(font.width(line, CAPTION_EM_PX) <= MAX_LINE_PX for cue in cues for line in cue.lines)
    assert all(1 <= len(cue.lines) <= 2 for cue in cues)


def text_of(cues):
    return " ".join(line for cue in cues for line in cue.lines)


def test_narration_stays_in_its_scene(example, bold):
    cues = build_cues(ProductionBrief.model_validate(example), bold)
    check(cues, 28, bold)
    second = [c for c in cues if 12 - 1e-6 <= c.start < 22 - 1e-6]
    assert text_of(second) == example["scenes"][1]["narration"]


def test_script_is_used_when_no_scene_has_narration(small, brief, bold):
    cues = build_cues(brief, bold)
    check(cues, 5, bold)
    assert text_of(cues) == small["script"]


@pytest.mark.parametrize("letter", ["x", "W", "."])
def test_endless_word_is_split(small, bold, letter):
    small["script"] = letter * 200
    cues = build_cues(ProductionBrief.model_validate(small), bold)
    check(cues, 5, bold)
    assert text_of(cues).replace(" ", "") == small["script"]


def test_twelve_thousand_letters_do_not_block_the_queue(small, bold):
    small["script"] = "W" * 12_000
    began = time.monotonic()
    build_cues(ProductionBrief.model_validate(small), bold)
    assert time.monotonic() - began < 5


def test_no_word_is_left_alone_on_the_second_line(small, bold):
    small["script"] = "Noise cancelling is made of this."
    cues = build_cues(ProductionBrief.model_validate(small), bold)
    assert [cue.lines for cue in cues] == [("Noise cancelling", "is made of this.")]


def test_too_much_text_is_measurable(small, bold):
    small["script"] = "far too many words for so little time " * 20
    assert slowest_reading_speed(build_cues(ProductionBrief.model_validate(small), bold)) > 100


def test_srt_format(brief, bold):
    assert to_srt(build_cues(brief, bold)).startswith("1\n00:00:00,000 --> 00:00:0")


@pytest.mark.parametrize("text", [r"{\p1}m 0 0 l 100 0{\p0} drawing", r"line\Nbreak and {\fs400}huge \h space"])
def test_caption_text_cannot_carry_style_commands(small, bold, text):
    small["script"] = text
    cues = build_cues(ProductionBrief.model_validate(small), bold)
    events = [line for line in to_ass(cues).splitlines() if line.startswith("Dialogue:")]
    assert len(events) == len(cues)
    for event, cue in zip(events, cues, strict=True):
        assert "{" not in event
        assert event.count("\\") == len(cue.lines) - 1  # only our own line breaks


def test_other_spaces_and_hyphens_are_shown_as_the_usual_ones(small, bold):
    """The font has only those, and a language model likes the others."""
    small["script"] = "Noise\u2011free at 10\u202f000\u2009Hz and one\u2010off."
    assert bold.missing([small["script"]]) == []
    assert text_of(build_cues(ProductionBrief.model_validate(small), bold)) == "Noise-free at 10 000 Hz and one-off."


def test_missing_letters_are_named(bold):
    assert bold.missing(["Plain text, 180\u00b0", "\u03bb = 3.4 m"]) == []
    assert bold.missing(["a\x00b\ufeff\u200b"]) == ["\x00", "\u200b", "\ufeff"]
    assert bold.missing(["wave \U0001f30a", "\u6ce2"]) == ["\u6ce2", "\U0001f30a"]


@pytest.mark.parametrize(
    "kept",
    ["1.46 ms.", "99.7 %", "5–10 kW", "× 230 V", "± 5 %", "≈ 0.5 m", "−325 V", "50 cm", "180 degrees", "1,000 Hz"],
)
def test_a_number_stays_with_its_unit(kept, bold):
    """Wherever the line ends: the words before it are made longer and longer."""
    for filler in range(1, 40):
        sentence = f"{'i' * filler} and then it takes about {kept} until the next one comes"
        blocks = sentence_blocks(sentence, bold, glue=True)
        assert any(kept in line for block in blocks for line in block), blocks
        assert " ".join(line for block in blocks for line in block) == sentence
        assert all(bold.width(line, CAPTION_EM_PX) <= MAX_LINE_PX for block in blocks for line in block)


def test_silent_films_keep_their_captions(bold):
    def torn(glue: bool) -> int:
        texts = [f"{'i' * n} and then it takes about 1.46 ms until the next one comes" for n in range(1, 40)]
        found = [sentence_blocks(text, bold, glue=glue) for text in texts]
        return sum(line.endswith("1.46") for blocks in found for block in blocks for line in block)

    assert torn(glue=False) > 0
    assert torn(glue=True) == 0


def test_no_caption_is_left_with_one_word(bold):
    """A short word alone after a full caption flashes by."""
    for sentence in (
        "Why can't your headphones cancel high notes?",
        "That takes the sound about 1.46 ms until it gets to the other side of the room.",
        "Is wave A the tone that everybody knows from the test of an old television set?",
    ):
        blocks = sentence_blocks(sentence, bold, glue=True)
        assert " ".join(line for block in blocks for line in block) == sentence
        assert len(blocks) == len(sentence_blocks(sentence, bold))
        assert all(len(" ".join(block).split()) > 1 for block in blocks)
