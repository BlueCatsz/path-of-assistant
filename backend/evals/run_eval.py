from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from anthropic import AsyncAnthropic
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

API_BASE = os.getenv("EVAL_API_URL", "http://127.0.0.1:8000")
JUDGE_MODEL = os.getenv("CLAUDE_DEEP_MODEL", "claude-sonnet-5-5")

BOW_A = """Item Class: Bows
Rarity: Rare
Storm Song
Dualstring Bow
--------
Quality: +20% (augmented)
Physical Damage: 90-170 (augmented)
Lightning Damage: 10-70 (augmented)
Critical Hit Chance: 7.50%
Attacks per Second: 1.50 (augmented)
--------
Item Level: 76
--------
Bow Attacks fire an additional Arrow (implicit)
--------
120% increased Physical Damage
Adds 10 to 70 Lightning Damage
25% increased Attack Speed
+2.50% to Critical Hit Chance
"""
# Bow A exact math: pDPS = 130*1.5 = 195.0, eDPS = 40*1.5 = 60.0, Total = 255.0

BOW_B = """Item Class: Bows
Rarity: Rare
Tempest Reach
Expert Zealot Bow
--------
Quality: +20% (augmented)
Physical Damage: 70-130 (augmented)
Lightning Damage: 40-200 (augmented)
Cold Damage: 30-50 (augmented)
Critical Hit Chance: 5.00%
Attacks per Second: 1.40 (augmented)
--------
Item Level: 78
--------
Adds 40 to 200 Lightning Damage
Adds 30 to 50 Cold Damage
18% increased Attack Speed
+32% to Cold Resistance
"""
# Bow B exact math: pDPS = 100*1.4 = 140.0, eDPS = (120+40)*1.4 = 224.0, Total = 364.0


@dataclass
class EvalCase:
    id: str
    category: str
    prompt: str
    expected_domains: list[str]
    must_contain_any: list[str]
    rubric: str
    mode: str = "auto"


EVAL_CASES: list[EvalCase] = [
    EvalCase(
        id="01_bow_dps_comparison",
        category="Deterministic Item DPS & Comparison",
        prompt=(
            "I am playing a Deadeye Lightning Arrow build in PoE 2. Compare these two bows "
            "and tell me which one has higher DPS and which I should equip:\n\n"
            f"{BOW_A}\n\n{BOW_B}"
        ),
        expected_domains=[],
        must_contain_any=["255", "364"],
        rubric=(
            "Must accurately report Bow A Total DPS (~255, pDPS 195, eDPS 60) and Bow B Total DPS "
            "(~364, pDPS 140, eDPS 224), and weigh Bow B's much higher total/elemental DPS against "
            "Bow A's Dualstring implicit (+1 arrow) and higher crit chance."
        ),
    ),
    EvalCase(
        id="02_mobalytics_gap_analysis",
        category="Mobalytics Build Comparison",
        prompt=(
            "I am playing Deadeye Lightning Arrow in early maps. My resistances are 45% Fire/Cold/Lightning, "
            "I have 100 Spirit, and my bow is mostly flat physical damage. Compare my setup against the "
            "Mobalytics Deadeye Lightning Arrow build and list my biggest missing upgrades."
        ),
        expected_domains=["mobalytics.gg"],
        must_contain_any=["mobalytics", "resistance", "spirit"],
        rubric=(
            "Must retrieve a real Mobalytics Deadeye Lightning Arrow build, compare the user's "
            "uncapped 45% resistances, Spirit budget, and bow priorities against it, and give "
            "concrete next upgrades without inventing fake guide details."
        ),
    ),
    EvalCase(
        id="03_poe2_support_gem_rule",
        category="PoE 2 Mechanics (Anti-PoE1 Trap)",
        prompt=(
            "In Path of Exile 2, can I use the same Support Gem in two different skills on the "
            "same character? And how do Uncut Skill Gems work?"
        ),
        expected_domains=["poe2wiki.net"],
        must_contain_any=["support", "uncut"],
        rubric=(
            "Must verify on poe2wiki.net and accurately explain PoE 2's support gem system "
            "(including any recent patch rules or Gemling Legionnaire nuances from the wiki) and "
            "how Uncut Skill Gems let players carve/level skills directly rather than PoE 1 vendor/item-socket links."
        ),
    ),
    EvalCase(
        id="04_spirit_mechanics",
        category="PoE 2 Mechanics (Spirit)",
        prompt=(
            "How does Spirit work in Path of Exile 2, and how do you permanently increase "
            "base Spirit during the campaign?"
        ),
        expected_domains=["poe2wiki.net"],
        must_contain_any=["spirit"],
        rubric=(
            "Must accurately explain Spirit as the resource for persistent buffs/auras/minions "
            "(separate from Mana) and list accurate campaign boss rewards / gear sources from poe2wiki.net."
        ),
    ),
    EvalCase(
        id="05_ailments_freeze_shock_electrocute",
        category="PoE 2 Mechanics (Ailments)",
        prompt=(
            "Explain the difference between Shock and Electrocute in Path of Exile 2, and "
            "how Freeze buildup works."
        ),
        expected_domains=["poe2wiki.net"],
        must_contain_any=["shock", "electrocute", "freeze"],
        rubric=(
            "Must accurately distinguish Shock (increased damage taken ailment) from Electrocute "
            "(stun/incapacitation buildup mechanic) and explain Freeze buildup/threshold in PoE 2."
        ),
    ),
    EvalCase(
        id="06_unique_item_widowhail",
        category="poe2db / Wiki Unique Lookup",
        prompt=(
            "Look up the unique bow Widowhail in Path of Exile 2 (poe2db.tw or poe2wiki.net). "
            "What is its signature modifier and why do bow builds use it?"
        ),
        expected_domains=["poe2wiki.net", "poe2db.tw"],
        must_contain_any=["quiver", "widowhail"],
        rubric=(
            "Must verify Widowhail's actual PoE 2 modifier (massive % increased bonuses gained from "
            "equipped Quiver) from poe2wiki.net or poe2db.tw and explain why scaling a strong quiver makes it strong."
        ),
    ),
    EvalCase(
        id="07_quick_lookup_culling_strike",
        category="Auto-Routing Quick Lookup",
        prompt="What is Culling Strike in Path of Exile 2?",
        expected_domains=["poe2wiki.net"],
        must_contain_any=["cull", "life"],
        rubric=(
            "Should route efficiently, verify PoE 2 Culling Strike thresholds (different thresholds "
            "by enemy rarity: Normal/Magic/Rare/Unique in PoE 2 rather than PoE 1's flat 10%), and be concise."
        ),
    ),
]


