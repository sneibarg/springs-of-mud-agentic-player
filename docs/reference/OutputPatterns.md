# Server output patterns

## Matching and interpretation

`text/OutputPatterns.py` holds the shared Python regex rules. Each named rule specifies its pattern, flags, and matching method (`search`, `match`, or `fullmatch`). `lambda_match` returns named captures, including `None` for unmatched optional groups. A capture-free match returns `{}`, and a miss returns `None`.

`OutputFrame` matches stripped logical lines while retaining the originals, their positions, and overlapping rule hits. Review output keeps the rules separate by name. The observation pipeline uses command context and event precedence before applying state. For example, a quoted movement refusal can match both speech and refusal rules. It remains speech when interpreted in that context. Help examples cannot become live combat or experience evidence.

The shared grammar is defined in source. Specialized readers also handle healer menus, training replies, command columns, and other context-specific extraction. The Regex collection and model generation workflow are proposed separately. See [Collection-backed regular expressions](../proposals/Regex.md).

## Current contracts

| Output | Recognition and use |
| --- | --- |
| Playing prompt and health | Numeric-leading prompts, including signed, AFK, mana-leading, and ratio forms, close exchanges. `prompt_hit` extracts health only when the leading number is explicitly labeled `hp`. |
| Room, exits, and roster | Compact and verbose exit headers anchor room parsing. Malformed compact lists cannot establish completeness. Indented room objects take precedence over presence syntax. Furniture postures and aura prefixes are recognized. The `who` reader parses level, race, class, flags, name, and title. |
| Areas and commands | Area parsing supports the two-column, 39-character layout with brace-delimited levels and legacy bracket/colon rows. Command parsing accepts fixed-width columns, including adjacent 12-character names and the symbolic commands `.`, `,`, and `;`. Only server-observed command rows grant availability. |
| Speech and socials | Quoted speech and known social templates take precedence over generic combat and exchange matches. Unquoted `name: text` requires an observed player and a non-room frame. Social templates use escaped literal text and ROM name/pronoun placeholders. |
| Movement and combat | Recognized refusals restore the origin. Closed or locked replies update door requirements, while explicit no-exit wording can revoke an edge. Spell notices are distinct from arrivals and departures. Signed experience and death lines are captured separately, with attribution decided from encounter context. |
| Score and services | Score rules read level, vitals, remaining experience, position, and practice/train counts. A recognized consider verdict, including its quoted lucky line, is command feedback in a consider exchange. Bound healer menus and training replies use specialized readers. |
| Provisions and wealth | Rules recognize needs, inventory and shop rows, equipment rows, container holds pages, identify summaries, contents, purchases, fills, coin totals, and buyer quotes. Readers check the command and surrounding events before updating carried stock, worn rows, actual cash, or quotes. |
| Background text | Bootstrap separates recognized unsolicited notifications from catalog replies. Exact hunger/thirst notices can latch local needs even before a closing prompt. Incomplete fragments retain their source text. |

A match establishes a candidate extraction. Presence, command success, and KM publication still depend on the relevant reader and evidence checks. See [Bootstrap](Bootstrap.md) and [Feedback-driven Gameplay](FeedbackGameplay.md).

## Text limits and regressions

Free-form descriptions can lack an identifiable name, and emotes or scripts can reuse action wording. A valid exit header establishes a room boundary but cannot prove that every displayed occupant was recognized. The social catalog reflects the audited templates and needs refreshing when those templates change. Non-numeric custom prompts and disabled prompts can leave an exchange without a recognized boundary. Area credits with missing or overflowing columns remain ambiguous.

The retained server contract fixture contains source-attributed payload and combat samples and 49 area records from the December 2026 audit. Tests also replay the retained social templates. The fixtures allow regression checks without a companion checkout.

Run `python -m unittest tests.TestServerOutputContract tests.TestOutputMatching tests.test_prompt_frames tests.TestWorldReader tests.TestProvisions tests.TestWealth tests.TestTraining` for focused coverage.
