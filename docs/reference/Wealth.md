# Wealth

`PlaySession.wealth` is the local ledger for observed coins, owned assets, retention assessments, and buyer quotes. Inspect it under `session.wealth` in the operator's `memory` review.

## Cash and spending

The ledger keeps observed gold and silver separately, including zero, with their source and freshness. `spendable_silver` is `100 * gold + silver` while both counts are current. A complete `worth` reply or a `score` with progress, vitals, and one recognized balance can establish cash. Interleaved combat, movement events, or exchanges can invalidate the reading. A completed but unreadable balance reply leaves earlier denominations visible as stale.

Item and currency mutations, paid services, relevant spells, and death can invalidate cash and assets. Transaction prices do not supply new denominations. Provision purchases use the current wealth balance once the ledger has balance provenance. A stale ledger then requires a fresh observation instead of falling back to the provision coin mirror. Quotes and asset values stay separate from spendable cash. See [Provisions](Provisions.md).

## Owned assets and retention

A complete inventory page records visible unworn root groups and their quantities. An identify reply can classify the sole visible root when its quantity is one and the returned aliases confirm the selector. Gemstones are grouped by the case-folded alias label. Raw descriptions and combined groups stay unclassified unless stronger evidence supplies the type.

`ObservationPipeline.wealth_assets(items, raw, keep_item_ids=...)` accepts a typed asset census tied to a complete server response in the same journal. It validates the census and retention policy before replacing the ledger. Explicit observations can describe nested or worn possessions and grouped assets.

`inventory_complete` describes census completeness. `classification_complete` checks whether the current listed assets all have known kinds. The review shows confirmed gemstone counts, sellable gemstone counts, surplus gear and sale candidate IDs, and unclassified items. Stale gemstone counts are null, distinct from an observed empty count.

Surplus gear requires an explicit unworn and unretained assessment. An optional keep policy protects retained and equipped gear, and the census pipeline protects IDs in the active gear-recovery objective. Unknown equipment state cannot establish surplus. A sale candidate must be accessible, explicitly unworn, and assessed sellable. Retained items are excluded, and gear must also be assessed surplus.

## Quotes and recovery

A `value <selector>` reply can record a quote for one resolved owned item. The reader requires a unique current confirmed shopkeeper, an exact item display-name match, and one clean quote. A positive quote marks that item sellable. Movement commands, room refresh, arrival or departure, and ledger invalidation clear quotes. An identify value is a separate object property. Sale candidates are diagnostic and have no automatic sale path.

Worth, value, and typed asset census records remain local. The ledger participates in inference and provision freshness checks. Manual handoff or login changes invalidate live balances and assessments. Checkpoints preserve history, while a recovered live session starts with unknown wealth. See [Runtime Persistence](RuntimePersistence.md).

Run `python -m unittest tests.TestWealth tests.TestProvisions tests.TestProvisionControl` for focused coverage.
