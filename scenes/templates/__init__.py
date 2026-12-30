"""Scene templates by the name a brief uses for them. A template is a function (stage, segment, params)."""

from . import resultant_wave, takeaway, wave_pair

TEMPLATES = {
    "wave_pair": wave_pair.build,
    "resultant_wave": resultant_wave.build,
    "takeaway": takeaway.build,
}
