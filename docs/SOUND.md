# Sound

A brief with an `audio` object gives a film with a voice, music, tones and small effects. Without it the film is
silent, exactly as before 0.3.0. The fields are in the [API guide](API.md#sound); this page says how it works and why.

Everything runs on the processor, inside the container, without a network. Nothing is recorded or downloaded for a
film: the voice is a model in the image, and all other sounds are calculated.

## Order

1. **Read.** Numbers, units and signs become words. Signs and units without a rule are refused before the job is
   accepted; words that may be read wrongly become a warning.
2. **Speak.** Every sentence becomes a sound file with its exact length.
3. **Fix the times.** Scenes, captions, the change in the picture, tones and effects get their moments from the
   speech.
4. **Mix**, and check the mix as the finished film will be checked. A film that is too quiet fails here, after seconds.
5. **Render** the picture with these times.
6. **Encode, check.**

Speech comes before the picture, because the picture follows the voice. Speech, times and mix stay in `audio/` in the
job folder with their checksums. A restart uses them again and makes nothing twice.

| File in `audio/` | Content |
|---|---|
| `request.json` | what is said, word by word |
| `scene01_01.wav` … `speech.json` | the sentences and their lengths |
| `timeline.json` | every moment of the film; the picture and the mixer both read it |
| `mix.wav`, `voice.wav`, `mix.json` | the finished sound, the voice alone, their loudness |

## Times

- **Opening.** The stroke of a pencil sounds with the first picture, and the first curves are drawn during the first
  0.7 s. The first word comes after 0.24 s, without effects after 0.12 s. A film about sound that does not begin with a
  tone begins with a moment of its first tone, which stops when the voice starts. A warning says so when neither the
  first nor the second sentence is a question: questions keep people watching.
- **Wave B.** In the first wave scene of a film, B comes in with the sentence that names it, unless an earlier sentence
  speaks of two waves already.
- **The change.** What a scene shows changes with the sentence that names the change, and the change is over before the
  last sentence of the scene starts. So the voice never states a result that the picture does not show yet. The worker
  takes the first sentence with a word such as *becomes*, *late*, *shift* or *grows*, else the last but one. If only the
  last sentence names the change, it happens inside that sentence. `change_sentence` overrides the choice.
- **Tones.** In a scene with a tone, wave A is seen and heard alone for 0.75 s, then wave B comes in, then the voice
  starts. The change begins with the last words of its sentence, and most of it, at least a second, happens while nobody
  speaks. Then the result sounds alone for half a second or more.
- **Lists.** The points and the caveat of a takeaway appear while the voice speaks, each with its own sentence when
  there are as many sentences as points.
- **Length.** A scene ends about 0.7 s after its last word and not when the time in the brief is over; the last one
  stays until its caveat can be read. `"tighten": false` keeps the lengths of the brief. If a text does not fit, the
  voice gets up to 6 % faster; if that is not enough, the scene gets longer and a warning says so. A film that would
  pass 90 s fails before it is rendered.
- **Captions.** A caption appears when its first word is spoken and stays until the next one, if that comes within 1.6 s.
  A number and its unit stay on one line, and a long sentence is split into captions of about the same length.

## Voice

Kokoro-82M v1.0 with the speaker `af_heart`, through kokoro-onnx. espeak-ng turns the words into sounds.

- `worker/app/sound/words.py` reads numbers (`1,000`, `0.62`, `1/3`, `2nd`, `1969`, `1990s`, `5–10`, `10²³`), signs
  (`=`, `×`, `±`, `≈`, `°`, `%`), units with their prefixes (`kHz`, `mm`, `µs`, `mAh`, `m/s²`, `W/(m·K)`), short formulas
  (`E = mc²`), names such as `4K` and `787-9`, and Greek letters. "Wave A" is the letter, "a wave" is not. "No." is an
  answer, "No. 5" is a number. The lists are in `lexicon.py`.
- It refuses what it cannot read: a sign without a rule, such as `10:30`, and letters behind a number that are no unit
  it knows, such as `5 khz` or `300 qps`. The error names them.
- It cannot know everything. Capitals that might be a word (`NAVE`) and unusual words are spoken as well as possible, and
  a warning of the job names them.
- `pronunciations` in the brief give a word another spelling for the ear: `{"word": "Fourier", "say": "foor-ee-ay"}`.
- The sentences of a scene are spoken in one breath and then cut apart, because this gives them their melody.
- A sentence that is too long for the model, such as a row of large numbers, is spoken in several breaths.
- The voice runs as a program of its own with a time limit (`SPEECH_TIMEOUT_SECONDS`; a quarter of it without a sign of
  life is enough) and gets a second attempt.

## Tones

`tone_hz` makes the two waves of a scene audible. Sample by sample the tone uses the same phase, the same heights and
the same share of wave B as the picture: `a sin(wt) + g b sin(wt + p)`. So the ear gets the number that the picture
shows, and the quality check measures it in the finished file.

- Below 300 Hz a phone plays next to nothing. There the tone is a hum with odd overtones up to 800 Hz, each of them
  late by the same **time**. Even overtones are left out: half a wave late has to be the same as upside down.
- A delay hits overtones harder than the tone itself, as in reality. A hum that is slightly late therefore keeps a
  little more of its overtones than the number in the picture says; the number is that of the lowest tone.
- One wave alone has nearly the same loudness in every scene: -28.5 LUFS up to 1 kHz, falling to -34 LUFS at 16 kHz for
  comfort. So scenes can be compared by ear: 62 % left is softer than one wave, doubled is louder, also in different
  scenes.
- Music and effects are silent while a tone is heard.

## Effects

A few sounds of pencil and paper: a clear stroke at the start, a turned page between scenes without tones, a soft hit when a change
reaches its end, a tick for each point of a list and a felt pen for its caveat. They step back while somebody speaks.

## Music

Every film gets a piece of its own, composed by `worker/app/sound/music.py` from its `job_id`: a new tune over chords
and rhythms of one of six moods, in a key and tempo of its own. No recording, no sample and no foreign melody is in
it.

| Mood | Character | Beats per minute |
|---|---|---|
| `notebook` | relaxed and warm, a little swing | about 90 |
| `pulse` | straight ahead, something is being built | about 112 |
| `glass` | clear and curious | about 100 |
| `clockwork` | busy and exact | about 120 |
| `dusk` | slow and wide | about 82 |
| `sunrise` | bright and friendly | about 106 |

`auto` picks one of them by the `job_id`. The bars are laid so that the music lifts at the key moment, and
it ends with the film. The key moment is in the scene that `key_scene` names. Without it, it is where the sum of two
waves disappears or changes most, and in a film without such a scene the start of the last one. The same `job_id`, mood and times give the same piece again.

**Tracks from a library** are not supported yet. Their place would be next to `compose` in `music.py`: something that
gives a stereo sound of the length of the film and a description, with an entry in `assets/manifest.json` for the
licence.

## Made for a phone

- Voice: high-pass at 100 Hz, less at 350 Hz, more at 2.8 kHz, then two de-essers, for 4.8 to 12 kHz and once more for
  7.5 to 12.5 kHz, because this voice has strong S sounds.
- Music: 16 LU below the voice while somebody speaks, with little between 1 and 4 kHz, where consonants are.
- Nothing that matters lies below 200 Hz only. Everything survives in mono.
- -14 LUFS and at most -1.5 dBTP in the finished file, 48 kHz AAC. The level is set by one gain for the whole film.
  In a film with little speech the music between the sentences, which counts as well, is lowered step by step or, in
  long pauses, raised, until the whole film has its loudness.
  The dynamic mode of FFmpeg's `loudnorm` is not used: it would make a tone louder that the picture shows getting
  smaller.

## Checks

The mix is checked before the render and the finished file after it. Both fail the film when loudness or true peak are wrong, samples clip, a
sentence is missing, the voice is more than 20 ms away from its place, music stops for more than 2.5 s, or a tone does
not have the height that the picture shows, measured where nobody speaks. It warns when the voice hardly stands out on a calculated phone
loudspeaker.

It cannot hear whether a word is pronounced well. Listen to new words before you publish.

## Rights

The music, the tones and the effects are results of this program and belong to the person who runs it, like the
pictures. The voice model is under Apache-2.0, which allows commercial use and asks for no credit in the video. See
[third-party notices](../THIRD_PARTY_NOTICES.md). Platforms may ask you to declare a synthetic voice; their rules
decide.