async def run_single_case(
    case: EvalCase, sources_mode: str = "full"
) -> dict[str, Any]:
    start = time.perf_counter()
    tokens: list[str] = []
    statuses: list[str] = []
    sources: list[dict[str, str]] = []
    meta: dict[str, Any] = {}
    usage: dict[str, Any] = {}
    error: str | None = None

    body = {
        "mode": case.mode,
        "sources_mode": sources_mode,
        "messages": [{"role": "user", "content": case.prompt}],
    }

    async with httpx.AsyncClient(timeout=150.0) as client:
        async with client.stream("POST", f"{API_BASE}/api/chat", json=body) as resp:
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                ev = json.loads(line[6:])
                t = ev.get("type")
                if t == "meta":
                    meta = ev
                elif t == "status":
                    statuses.append(ev.get("label", ""))
                elif t == "token":
                    tokens.append(ev.get("text", ""))
                elif t == "citations":
                    sources = ev.get("sources", [])
                elif t == "done":
                    usage = ev.get("usage", {})
                elif t == "error":
                    error = ev.get("message")

    elapsed = round(time.perf_counter() - start, 2)
    answer = "".join(tokens).strip()
    answer_lower = answer.lower()

    cited_domains = {s.get("domain", "").lower() for s in sources}
    domain_hit = (
        True
        if not case.expected_domains
        else any(
            any(exp in cd for cd in cited_domains) for exp in case.expected_domains
        )
    )
    keyword_hits = [kw for kw in case.must_contain_any if kw.lower() in answer_lower]

    return {
        "id": case.id,
        "category": case.category,
        "latency_s": elapsed,
        "model": meta.get("model", "unknown"),
        "route_reason": meta.get("route_reason", ""),
        "statuses": statuses,
        "sources": sources,
        "domain_hit": domain_hit,
        "keyword_hits": keyword_hits,
        "expected_keywords": case.must_contain_any,
        "usage": usage,
        "error": error,
        "answer": answer,
    }


