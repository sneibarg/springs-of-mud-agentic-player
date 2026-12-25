# Wealth

`PlaySession.wealth` is the current character's wealth ledger, visible under `session.wealth` in the existing `memory` review. `memory/WealthState.py` owns cash, owned asset records, freshness, and retention assessments; `memory/WealthItem.py` describes one identified item or an explicitly assessed group. `observe/WealthReading.py` folds complete server replies into that ledger. There is no automatic sale command or new service/collection.

## Actual coins

The ledger keeps observed `gold` and `silver` separately, including zero, with `coins_current` and `coin_source_id`. It does not normalize away the denominations. `spendable_silver` is `100 * gold + silver` only while current; otherwise it is null. Complete recognized `score` and `worth` replies establish counts. Partial, malformed, help, or quoted-speech examples cannot establish a balance.

Purchases, sales, item/currency exchanges, paid services, relevant spells, and death invalidate the balance rather than guessing denominations from a transaction price. Historical counts remain inspectable with their provenance and false freshness. Provision purchases use current ledger cash; the old provision total remains a compatibility mirror. Once a ledger balance has been observed, invalidation cannot fall back to that stale mirror. Quotes, gemstone values, and excess gear never increase spendable coins.

## Gemstones and surplus gear

Owned assets keep identity, name, quantity, kind, gemstone type, equipment/accessibility, retention/surplus assessments, saleability, and optional buyer quote. `gemstones` groups confirmed gem quantities by type; `sellable_gemstones` counts the currently accessible sale candidates. The review also exposes surplus gear IDs, sale candidate IDs, and unclassified IDs. `classification_complete` distinguishes a fully classified census from a visible inventory whose types remain unknown. Stale asset counts are null, not an observed empty inventory.

Complete inventory replies retain visible unworn root groups and counts. They do not establish item types or complete aliases. Identify can classify a single uniquely owned root of quantity one; its exact server object-name label is retained as the gemstone type label. A single identify result cannot classify every member of a combined group, or bind one of several unknown roots. Richer verified observations can provide a typed census through `ObservationPipeline.wealth_assets(items, raw, keep_item_ids=...)`, using `WealthItem` records and a complete server response in the same journal. Model/partial/foreign records and duplicate identities are rejected. Nested/worn possessions require such explicit observations; they are not inferred from visible roots.

Gear is not surplus merely because it is unworn. `WealthState.assess_surplus(keep_item_ids, source_id)` applies an explicit retention policy to current assets. Equipped gear and retained backups are protected; unknown equipment state cannot establish surplus. The pipeline additionally protects the current gear-recovery wanted IDs, even if supplied asset flags claim surplus. Current gear marked unretained and unworn is tracked as excess; sale candidates additionally require known saleability and accessibility. No default keep policy or speculative gear sale is introduced.

A bound `value <selector>` reply can establish a quote from a unique confirmed current shopkeeper for a uniquely resolved owned root. Quotes retain the buyer and source, represent one item, and expire on movement, room refresh, or keeper changes. Identify's intrinsic object value is not a resale quote. Quotes alone do not make retained/equipped gear sellable surplus.

## Recovery and evidence

Wealth is session-owned, checkpointed with unknown defaults for older checkpoints, and included in inference and local provision-action freshness checks. Asset mutations invalidate ownership/classification and quotes until a new observation. Manual handoff and changed login connections invalidate the ledger. Restarts preserve historical records but start a fresh unknown live ledger; archived balances cannot grant spending power to a new login.

Typed asset census and worth/value diagnostics remain local evidence. They do not introduce unsupported transferable KM slots or revive the retired REST snapshot stores. Existing KM gear coin projections remain separate historical inference inputs. Companion repositories are unchanged.

Run `.venv/Scripts/python.exe -m unittest tests.TestWealth tests.TestProvisions tests.TestProvisionControl`. The deterministic full suite is `.venv/Scripts/python.exe -m ci.run_tests --no-sockets`.
