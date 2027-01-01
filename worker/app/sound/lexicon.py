"""What words.py knows by heart: units, signs, abbreviations, and words that do not sound the way they are written."""

from __future__ import annotations

import unicodedata

# --- units --------------------------------------------------------------------------------------

PREFIXES = {
    "E": "exa", "P": "peta", "T": "tera", "G": "giga", "M": "mega", "k": "kilo", "h": "hecto", "d": "deci", "c": "centi",
    "m": "milli", "µ": "micro", "u": "micro", "n": "nano", "p": "pico",
}  # fmt: skip
_BASES = {  # symbol: (one, many, prefixes in use); with a * it never stands without a prefix
    "Hz": ("hertz", "hertz", "kMGT"),
    "V": ("volt", "volts", "kmMµu"),
    "A": ("ampere", "amperes", "kmµun"),
    "W": ("watt", "watts", "kmMGTµu"),
    "Wh": ("watt hour", "watt hours", "kMGT"),
    "Wp": ("watt peak", "watts peak", "kMG"),
    "Ah": ("amp hour", "amp hours", "mk"),
    "VA": ("volt ampere", "volt amperes", "kM"),
    "J": ("joule", "joules", "kMGm"),
    "eV": ("electron volt", "electron volts", "mkMGT"),
    "cal": ("calorie", "calories", "k"),
    "N": ("newton", "newtons", "kMm"),
    "Nm": ("newton meter", "newton meters", "k"),
    "Pa": ("pascal", "pascals", "hkMGmµ"),
    "bar": ("bar", "bar", "m"),
    "psi": ("P S I", "P S I", ""),
    "atm": ("atmosphere", "atmospheres", ""),
    "s": ("second", "seconds", "mµunp"),
    "sec": ("second", "seconds", ""),
    "min": ("minute", "minutes", ""),
    "h": ("hour", "hours", ""),
    "hr": ("hour", "hours", ""),
    "hrs": ("hour", "hours", ""),
    "yr": ("year", "years", ""),
    "yrs": ("year", "years", ""),
    "m": ("meter", "meters", "kcdmµunp"),
    "Å": ("angstrom", "angstroms", ""),
    "ly": ("light year", "light years", ""),
    "AU": ("astronomical unit", "astronomical units", ""),
    "ft": ("foot", "feet", ""),
    "yd": ("yard", "yards", ""),
    "mi": ("mile", "miles", ""),
    "g": ("gram", "grams", "kmµu"),
    "t": ("ton", "tons", ""),
    "lb": ("pound", "pounds", ""),
    "lbs": ("pound", "pounds", ""),
    "oz": ("ounce", "ounces", ""),
    "mol": ("mole", "moles", "kmµun"),
    "l": ("liter", "liters", "mcdµu"),
    "L": ("liter", "liters", "mµu"),
    "cc": ("cubic centimeter", "cubic centimeters", ""),
    "K": ("kelvin", "kelvins", "m"),
    "Ω": ("ohm", "ohms", "kMm"),
    "S*": ("siemens", "siemens", "mµu"),
    "F": ("farad", "farads", "mµunp"),
    "H": ("henry", "henries", "mµun"),
    "C": ("coulomb", "coulombs", "mµun"),
    "T": ("tesla", "teslas", "mµu"),
    "lm": ("lumen", "lumens", "k"),
    "lx": ("lux", "lux", "k"),
    "cd": ("candela", "candelas", "m"),
    "dB": ("decibel", "decibels", ""),
    "dBA": ("decibel", "decibels", ""),
    "dBm": ("D B M", "D B M", ""),
    "rad": ("radian", "radians", "m"),
    "Sv": ("sievert", "sieverts", "mµu"),
    "Gy": ("gray", "grays", "mµu"),
    "Bq": ("becquerel", "becquerels", "kMGT"),
    "bit": ("bit", "bits", "kMGT"),
    "b*": ("bit", "bits", "kMGT"),
    "bps": ("bit per second", "bits per second", "kMGT"),
    "B*": ("byte", "bytes", "kMGTPE"),
    "iB*": ("bibyte", "bibytes", "KMGT"),
    "FLOPS": ("flop", "flops", "MGTPE"),
    "px": ("pixel", "pixels", ""),
    "MP": ("megapixel", "megapixels", ""),
    "ppi": ("pixel per inch", "pixels per inch", ""),
    "dpi": ("dot per inch", "dots per inch", ""),
    "fps": ("frame per second", "frames per second", ""),
    "ppm": ("part per million", "parts per million", ""),
    "rpm": ("revolution per minute", "revolutions per minute", ""),
    "mph": ("mile per hour", "miles per hour", ""),
    "kph": ("kilometer per hour", "kilometers per hour", ""),
    "hp": ("horsepower", "horsepower", ""),
    "°C": ("degree Celsius", "degrees Celsius", ""),
    "°F": ("degree Fahrenheit", "degrees Fahrenheit", ""),
    "°": ("degree", "degrees", ""),
    "%": ("percent", "percent", ""),
}
_BINARY = {"K": "ki", "M": "me", "G": "gi", "T": "te"}  # kibibyte, mebibyte, ...
UNITS = {
    prefix + symbol.rstrip("*"): (name + one, name + many)
    for symbol, (one, many, prefixes) in _BASES.items()
    for prefix in (*(() if symbol.endswith("*") else ("",)), *prefixes)
    for name in ((_BINARY if symbol == "iB*" else PREFIXES).get(prefix, ""),)
}
UNITS["KB"], UNITS["HP"], UNITS["″"] = UNITS["kB"], UNITS["hp"], ("inch", "inches")
UNITS["kgK"], UNITS["molK"] = ("kilogram kelvin",) * 2, ("mole kelvin",) * 2  # J/kgK
# Read as a unit also without a number in front. The others could be a letter, a name or a word.
CLEAR_UNITS = frozenset(
    "Hz kHz MHz GHz THz kV mV MV µV mA kA µA kW MW GW TW mW µW Wh kWh MWh GWh TWh mAh kVA kJ MJ GJ eV keV MeV GeV kN MN "
    "kPa MPa GPa hPa psi ms µs ns ps cm km mm µm nm pm kg mg µg ml mL kΩ MΩ mΩ Ω mF µF nF pF mH µH nH mT µT lm lx dB "
    "dBm kB MB GB TB PB kbit Mbit Gbit Tbit kbps Mbps Gbps Tbps mph rpm fps ppm ppi dpi ft lbs".split()
)

