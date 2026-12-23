"""The interface's own texts: complete in every language, and there for every sentence the live search sends."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app import live_upgrades, pob_trade_query, weighted_trade
from app.build_limits import attribute_breaks, spirit_breaks
from app.item_upgrades import res_cap_warnings
from app.live_listings import judge_listing
from app.tools import pob_try

SOURCE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "messages.ts"
_CELL_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
_VAR_RE = re.compile(r"\{\w+\}")


@pytest.fixture(scope="module")
def rows() -> dict[str, list[str]]:
    if not SOURCE.is_file():
        pytest.skip("frontend sources are not in this checkout")
    found = re.findall(r'^\s*"(\w+\.\w+)":\s*\[(.*?)\],\s*$', SOURCE.read_text(encoding="utf-8"), re.M | re.S)
    return {key: [json.loads(f'"{cell}"') for cell in _CELL_RE.findall(body)] for key, body in found}


def test_every_text_has_ten_languages_with_the_same_placeholders(rows):
    assert len(rows) > 400
    wrong = [
        key for key, cells in rows.items()
        if len(cells) != 10 or not all(cells) or len({tuple(sorted(_VAR_RE.findall(cell))) for cell in cells}) != 1
    ]
    assert wrong == []


def _listing_warning(price: float, dps: float) -> str:
    entry = {"listing": {"price": {"amount": price, "currency": "divine"}}, "item": {"typeLine": "Belt"}}
    before, after = {"TotalDPS": 1000, "TotalEHP": 1000}, {"TotalDPS": dps, "TotalEHP": 1000}
    verdict = judge_listing(entry, before, after, dps_stat="TotalDPS", budget_currency="divine", budget=10, rates_fit=True)
    return verdict["marginal_warning"]


@pytest.fixture(scope="module")
def patterns(rows) -> list[re.Pattern]:
    return [
        re.compile("(.+?)".join(re.escape(part) for part in _VAR_RE.split(cells[0])), re.S)
        for key, cells in rows.items() if key.startswith("srv.")
    ]


def test_the_sentences_of_the_live_search_are_translated(patterns):
    build = {
        "FireResist": 75, "Str": 100, "ReqStr": 100, "Spirit": 100, "SpiritUnreserved": 0,
    }
    without = {"FireResist": 40, "Str": 60, "ReqStr": 100, "Spirit": 60, "SpiritUnreserved": -40}
    kept = [
        *pob_trade_query._spirit_floor(build, without), *pob_trade_query._resistance_floors(build, without),
        *pob_trade_query._attribute_floors(build, without),
        *pob_trade_query._skill_level_floors(["+3 to Level of all Projectile Skills"], set()),
    ]
    assert len(kept) == 4
    broken = [*res_cap_warnings(build, without), *attribute_breaks(build, without), *spirit_breaks(build, without)]
    assert len(broken) == 3
    sent = [
        *(floor["reason"] for floor in kept), *broken,
        _listing_warning(8, 1010), _listing_warning(1, 1010),
        live_upgrades._no_winner_message([{}], []), live_upgrades._no_winner_message([{}], [{}]),
        *(weighted_trade._REASONS[code] for code in ("no_weights", "engine_error", "timeout")),
    ]
    assert [text for text in sent if not any(p.fullmatch(text) for p in patterns)] == []


@pytest.mark.parametrize("part", [
    "does nothing in %s", "cannot support %s", "do not count here", "leads through weapon set", "attribute passives count as",
    "costs no point", "cannot connect the passive",
])
def test_what_pob2_says_about_a_button_is_translated(patterns, part):
    source = (Path(pob_try.__file__).parents[1] / "pob_engine" / "headless.lua").read_text(encoding="utf-8")
    sentence = next(text for text in re.findall(r'"((?:[^"\\]|\\.)*)"', source) if part in text)
    shown = pob_try.for_a_person(re.sub("%[sd]", "7", sentence))
    assert any(pattern.fullmatch(shown) for pattern in patterns), shown
