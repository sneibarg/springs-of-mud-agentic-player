# Server output contract review

Reviewed against the local `springs-of-mud-server` source and collection snapshots on 2026-12-10. Changes belong to this runtime. The companion checkout was read only.

## Source and collection scan

The collection-query CLI identified 222 commands, 38 skills, 97 spells, 244 socials, 49 areas, 986 mobiles, 1,266 items, 3,127 rooms, 413 specials, and one GameData document. The scan traversed all nested command/skill/spell payloads: 2,379 command strings, 44 skill strings, and 576 spell strings. It also inspected combat configuration and payloads in GameData, social message fields, mobile/item display fields, area metadata, and special-function message literals. Specials have executable definitions rather than a separate payload object; 36 distinct inline message strings were found in their lambda expressions. No collection lambdas were executed.

Source tracing covered `Info.do_score`, `Info.do_consider`, `Info.do_areas`, `InfoUtil.who_line`, `InfoUtil.score_position_line`, `ScanUtil.scan`, `PromptFormat.render_prompt`, `CombatHandler.dam_message`, `WeatherHandler`, `SocialHandler._render`, `PlayerUtil.format_visible_character_line`, `RoomHandler.print_exits`, `Room.item_description_lines`, `SpellSpeech.utterance`, movement notices, communications delivery, and `MessageCodec.encode_text`. The codec appends CRLF to prompt messages; no telnet byte-parser change is required.

## Aligned contracts

| Rules / consumers | Verified server contract and correction |
| --- | --- |
| `area`, `area_credit`, `area_row`; WorldReader | Real credits use `{level range}` and an author padded to seven characters, not just `[levels] author: name`. All 49 current credits pass through the server's two-column, 39-character layout. Legacy bracket/colon fixtures remain accepted. |
| `compact_exits`, `exit_header`; room/event/outcome consumers | Normal look/movement replies use `[Exits: north ...]` or `[Exits: none]`. Both compact and verbose headers now establish the same room boundary. Malformed compact lists cannot prove completeness. |
| `furniture_presence`, `presence`, `fighting_you`, `look_prefix` | Furniture postures and aura prefixes are retained. Four-space item lines take precedence over being syntax, preventing an object ending in `is here.` from becoming an occupant. |
| `score_level`, `score_vitals`, `score_exp`, `score_position` | Level/age/hours and position match the score producer. Current hit/mana/movement and experience-to-level may be signed. Incapacitated negative HP is preserved. |
| `prompt`, `prompt_hit` | Signed HP, AFK-prefixed prompts, current/max layouts, mana-leading layouts, and numeric-only prompts close frames. Only explicitly labeled HP is extracted as health. Unlabeled ratios close a frame but do not overwrite known HP. |
| `speech`, `named_speech` | Command payloads cover say/tell/reply/group and public channels, including outgoing `You tell <recipient>`, `You tell your group`, and `MUSIC:`. Special mumbles/screams are accepted. Unquoted immortal `name: text` requires an observed player name and cannot consume score labels or room prose. |
| `arrival`, `departure`, `spell_notice` | Movement, flee, enter/gate, recall, teleport, and summon variants include `has fled!`, `has arrived through ...`, and `arrives suddenly`. Movement wording is narrower; blindness/aura-expiration notices cannot create movement events. |
| `movement_refusal`, `refusal`, `no_exit` | Direction payloads include position restrictions, private rooms, guild restrictions, boat/flight requirements, charm, and exhaustion. Rejected movement restores its origin and records refusal. A guard does not automatically prove that an exit is permanently absent. |
| `exchange`, `equipment_zap`, `gear_change` | Wear/wield/hold/remove/get/drop/give/put/buy/sell/sacrifice success forms match. Light/release and zapped-drop messages invalidate the appropriate live gear assumptions. |
| `combat`, `outcome`, `death`, `experience`, `shared_reward` | Every damage threshold and both perspectives of `dam_message` are sampled, including decorated high damage. `do UNSPEAKABLE things to` previously missed the first-person form. Death/reward templates agree with GameData and CombatHandler. Shared/group attribution stays conservative. |
| `consider_*` | All seven producer verdicts are retained. The quoted lucky verdict is command feedback during a consider reply, so it reaches the consider consumer. The same sentence outside that reply remains speech. |
| `environment`, `background` | Weather/daylight strings agree with WeatherHandler. Bootstrap recognizes hunger/thirst, healer output, comma-form spell incantations, and holy-word notices without treating them as completed catalog requests. |
| `social_catalog`, `social` | The 244 social documents yield 1,360 distinct nonempty message templates, excluding target-not-found feedback. Their ROM name/pronoun placeholders form a full-line grammar in SocialMessages.py. Catalog matches precede generic action rules, preventing applause/proposals/pie-throwing from changing combat or inventory state. The small existing social-verb fallback remains available. |
| `command_name` | The actual command documents include `.`, `,`, and `;`; fixed-width command rows preserve those names. Existing prohibited-action guards remain responsible for action authorization. |

