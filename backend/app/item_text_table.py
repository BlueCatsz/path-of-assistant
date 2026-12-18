"""Translate a Ctrl+C item line by line with the game's own text (data/item_text_<lang>.json).

The table comes from the game files (``scripts/update_item_translations.py``): every mod
template in <lang> and English with the same ``{0}``/``{1}`` placeholders, plus item
classes, base types, unique names and property labels. A line is translated only when it
matches a template exactly; the numbers are carried over untouched. Lines the table does
not know are reported, so the caller can fall back to another translator.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SECTION_SEP = "--------"

# A displayed value: sign, number, and the optional advanced-copy roll range '52(28-56)'
_VALUE = r"[+-]?\d+(?:\.\d+)?(?:\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\))?"
_PLACEHOLDER_RE = re.compile(r"\{(\d*)(?::([^}]*))?\}")
_LABEL_LINE_RE = re.compile(r"^([^:]+):\s*(.*)$")
_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
# Tags the client appends to a mod line. They are printed in English on the Turkish client too
# (like '(augmented)' on the property lines), so only these English spellings are recognised.
MOD_TAGS = ("implicit", "rune", "enchant", "fractured", "desecrated", "crafted", "augmented")
_TRAILING_TAGS_RE = re.compile(r"((?:\s*\((?:%s)\))+)\s*$" % "|".join(MOD_TAGS), re.IGNORECASE)
# 'Attacks per Second: 1,29': a decimal comma has one or two digits after it, a thousands separator three
_DECIMAL_COMMA_RE = re.compile(r"(?<=\d),(?=\d{1,2}(?!\d))")


def split_trailing_tags(line: str) -> tuple[str, str]:
    """'12% increased Attack Speed (rune)' -> ('12% increased Attack Speed', ' (rune)')."""
    m = _TRAILING_TAGS_RE.search(line)
    if not m or not line[:m.start()].strip():
        return line, ""
    return line[:m.start()], m.group(1).rstrip()


def normalise_decimal_commas(text: str) -> str:
    """Turn the decimal comma of a property value into a point ('1,29' -> '1.29').

    Only ``Label: value`` lines are touched, so numbers inside mod lines stay exactly as copied,
    and a comma followed by three digits ('1,234') is left alone as a thousands separator.
    """
    out: list[str] = []
    for line in text.split("\n"):
        m = _LABEL_LINE_RE.match(line.strip())
        if m and "," in m.group(2):
            head, sep, value = line.partition(":")
            line = head + sep + _DECIMAL_COMMA_RE.sub(".", value)
        out.append(line)
    return "\n".join(out)


class _Template:
    __slots__ = ("source", "_regex", "needle", "target")

    def __init__(self, source: str, target: str):
        self.source = source
        self.target = target
        self._regex: re.Pattern[str] | None = None
        chunks = _PLACEHOLDER_RE.split(source)[::3]  # literal text between placeholders
        self.needle = max(chunks, key=len).strip().lower()

    @property
    def regex(self) -> re.Pattern[str]:
        # Compiled on first use: only templates whose text shows up in an item ever get compiled
        if self._regex is None:
            self._regex = self._compile(self.source)
        return self._regex

    @staticmethod
    def _compile(source: str) -> re.Pattern[str]:
        parts: list[str] = []
        seen: set[int] = set()
        pos = 0
        auto = 0
        for m in _PLACEHOLDER_RE.finditer(source):
            parts.append(re.escape(source[pos:m.start()]))
            idx = int(m.group(1)) if m.group(1) else auto
            auto += 1
            if idx in seen:
                parts.append(f"(?P=p{idx})")
            else:
                parts.append(f"(?P<p{idx}>{_VALUE})")
                seen.add(idx)
            pos = m.end()
        parts.append(re.escape(source[pos:]))
        return re.compile("^" + "".join(parts) + "$", re.IGNORECASE)

    def apply(self, line: str) -> str | None:
        if self.needle and self.needle not in line.lower():
            return None
        m = self.regex.match(line)
        if not m:
            return None
        values = m.groupdict()
        auto = 0

        def fill(pm: re.Match) -> str:
            nonlocal auto
            idx = int(pm.group(1)) if pm.group(1) else auto
            auto += 1
            value = values.get(f"p{idx}")
            if value is None:
                raise KeyError(idx)
            if (pm.group(2) or "").startswith("+") and value[:1] not in "+-":
                value = "+" + value
            return value

        try:
            return _PLACEHOLDER_RE.sub(fill, self.target)
        except KeyError:
            return None


class ItemTextTable:
    def __init__(self, data: dict[str, Any]):
        self.language = data.get("language", "")
        self.templates = [_Template(src, en) for src, en in data.get("stats", [])]
        self.english = [_Template(en, en) for en in data.get("english_only_stats", [])]
        self.english += [_Template(en, en) for _src, en in data.get("stats", [])]
        self.item_classes: dict[str, str] = {k.lower(): v for k, v in data.get("item_classes", {}).items()}
        self.base_types: dict[str, str] = {k.lower(): v for k, v in data.get("base_types", {}).items()}
        self.words: dict[str, str] = {k.lower(): v for k, v in data.get("words", {}).items()}
        self.labels: dict[str, str] = {k.lower(): v for k, v in data.get("labels", {}).items()}
        # Longest first, so 'Asker Büyük Miğferi' wins over a shorter base inside it
        self._bases_by_length = sorted(self.base_types.items(), key=lambda kv: -len(kv[0]))

    # -- pieces ---------------------------------------------------------------------------
    def mod_line(self, line: str) -> str | None:
        # Templates match a whole line, so a trailing '(implicit)' / '(rune)' tag is set aside
        # for the lookup and put back on the translated line.
        body, tags = split_trailing_tags(line)
        for tpl in self.english:
            if tpl.apply(body) is not None:
                return line  # the client already shows this stat in English
        for tpl in self.templates:
            out = tpl.apply(body)
            if out is not None:
                return out + tags
        return None

    def words_in(self, value: str) -> str | None:
        """'Seviye 28, 52 Çvk' -> 'Level 28, 52 Dex'; None when a word is unknown."""
        unknown = False

        def swap(m: re.Match) -> str:
            nonlocal unknown
            word = m.group(0)
            hit = self.labels.get(word.lower())
            if hit is None and word.lower() not in _ENGLISH_VALUE_WORDS:
                unknown = True
            return hit or word

        out = _WORD_RE.sub(swap, value)
        return None if unknown else out

    def header_name(self, line: str) -> tuple[str, bool]:
        """Translate a name line; returns (text, is_base_type)."""
        low = line.lower()
        if low in self.base_types:
            return self.base_types[low], True
        if low in self.words:
            return self.words[low], False
        for loc, en in self._bases_by_length:  # magic items: affixes around the base name
            if len(loc) > 3 and loc in low:
                start = low.index(loc)
                return line[:start] + en + line[start + len(loc):], True
        return line, False

    # -- whole item -----------------------------------------------------------------------
    def translate(self, text: str) -> tuple[str, list[str]]:
        """Return the English item and the lines the table could not translate."""
        sections = [s.strip("\n") for s in text.replace("\r\n", "\n").split(SECTION_SEP)]
        out_sections: list[str] = []
        unknown: list[str] = []
        for idx, section in enumerate(sections):
            out_lines: list[str] = []
            found_base = False
            for raw in section.split("\n"):
                line = raw.strip()
                if not line:
                    continue
                m = _LABEL_LINE_RE.match(line)
                label = self.labels.get(m.group(1).strip().lower()) if m else None
                if idx == 0 and m and label in ("Item Class", "Rarity"):
                    value = m.group(2).strip()
                    if label == "Item Class":
                        mapped = self.item_classes.get(value.lower())
                    else:
                        mapped = self.labels.get(value.lower()) or (value if value in _RARITIES else None)
                    if mapped is None:
                        unknown.append(line)
                    out_lines.append(f"{label}: {mapped or value}")
                    continue
                if idx == 0 and not m:
                    name, is_base = self.header_name(line)
                    found_base = found_base or is_base
                    out_lines.append(name)
                    continue
                if m and label:
                    value = self.words_in(m.group(2))
                    if value is None:
                        unknown.append(line)
                        value = m.group(2)
                    out_lines.append(f"{label}: {_DECIMAL_COMMA_RE.sub('.', value)}".rstrip())
                    continue
                translated = self.mod_line(line)
                if translated is None:
                    single = self.labels.get(line.lower())  # e.g. 'Bozulmuş' -> 'Corrupted'
                    translated = single
                if translated is None:
                    unknown.append(line)
                    translated = line
                out_lines.append(translated)
            if idx == 0 and not found_base:
                unknown.append("(no known base type in the item header)")
            out_sections.append("\n".join(out_lines))
        return f"\n{SECTION_SEP}\n".join(out_sections).strip(), unknown


# English words that can stay in a translated value ('(augmented)', 'Level 28', currencies...)
_ENGLISH_VALUE_WORDS = {"augmented", "fire", "cold", "lightning", "chaos", "physical", "unmet", "level", "str", "dex", "int"}
_RARITIES = {"Normal", "Magic", "Rare", "Unique"}


@lru_cache(maxsize=4)
def load_table(language: str = "turkish") -> ItemTextTable | None:
    path = DATA_DIR / f"item_text_{language.lower()}.json"
    try:
        return ItemTextTable(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
