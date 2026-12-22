"""What a character can no longer do after a change: the same check and wording for every feature.

The interface translates these sentences (``srv.swap_*`` in ``frontend/src/lib/messages.ts``), so a new
wording needs a new row there.
"""

from __future__ import annotations

from typing import Any

ATTRIBUTES = (("Str", "Strength"), ("Dex", "Dexterity"), ("Int", "Intelligence"))


def _num(stats: dict[str, Any], key: str) -> float:
    return float(stats.get(key) or 0)


def attribute_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Attribute requirements the change leaves unmet; a shortage the build already has only counts when it grows."""
    breaks = []
    for key, name in ATTRIBUTES:
        short, was_short = (_num(stats, f"Req{key}") - _num(stats, key) for stats in (after, before))
        if short > max(0.0, was_short):
            breaks.append(f"Needs {_num(after, f'Req{key}'):g} {name}, the character has {_num(after, key):g}.")
    return breaks


def spirit_breaks(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Spirit missing for the reserved skills, when the change adds to it."""
    free = _num(after, "SpiritUnreserved")
    return [f"{-free:g} Spirit too few for the reserved skills."] if free < min(0.0, _num(before, "SpiritUnreserved")) else []
