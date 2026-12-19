"""Build Japanese reading annotations with the offline Janome lexicon."""

import threading

from janome.tokenizer import Tokenizer


_KANJI_RANGES = ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF))
_tokenizer = None
_tokenizer_lock = threading.Lock()


def _has_kanji(text: str) -> bool:
    return any(start <= ord(char) <= end for char in text for start, end in _KANJI_RANGES)


def _to_hiragana(text: str) -> str:
    return "".join(
        chr(ord(char) - 0x60) if 0x30A1 <= ord(char) <= 0x30F6 else char
        for char in text
    )


def _annotated_token(surface: str, reading: str) -> list[tuple[str, str | None]]:
    if not _has_kanji(surface) or reading == "*":
        return [(surface, None)]
    reading = _to_hiragana(reading)
    start = 0
    while start < len(surface) and 0x3041 <= ord(surface[start]) <= 0x3096:
        start += 1
    end = len(surface)
    while end > start and 0x3041 <= ord(surface[end - 1]) <= 0x3096:
        end -= 1
    prefix, suffix = surface[:start], surface[end:]
    if not reading.startswith(prefix) or (suffix and not reading.endswith(suffix)):
        return [(surface, reading)]
    middle_reading = reading[start : len(reading) - len(suffix) if suffix else None]
    if not middle_reading:
        return [(surface, reading)]
    parts = []
    if prefix:
        parts.append((prefix, None))
    parts.append((surface[start:end], middle_reading))
    if suffix:
        parts.append((suffix, None))
    return parts


def furigana_segments(text: str) -> list[tuple[str, str | None]]:
    global _tokenizer
    with _tokenizer_lock:
        if _tokenizer is None:
            _tokenizer = Tokenizer()
        tokens = [(token.surface, token.reading) for token in _tokenizer.tokenize(text)]

    segments = []
    cursor = 0
    for surface, reading in tokens:
        position = text.find(surface, cursor)
        if position < 0:
            return [(text, None)]
        if position > cursor:
            segments.append((text[cursor:position], None))
        segments.extend(_annotated_token(surface, reading))
        cursor = position + len(surface)
    if cursor < len(text):
        segments.append((text[cursor:], None))
    return segments


def format_furigana(text: str) -> str:
    return "".join(
        f"{surface}({reading})" if reading else surface
        for surface, reading in furigana_segments(text)
    )