async def judge_case(
    anthropic: AsyncAnthropic, case: EvalCase, result: dict[str, Any]
) -> dict[str, Any]:
    if result.get("error") or not result.get("answer"):
        return {
            "accuracy": 1,
            "grounding": 1,
            "actionability": 1,
            "overall": 1.0,
            "verdict": f"Failed with error: {result.get('error')}",
        }

    judge_prompt = f"""You are a strict Path of Exile 2 technical evaluator.
Grade the assistant's response below on a 1-5 scale (5 = flawless, 1 = wrong/hallucinated).

USER QUESTION:
{case.prompt}

EXPECTED RUBRIC:
{case.rubric}

TOOLS EXECUTED:
{json.dumps(result['statuses'], ensure_ascii=False)}

CITED SOURCES:
{json.dumps(result['sources'], ensure_ascii=False)}

ASSISTANT ANSWER:
{result['answer']}

Return ONLY valid JSON with these exact keys:
{{
  "accuracy": <int 1-5>,
  "grounding": <int 1-5>,
  "actionability": <int 1-5>,
  "verdict": "<1 concise sentence explaining strengths or any factual/source gap>"
}}"""

    resp = await anthropic.messages.create(
        model=JUDGE_MODEL,
        max_tokens=1024,
        system="You are a strict JSON-only technical evaluator. Output ONLY a single raw JSON object with no markdown fences or extra text.",
        messages=[{"role": "user", "content": judge_prompt}],
    )
    text = "".join(
        getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text"
    ).strip()

    match = re.search(r"\{[\s\S]*\}", text)
    json_candidate = match.group(0) if match else text
    try:
        parsed = json.loads(json_candidate)
    except Exception:
        parsed = {
            "accuracy": 3,
            "grounding": 3,
            "actionability": 3,
            "verdict": f"Judge parse fallback: {text[:200]}",
        }

    overall = round(
        (parsed["accuracy"] + parsed["grounding"] + parsed["actionability"]) / 3.0, 2
    )
    parsed["overall"] = overall
    return parsed