# --- signs --------------------------------------------------------------------------------------

SYMBOLS = {
    "=": "equals", "+": "plus", "−": "minus", "×": "times", "·": "times", "⋅": "times", "÷": "divided by",
    "<": "is less than", ">": "is more than", "≤": "is at most", "≥": "is at least", "≈": "is about", "≠": "is not",
    "±": "plus or minus", "√": "the square root of", "&": "and", "%": "percent", "∞": "infinity", "°": "degrees",
    "½": "one half", "⅓": "one third", "⅔": "two thirds", "¼": "one quarter", "¾": "three quarters", "→": "to",
}  # fmt: skip
SIGNS = {"-": "minus", "−": "minus", "+": "plus", "±": "plus or minus", "≈": "about", "~": "about"}  # of a number
RAISED = {c: str(i) for i, c in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")}
LOWERED = {ord(c): str(i) for i, c in enumerate("₀₁₂₃₄₅₆₇₈₉")}
GREEK = {
    unicodedata.lookup(f"GREEK SMALL LETTER {name}"): name.lower().replace("lamda", "lambda")
    for name in (
        "ALPHA BETA GAMMA DELTA EPSILON ZETA ETA THETA IOTA KAPPA LAMDA MU NU XI OMICRON PI RHO SIGMA TAU UPSILON "
        "PHI CHI PSI OMEGA"
    ).split()
} | {"Δ": "delta", "Σ": "sigma", "Φ": "phi", "Ψ": "psi", "Θ": "theta", "Λ": "lambda", "Γ": "gamma", "Π": "pi"}

# --- abbreviations ------------------------------------------------------------------------------

ABBREVIATIONS = {
    "e.g.": "for example", "i.e.": "that is", "vs.": "versus", "approx.": "approximately", "ca.": "about",
    "cf.": "compare", "etc.": "et cetera",
}  # fmt: skip
BEFORE_NUMBER = {"no.": "number", "nos.": "numbers", "fig.": "figure", "max.": "at most", "min.": "at least"}
TITLES = {"Dr.": "doctor", "Mr.": "mister", "Mrs.": "missis", "Ms.": "miz", "Prof.": "professor", "St.": "saint"}
# After "U.S." only these start a new sentence; anything else may belong to it, as in "the U.S. Navy".
STARTERS = frozenset(
    "The This That These Those It Its They We You He She But And So Now Then In On At For From With When If Why How "
    "What Where Who Yet Still Today Here There Not No Yes One Two Each Every Most Some All".split()
)

# --- words --------------------------------------------------------------------------------------

# How they sound, in a spelling for espeak. Capitals count.
SOUNDS = {
    "OLED": "oh-led", "AMOLED": "am-oh-led", "QLED": "Q led", "CMOS": "see-moss", "MOSFET": "moss-fet",
    "FinFET": "fin-fet", "SIM": "sim", "eSIM": "E sim", "NAND": "nand", "DRAM": "D ram", "SRAM": "S ram",
    "VRAM": "V ram", "RAM": "ram", "ROM": "rom", "RAID": "raid", "BIOS": "bye-oss", "CERN": "surn", "LIGO": "lye-go",
    "NASA": "nasa", "JAXA": "jaxa", "ISRO": "isro", "NATO": "nay-toe", "NOAA": "noah",
    "RADAR": "radar", "LASER": "laser", "SONAR": "sonar", "LIDAR": "lye-dar", "LiDAR": "lye-dar", "lidar": "lye-dar",
    "STEM": "stem", "CAD": "cad", "PET": "pet", "GIF": "gif", "JPEG": "jay-peg", "PNG": "P N G", "HEPA": "heppa",
    "IKEA": "eye-kee-uh", "NVIDIA": "en-vidia", "Nvidia": "en-vidia", "WIFI": "why-fye",
    "WiFi": "why-fye", "Wi-Fi": "why-fye", "wifi": "why-fye", "HVAC": "H vack", "IEEE": "I triple E", "IoT": "I O T",
    "PCIe": "P C I E", "NVMe": "N V M E", "LaTeX": "lay-tech", "GaN": "gallium nitride", "SiC": "silicon carbide",
    "GaAs": "gallium arsenide", "LiPo": "lye-poe", "Li-ion": "lithium ion", "LiFePO4": "lithium iron phosphate",
    "LFP": "L F P", "H.264": "H two sixty four", "H.265": "H two sixty five", "H.266": "H two sixty six",
    "sin": "sine", "cos": "cosine", "nth": "enth", "vs": "versus", "GUI": "gooey", "SaaS": "sass", "RISC": "risk",
    "CRISPR": "crisper", "GPT-4o": "G P T four O", "COVID": "covid", "LoRa": "lora", "NiMH": "nickel metal hydride", "MEMS": "mems",
}  # fmt: skip
# Written in capitals for stress, and read as words.
SAID_AS_WORD = frozenset(
    "all and any are both but can do down every for go good in is it less more must never no none not now of off on one "
    "only or out same six so stop ten than that the this three to too two up very wave why wrong yes you zero maglev "
    "we be if my as at by an was has had how who what when where then them they your our here there huge look free read "
    "wait half full real fast slow cold hot big old new best most much just like still even ever each will does did dont "
    "before after again always exactly nothing everything".split()
)
# Abbreviations of four and five letters with a vowel that really are spelled.
SPELLED = frozenset("HDMI ASML UEFI USAF ECMO".split())
# Short words that often follow a number. Another short word there is probably a unit without a rule.
SHORT_WORDS = frozenset(
    "a i to in at on by or as if so we he no up do go be my me of is it an am the and are but can did due end far few for "
    "get got had has her him his how its lay led let low lit may men new nor not now off old one our out own pay per put "
    "raw red run say see set she sit six ten too top try two use via was way who why yes yet you air arm axe axes bar "
    "bat bed bee bit box bug bus car cat cow cup cut day dog dot ear egg eye fan fin fly gap gas gun hen hip hit hop hub "
    "ice ink ion jar jet job key kid lab lap leg lid lot man map mat mix mug net nut oil owl pad pan pen pet pie pig pin "
    "pit pot rat ray rib rim rip rod row saw sea sky son sub sum sun tab tap tax tea tie tin tip toe ton toy tub van wet "
    "win zip pro max mini air act age aid aim art ask bad big dry fat fit fix fun hot law mid odd war log add all any ago amp kit big nit "
    "app web bot gym fee tag tip cam cog arc orb ohm era eon pod rig ram tug".split()
)
# With these a K behind a number means a thousand lines or columns of pixels.
SCREENS = frozenset(
    "screen screens video videos tv tvs display displays monitor monitors camera cameras resolution movie movies film "
    "films footage stream streams streaming panel panels content projector projectors image images picture pictures "
    "sensor sensors webcam gaming recording ultra".split()
)
SCREEN_LINES = {
    "360": "three sixty", "480": "four eighty", "720": "seven twenty", "1080": "ten eighty", "1440": "fourteen forty",
    "2160": "twenty one sixty", "4320": "forty three twenty",
}  # fmt: skip
# The number behind these names a product: a Boeing 787 is a "seven eighty seven".
PRODUCTS = frozenset(
    "boeing airbus rtx gtx rx geforce radeon ryzen threadripper core xeon snapdragon exynos dimensity porsche ferrari".split()
)
LABELS = frozenset("figure fig type part panel step phase class level section grade category cat lane gate".split())
MONTHS = "january february march april may june july august september october november december".split()
