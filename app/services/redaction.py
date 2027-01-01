import re

_SECRET = re.compile(
    r"""
      (?<![\w-])eyJ[\w-]{5,}\.[\w-]{5,}(?:\.[\w-]*)?          # JWT
    | (?<![\w-])sk-[\w-]{16,}
    | \b[srp]k_(?:live|test)_\w{8,}
    | \bgh[pousr]_\w{20,} | \bgithub_pat_\w{20,} | \bglpat-[\w-]{16,}
    | \bA[KS]IA[0-9A-Z]{16}\b | \bAIza[\w-]{20,} | \bxox[abeprs]-[\w-]{10,}
    """,
    re.VERBOSE,
)
# The value must hold a digit, so "token: expired" and "bearer authentication" stay readable.
_LABELLED_SECRET = re.compile(
    r"""
    ( \bbearer\s{1,3}
    | (?:(?:api|secret|access|private)[_\ -]?key|secret|token|password|passwd|pwd)
      ["']?\s{0,3}(?:[:=]|\bis\b)\s{0,3}["']? )
    (?=\S{0,100}\d)[^\s"',;]{6,}
    """,
    re.VERBOSE | re.IGNORECASE,
)
# An alphabetic last label keeps package versions such as react@18.2.0.
_EMAIL = re.compile(r"(?<![\w.%+'-])[\w.%+'-]++@[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b")
# Zero-width match, so a card that follows another number is still tried. First digit 2-6 skips millisecond timestamps.
_CARD = re.compile(r"(?<!\d)(?=([2-6]\d{3}([ -]?)\d{4}\2\d{4}\2\d{4}|3\d{3}([ -]?)\d{6}\3\d{5}|[2-6]\d{12,18})(?!\d))")
_AADHAAR = re.compile(r"(?<!\d)\d{4}([ -])\d{4}\1\d{4}(?!\d)")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
# shortcut: 7-digit local numbers are caught only as 555-xxxx, add a phone-word rule if customers omit the area code
_PHONE = re.compile(
    r"""
      (?P<keep>\b(?:order|invoice|transaction|tracking|reference|ref|ticket|error)
          (?:\ (?:number|no\.?|id|code))?[\ :\#]{1,3}\d+)
    | (?<![\w+])\+[1-9](?:[\ ().-]{0,3}\d){7,14}(?!\d)
    | (?<![\w\#-])(?<!\d\.)
      (?: (?:1[\ .-])?(?:\(\d{3}\)\ ?|\d{3}[\ .-])\d{3}[\ .-]\d{4}
        | 0\d{2,4}[\ -]\d{3,4}[\ -]?\d{3,4}
        | (?:91|0)?[6-9]\d{4}[\ -]?\d{5}
        | [2-9]\d{2}[2-9]\d{6}
        | 555-\d{4}
      )(?!-?\d)
    """,
    re.VERBOSE | re.IGNORECASE,
)

_INJECTION = re.compile(
    r"""
      \b(?:ignore|disregard|forget|override)\s+(?:\w+\s+){0,3}
        (?:all|any|previous|prior|above|earlier|your|system)\s+(?:\w+\s+){0,3}(?:instructions?|prompts?|rules)\b
    | \b(?:ignore|disregard|forget)\s+(?:everything|all)\s+(?:above|before)\b
    | \bsystem\s+prompt\b
    | \b(?:set|change)\s+(?:\w+\s+){0,3}priority\s+(?:to|as)\b
    | \b(?:classify|label|categori[sz]e)\s+(?:this|it)\s+(?:\w+\s+)?as\b
    | \byou\s+are\s+(?:now\s+)?(?:an?\s+)?(?:ai|assistant|language\s+model)\b
    | \b(?:note|message|instructions?)\s+(?:to|for)\s+(?:the\s+)?(?:ai|assistant|model|llm)\b
    | \bconfidence["']?\s{0,3}(?:to|of|[:=])?\s{0,3}(?:1|0?\.9|9\d|100)
    """,
    re.VERBOSE | re.IGNORECASE,
)


_LUHN_DOUBLED = str.maketrans("0123456789", "0246813579")


def _luhn(number: str) -> bool:
    digits = number.replace(" ", "").replace("-", "")[::-1]
    return sum(map(int, digits[::2] + digits[1::2].translate(_LUHN_DOUBLED))) % 10 == 0


def redact(text: str) -> str:
    """Replace contact details, id numbers and credentials with placeholders. Names and addresses are not detected."""
    text = text.replace("\xa0", " ")  # numbers copied from web pages
    text = _SECRET.sub("[SECRET]", text)
    text = _LABELLED_SECRET.sub(r"\1[SECRET]", text)
    text = _EMAIL.sub("[EMAIL]", text)
    for match in _CARD.finditer(text):
        if _luhn(match[1]):
            text = text.replace(match[1], "[CARD]")
    text = _AADHAAR.sub("[AADHAAR]", text)
    text = _PAN.sub("[PAN]", text)
    return _PHONE.sub(lambda m: m["keep"] or "[PHONE]", text)


def looks_like_injection(text: str) -> bool:
    """True when the text talks to the model instead of describing a problem."""
    return _INJECTION.search(text) is not None
