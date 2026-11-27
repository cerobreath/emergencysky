from __future__ import annotations

import re
import unicodedata

_APOS = str.maketrans({"’": "'", "ʼ": "'", "`": "'", "´": "'", "‘": "'"})
_ZW = re.compile(r"[​-‏⁠﻿⁦-⁩]")

_FOOTERS = [
    re.compile(r"🟢\s*підписатись.*", re.S | re.I),
    re.compile(r"[•·]\s*підписатись.*", re.S | re.I),
    re.compile(r"🔺\s*НАШ ЧАТ.*", re.S),
    re.compile(r"⏺\s*Чат.*", re.S),
    re.compile(r"\n\s*@phantomche\s*$", re.I),
]


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "")
    t = _ZW.sub("", t).translate(_APOS)
    for f in _FOOTERS:
        t = f.sub("", t)
    return t.strip().rstrip("🟢").strip()


def strip_emoji(text: str) -> str:
    return "".join(ch for ch in text if not unicodedata.category(ch).startswith("So"))


def words(text: str) -> list[str]:
    return re.findall(r"[a-zа-яіїєґ0-9']+", text.lower())