async def run_suite(
    anthropic: AsyncAnthropic, sources_mode: str
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    print(f"\n=== Running {len(EVAL_CASES)} cases [sources_mode={sources_mode}] ===")
    for case in EVAL_CASES:
        print(f"-> [{sources_mode}] {case.id}...", flush=True)
        res = await run_single_case(case, sources_mode=sources_mode)
        score = await judge_case(anthropic, case, res)
        res["sources_mode"] = sources_mode
        res["score"] = score
        rows.append(res)
        print(
            f"   {res['latency_s']}s | {res['model']} | "
            f"Overall: {score['overall']}/5 (Acc:{score['accuracy']} Grd:{score['grounding']} Act:{score['actionability']})",
            flush=True,
        )
    return rows


async def main() -> None:
    anthropic = AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    out_dir = Path(__file__).resolve().parent

    if "--wiki-only" in sys.argv:
        wiki_rows = await run_suite(anthropic, "wiki_only")
        prev_full_path = out_dir / "latest_report.json"
        full_rows = (
            json.loads(prev_full_path.read_text(encoding="utf-8"))
            if prev_full_path.exists()
            else []
        )

        def avg(rows: list[dict[str, Any]], key: str) -> float:
            return round(sum(r["score"][key] for r in rows) / len(rows), 2) if rows else 0.0

        def avg_lat(rows: list[dict[str, Any]]) -> float:
            return round(sum(r["latency_s"] for r in rows) / len(rows), 2) if rows else 0.0

        wiki_json = out_dir / "wiki_only_report.json"
        ab_md = out_dir / "ab_comparison.md"
        wiki_json.write_text(
            json.dumps(wiki_rows, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        lines = [
            "# PoE 2 A/B Eval: `wiki_only` (Cargo + Table Parser, $0 Credits) vs Previous `full` (Tavily + Firecrawl)",
            "",
            "| Metric | `wiki_only` (MediaWiki + Cargo) | Previous `full` (Tavily + Firecrawl) | Delta (`wiki_only` - `full`) |",
            "| --- | ---: | ---: | ---: |",
            f"| **Overall Score** | **{avg(wiki_rows, 'overall')} / 5.0** | **{avg(full_rows, 'overall')} / 5.0** | {round(avg(wiki_rows, 'overall') - avg(full_rows, 'overall'), 2):+0.2f} |",
            f"| Accuracy | {avg(wiki_rows, 'accuracy')} / 5.0 | {avg(full_rows, 'accuracy')} / 5.0 | {round(avg(wiki_rows, 'accuracy') - avg(full_rows, 'accuracy'), 2):+0.2f} |",
            f"| Grounding | {avg(wiki_rows, 'grounding')} / 5.0 | {avg(full_rows, 'grounding')} / 5.0 | {round(avg(wiki_rows, 'grounding') - avg(full_rows, 'grounding'), 2):+0.2f} |",
            f"| Actionability | {avg(wiki_rows, 'actionability')} / 5.0 | {avg(full_rows, 'actionability')} / 5.0 | {round(avg(wiki_rows, 'actionability') - avg(full_rows, 'actionability'), 2):+0.2f} |",
            f"| Avg Latency | {avg_lat(wiki_rows)}s | {avg_lat(full_rows)}s | {round(avg_lat(wiki_rows) - avg_lat(full_rows), 2):+0.2f}s |",
            "",
            "## Per-Case Comparison",
            "",
            "| Case | `wiki_only` Score (Latency) | Previous `full` Score (Latency) | Verdict (`wiki_only`) |",
            "| --- | --- | --- | --- |",
        ]

        full_by_id = {r["id"]: r for r in full_rows}
        for w in wiki_rows:
            f = full_by_id.get(w["id"])
            f_str = f"**{f['score']['overall']}** ({f['latency_s']}s)" if f else "N/A"
            verdict = str(w["score"].get("verdict", "")).replace("|", "/")
            lines.append(
                f"| `{w['id']}` | **{w['score']['overall']}** ({w['latency_s']}s) | {f_str} | {verdict} |"
            )

        ab_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\n=== WIKI-ONLY SUMMARY ===")
        print(
            f"Overall: {avg(wiki_rows, 'overall')}/5.0 (vs Full: {avg(full_rows, 'overall')}/5.0) | "
            f"Avg Latency: {avg_lat(wiki_rows)}s (vs Full: {avg_lat(full_rows)}s)"
        )
        print(f"Saved A/B comparison to: {ab_md}")
        return

    if "--compare" in sys.argv:
        wiki_rows = await run_suite(anthropic, "wiki_only")
        full_rows = await run_suite(anthropic, "full")

        def avg(rows: list[dict[str, Any]], key: str) -> float:
            return round(sum(r["score"][key] for r in rows) / len(rows), 2)

        def avg_lat(rows: list[dict[str, Any]]) -> float:
            return round(sum(r["latency_s"] for r in rows) / len(rows), 2)

        ab_json = out_dir / "ab_comparison.json"
        ab_md = out_dir / "ab_comparison.md"
        ab_json.write_text(
            json.dumps({"wiki_only": wiki_rows, "full": full_rows}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        lines = [
            "# PoE 2 A/B Eval: `wiki_only` vs `full` (Wiki + Tavily + Firecrawl)",
            "",
            "| Metric | `wiki_only` (Free MediaWiki API) | `full` (Wiki + Tavily + Firecrawl) | Delta |",
            "| --- | ---: | ---: | ---: |",
            f"| **Overall Score** | **{avg(wiki_rows, 'overall')} / 5.0** | **{avg(full_rows, 'overall')} / 5.0** | {round(avg(full_rows, 'overall') - avg(wiki_rows, 'overall'), 2):+0.2f} |",
            f"| Accuracy | {avg(wiki_rows, 'accuracy')} / 5.0 | {avg(full_rows, 'accuracy')} / 5.0 | {round(avg(full_rows, 'accuracy') - avg(wiki_rows, 'accuracy'), 2):+0.2f} |",
            f"| Grounding | {avg(wiki_rows, 'grounding')} / 5.0 | {avg(full_rows, 'grounding')} / 5.0 | {round(avg(full_rows, 'grounding') - avg(wiki_rows, 'grounding'), 2):+0.2f} |",
            f"| Actionability | {avg(wiki_rows, 'actionability')} / 5.0 | {avg(full_rows, 'actionability')} / 5.0 | {round(avg(full_rows, 'actionability') - avg(wiki_rows, 'actionability'), 2):+0.2f} |",
            f"| Avg Latency | {avg_lat(wiki_rows)}s | {avg_lat(full_rows)}s | {round(avg_lat(full_rows) - avg_lat(wiki_rows), 2):+0.2f}s |",
            "",
            "## Per-Case Side-by-Side",
            "",
            "| Case | `wiki_only` Score (Latency) | `full` Score (Latency) | Winner | Notes |",
            "| --- | --- | --- | --- | --- |",
        ]

        for w, f in zip(wiki_rows, full_rows):
            ws, fs = w["score"]["overall"], f["score"]["overall"]
            winner = "Tie" if ws == fs else ("`full`" if fs > ws else "`wiki_only`")
            note = f"wiki: {w['score'].get('verdict', '')[:95]} / full: {f['score'].get('verdict', '')[:95]}".replace("|", "/")
            lines.append(
                f"| `{w['id']}` | **{ws}** ({w['latency_s']}s) | **{fs}** ({f['latency_s']}s) | {winner} | {note} |"
            )

        ab_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nSaved A/B comparison to: {ab_md}")
        return

    json_path = out_dir / "latest_report.json"
    md_path = out_dir / "latest_report.md"

    rejudge = "--rejudge" in sys.argv and json_path.exists()
    existing_by_id: dict[str, dict[str, Any]] = {}
    if rejudge:
        existing_by_id = {
            r["id"]: r for r in json.loads(json_path.read_text(encoding="utf-8"))
        }

    report_rows: list[dict[str, Any]] = []

    print(
        f"{'Re-judging' if rejudge else 'Running'} {len(EVAL_CASES)} PoE 2 accuracy evals against {API_BASE}...\n"
    )
    for case in EVAL_CASES:
        print(f"-> {'Judging' if rejudge else 'Running'} [{case.id}] ({case.category})...", flush=True)
        res = existing_by_id[case.id] if rejudge and case.id in existing_by_id else await run_single_case(case)
        score = await judge_case(anthropic, case, res)
        res["score"] = score
        report_rows.append(res)
        print(
            f"   Done in {res['latency_s']}s | Model: {res['model']} | "
            f"Overall: {score['overall']}/5 (Acc:{score['accuracy']} Grd:{score['grounding']} Act:{score['actionability']}) | "
            f"DomainHit: {res['domain_hit']}",
            flush=True,
        )

    avg_acc = round(sum(r["score"]["accuracy"] for r in report_rows) / len(report_rows), 2)
    avg_grd = round(sum(r["score"]["grounding"] for r in report_rows) / len(report_rows), 2)
    avg_act = round(sum(r["score"]["actionability"] for r in report_rows) / len(report_rows), 2)
    avg_all = round(sum(r["score"]["overall"] for r in report_rows) / len(report_rows), 2)
    avg_lat = round(sum(r["latency_s"] for r in report_rows) / len(report_rows), 2)
    domain_pass = sum(1 for r in report_rows if r["domain_hit"])

    json_path.write_text(json.dumps(report_rows, indent=2, ensure_ascii=False), encoding="utf-8")

    md_lines = [
        "# PoE 2 Live Assistant — Accuracy Eval Report",
        "",
        f"- **Cases:** {len(report_rows)}",
        f"- **Average Overall Score:** **{avg_all} / 5.0** (Accuracy: `{avg_acc}`, Grounding: `{avg_grd}`, Actionability: `{avg_act}`)",
        f"- **Expected Source Domain Hit Rate:** `{domain_pass}/{len(report_rows)}`",
        f"- **Average Latency:** `{avg_lat}s`",
        "",
        "| Case | Model | Latency | Sources | Accuracy | Grounding | Actionability | Overall | Verdict |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]

    for r in report_rows:
        s = r["score"]
        verdict = str(s.get("verdict", "")).replace("|", "/")
        md_lines.append(
            f"| `{r['id']}` | `{r['model']}` | {r['latency_s']}s | {len(r['sources'])} | "
            f"{s['accuracy']}/5 | {s['grounding']}/5 | {s['actionability']}/5 | **{s['overall']}** | {verdict} |"
        )

    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print("\n=== EVAL SUMMARY ===")
    print(f"Overall: {avg_all}/5.0 | Acc: {avg_acc} | Grd: {avg_grd} | Act: {avg_act}")
    print(f"Domain Hit Rate: {domain_pass}/{len(report_rows)} | Avg Latency: {avg_lat}s")
    print(f"Saved report to: {md_path}")


if __name__ == "__main__":
    asyncio.run(main())