Candidate regex matches are not claims of game state. Help/login/catalog contexts, semantic precedence, duplicate identities, and original source lines remain necessary. Adding a match does not authorize a command or provide KM support for a new event kind.

## Remaining text-contract limits

- **Arbitrary mobile descriptions are not a reliable identity grammar.** Of 985 nonempty mobile long descriptions, only 197 match the current structured presence parser. Examples outside it include `A young dwarf plays with a toy axe.` and `A cute and fuzzy teddy bear stands here.` These are designer-authored display text, not a stable name delimiter. This review does not copy the entire mobile database into the runtime or invent identities from prose. A complete solution needs authoritative description-to-entity data or structured room observations. Existing room completeness based on an exit header must not be mistaken for proof that all such free-form occupants were understood; this remains a gameplay-observation gap.
- **Prompt settings can remove the boundary.** The server can disable prompts, render `<>`, or render a prompt containing only room/alignment text. Numeric-leading prompt forms are supported here; arbitrary nonnumeric angle-bracket text is intentionally not sufficient evidence of a playing prompt. The runtime needs a usable prompt or a stronger boundary contract. Current/max fields can also be concatenated by the server renderer and lack labels; detection supports them, but extracting HP from those ratios would require the active format settings.
- **Free-form messages can be observationally identical.** Socials, emotes, special scripts, renamed objects, and dialogue may reuse action wording. The audited social catalog prevents known collisions, but it is a reviewed grammar snapshot, not a live content subscription. Changes to the server Socials collection require refreshing this grammar. Unknown effects, defensive combat prose, and arbitrary scripts remain raw evidence; this review does not claim their complete semantic interpretation or KM mapping.
- **Optional area metadata can be ambiguous.** All current area documents have authors and fit the 39-character columns. Missing authors, author names containing spaces, or overflowing credits can make a future plain-text catalog ambiguous; the reviewed fixture proves the current collection, not every possible designer value.

## Regression evidence

`tests/fixtures/server_output_contract.json` retains 155 source-attributed payload/combat examples and all 49 current area records, so CI does not depend on a sibling checkout. `tests.TestServerOutputContract` also exercises every retained social template, item/furniture separation, signed score values, compact movement frames, every distinct directional guard, prompt boundaries, protected consider speech, spell notices, special speech, and symbolic commands.

Run `.venv/Scripts/python.exe -m unittest tests.TestServerOutputContract tests.TestOutputMatching tests.test_prompt_frames tests.TestWorldReader` for focused checks. Run `.venv/Scripts/python.exe -m ci.run_tests --no-sockets` for the deterministic suite without live services or socket-dependent tests.

Final validation: all 641 deterministic tests passed, all 17 changed Python files passed `python -m py_compile`, and `git diff --check` passed. The companion server checkout remained clean. Live gameplay/service behavior was not exercised.
