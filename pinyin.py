"""Create an offline Pinyin line for simplified Chinese."""

import re

from pypinyin import Style, lazy_pinyin


_PUNCTUATION = r"[，。！？、,.!?;；:：）)]"


def pinyin_line(text: str) -> str:
    parts = lazy_pinyin(text, style=Style.TONE, tone_sandhi=True)
    line = " ".join(part for part in parts if part.strip())
    return re.sub(rf"\s+({_PUNCTUATION})", r"\1", line)
