# PoE 2 A/B Eval: `wiki_only` (Cargo + Table Parser, $0 Credits) vs Previous `full` (Tavily + Firecrawl)

| Metric | `wiki_only` (MediaWiki + Cargo) | Previous `full` (Tavily + Firecrawl) | Delta (`wiki_only` - `full`) |
| --- | ---: | ---: | ---: |
| **Overall Score** | **3.86 / 5.0** | **3.67 / 5.0** | +0.19 |
| Accuracy | 3.71 / 5.0 | 3.71 / 5.0 | +0.00 |
| Grounding | 3.86 / 5.0 | 3.57 / 5.0 | +0.29 |
| Actionability | 4.0 / 5.0 | 3.71 / 5.0 | +0.29 |
| Avg Latency | 16.12s | 30.71s | -14.59s |

## Per-Case Comparison

| Case | `wiki_only` Score (Latency) | Previous `full` Score (Latency) | Verdict (`wiki_only`) |
| --- | --- | --- | --- |
| `01_bow_dps_comparison` | **3.67** (23.76s) | **3.67** (76.1s) | The DPS figures (255 vs 364; pDPS 195/140; eDPS 60/224) match the rubric and the extra-arrow trade-off is weighed sensibly, but the "80% physical to lightning conversion" claim is unverified or likely wrong for Lightning Arrow, and the "+32% cold resistance frees a slot" point is a minor stretch. |
| `02_mobalytics_gap_analysis` | **3.0** (24.97s) | **3.67** (48.87s) | It honestly admits it could not retrieve the Mobalytics build, which the rubric requires, and uses wiki data for resistances and skill mechanics. But several claims are shaky or unsupported (the endgame -60% penalty applied to early maps, a questionable list of 'upgrades' like Volt/Lightning Attunement/Charged Shots that look like generic ascendancy or notable names, and unverified quest rewards), and the Spirit section gives no concrete guidance. |
| `03_poe2_support_gem_rule` | **3.67** (16.22s) | **4.0** (20.07s) | The answer is well organized and cites poe2wiki pages, and the core point (unlimited reuse of normal supports, with lineage and Spirit-reservation exceptions) is plausible, but it leaves out the Gemling Legionnaire nuances the rubric asked for and includes a few doubtful details I could not verify, such as the 'Reshaping (1.0.0)' note and the attribute-based support-slot rule. |
| `04_spirit_mechanics` | **4.33** (11.32s) | **4.33** (10.16s) | The answer correctly describes Spirit as a reservation resource for persistent buffs and minions, separate from Mana, and lists the three skull quest rewards (+30/+30/+40 for 100 total) with plausible boss sources. I could not verify a few details, such as the Interlude boss and quest name and the exact implicit and unique values, and it cites only one wiki page. |
| `05_ailments_freeze_shock_electrocute` | **4.0** (16.13s) | **3.0** (20.58s) | Correctly separates Shock (damage-taken debuff, chance-based) from Electrocute (buildup-based stun/incapacitation) and gives a solid explanation of Freeze buildup and thresholds, with honest caveats about gaps; minor risks are some specific details (e.g. Electrocute action speed 0 and 5s duration, boss threshold, consume counts) that can't be verified and the phrasing 'Electrocute likely works like Freeze' is somewhat speculative. |
| `06_unique_item_widowhail` | **4.0** (12.59s) | **4.33** (31.95s) | Correctly identifies the (150–250)% increased bonuses from Equipped Quiver modifier from poe2wiki.net and explains quiver scaling with honest caveats, though some details like the base stats and 'can be chanced' are unverifiable here and a few quiver examples are loosely described. |
| `07_quick_lookup_culling_strike` | **4.33** (7.84s) | **2.67** (7.27s) | It correctly gives PoE 2's rarity-based thresholds (35/20/10/5%) as a table, with sensible mechanics and sources taken from the wiki article, though I could not independently confirm the Normal 35% figure and the answer is longer than a concise reply needs. |
