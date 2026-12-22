"""Add or refresh one UI language in data/gem_text.json and data/passive_text.json.

Both files map a UI language code ('ja', 'ko', ...) to the game's own text:

    gem_text.json      names         English skill name -> local    (ActiveSkills.DisplayedName)
                       descriptions  English text -> local          (ActiveSkills.Description,
                                                                     GemEffects.SupportText)
                       stats         [local template, English template]
                                     (gem_stat_descriptions.csd + skill_stat_descriptions.csd)
    passive_text.json  names         English node name -> local     (PassiveSkills.Name; the
                                     English side keeps its raw markup, as tree.json has it)
                       stats         [local template, English template]
                                     (passive_skill_stat_descriptions.csd)

Text the game leaves untranslated (local == English) is left out. When one English text has
several translations the first row wins for gems and the last one for passive nodes, as in the
languages already in the files. Only the requested language is replaced, every other
language is written back as it was read.

Input is the export described in update_item_translations.py, with these entries added to its
config.json (and the language in "translations"):

    "files": [
      "data/statdescriptions/skill_stat_descriptions.csd",
      "data/statdescriptions/gem_stat_descriptions.csd",
      "data/statdescriptions/passive_skill_stat_descriptions.csd"
    ],
    "tables": [
      {"name": "ActiveSkills", "columns": ["Id", "DisplayedName", "Description"]},
      {"name": "GemEffects", "columns": ["Id", "SupportText"]},
      {"name": "PassiveSkills", "columns": ["Id", "Name"]}
    ]

then, from backend/:

    python scripts/update_gem_passive_text.py --export-dir <that folder> --language Korean --code ko

``--out-dir`` writes the two files somewhere else (to compare a regenerated language first).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from update_item_translations import DATA_DIR, clean_game_text, parse_stat_descriptions


def _read_csd(export: Path, name: str) -> str:
    raw = (export / "files" / f"data@statdescriptions@{name}.csd").read_bytes()
    text = raw.decode("utf-16-le") if raw[:2] == b"\xff\xfe" or raw[1:2] == b"\x00" else raw.decode("utf-8")
    return text.lstrip("\ufeff")


def _stats(export: Path, language: str, names: tuple[str, ...]) -> list[list[str]]:
    """Unique [local, English] templates of the files, longest English text first."""
    seen: dict[tuple[str, str], None] = {}
    for name in names:
        for local, en in parse_stat_descriptions(_read_csd(export, name), language)[0]:
            seen.setdefault((local, en))
    return [list(pair) for pair in sorted(seen, key=lambda p: -len(p[1]))]


def _texts(export: Path, language: str, table: str, column: str) -> dict[str, str]:
    """English -> local text of one table column; the rows of both exports line up."""
    en_rows, local_rows = (
        json.loads((export / "tables" / lang / f"{table}.json").read_text(encoding="utf-8"))
        for lang in ("English", language)
    )
    if len(en_rows) != len(local_rows):
        raise SystemExit(f"{table}: English and {language} have a different number of rows")
    raw_names = table == "PassiveSkills"  # looked up with the names of tree.json, markup included
    out: dict[str, str] = {}
    for a, b in zip(en_rows, local_rows):
        en, local = str(a.get(column) or "").strip(), clean_game_text(str(b.get(column) or ""))
        if not raw_names:
            en = clean_game_text(en)
        if not en or not local or en == local:
            continue
        if raw_names:
            out[en] = local
        else:
            out.setdefault(en, local)
    return out


def build_gems(export: Path, language: str) -> dict:
    descriptions = _texts(export, language, "ActiveSkills", "Description")
    for en, local in _texts(export, language, "GemEffects", "SupportText").items():
        descriptions.setdefault(en, local)
    return {
        "names": _texts(export, language, "ActiveSkills", "DisplayedName"),
        "descriptions": descriptions,
        "stats": _stats(export, language, ("gem_stat_descriptions", "skill_stat_descriptions")),
    }


def build_passives(export: Path, language: str) -> dict:
    return {
        "names": _texts(export, language, "PassiveSkills", "Name"),
        "stats": _stats(export, language, ("passive_skill_stat_descriptions",)),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export-dir", required=True, type=Path)
    ap.add_argument("--language", required=True, help="language name in the export, e.g. Korean")
    ap.add_argument("--code", required=True, help="UI language code, e.g. ko")
    ap.add_argument("--out-dir", type=Path, default=DATA_DIR)
    args = ap.parse_args()
    # Build both before writing either
    built = {
        "gem_text.json": build_gems(args.export_dir, args.language),
        "passive_text.json": build_passives(args.export_dir, args.language),
    }
    for filename, entry in built.items():
        data = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
        data[args.code] = entry
        out = args.out_dir / filename
        out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"Wrote {out} [{args.code}]: " + ", ".join(f"{len(v)} {k}" for k, v in entry.items()))


if __name__ == "__main__":
    main()
