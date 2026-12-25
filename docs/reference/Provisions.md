# Provisions

`PlaySession.provisions` tracks observed hunger and thirst, visible carried stock, assessed selectors and contents, current shop offerings, and attempts. Needs can be unknown. Exact server notices update them, including promptless hunger and thirst notices during bootstrap. Quoted speech and help or catalog text are excluded. Ordinary partial gameplay replies wait for a prompt.

## Operator requests

`provisions food` and `provisions drink` start a search for the logged-on configured character. They preserve idle/play mode. A manually controlled host keeps the request for application when the runtime takes control. Bare `provisions` reports the current status and wait reason. `provisions off` cancels the search while ordinary need handling continues. Reissuing a type clears attempt limits and allows an unreadable inventory to be checked again.

A search completes when a carried food or nonempty carried vessel is confirmed. Need-driven consumption is separate. During acquisition, an explicit request selects its supply type. Without a request, thirst takes precedence over hunger. See [Operator Control](OperatorControl.md).

## Decision order

Provisioning runs in play after combat escape and room refresh, ahead of training, exploration, and elective objectives. It requires a complete current room outside combat and uses at most one available command per step.

1. **Verify need after use.** If consumption succeeded but a need remains, try `score` before refreshing inventory. Explicit satiation or a score with progress and vitals can clear a need. A consumption receipt alone leaves it pending.
2. **Check carried stock.** Request `inventory` when unknown. Explicit emptiness and unreadable output are distinct. Combined quantities stay grouped. Bounded `cast 'identify' <selector>` probes use words from the first 16 visible rows. A valid response confirms the supplied alias prefix and type. Display names alone supply neither type nor a safe selector. Pills are excluded from food.
3. **Inspect or use.** Use `look in <selector>` when a confirmed vessel's contents are unknown. It can establish empty or nonempty contents. Liquid identity comes from identify data rather than color. Eat or drink only for the corresponding observed need.
4. **Acquire.** Use a fresh `provision_supply()` result and prefer a usable local source. Travel uses the existing route and aggression checks. A buy requires the sole current nonplayer to be a confirmed shopkeeper, a complete listing bound to the visit and keeper, a single listed offering matched by a known single-word selector, sufficient level, and cash covering price plus reserve. When cash is unknown, try `score`. Once the wealth ledger has recorded cash, an invalidated balance requires a fresh observation before spending. See [Wealth](Wealth.md).
5. **Fill.** For a known fountain room, use the server's default `fill <vessel>` with a confirmed carried vessel, or first obtain the required vessel from an indexed seller. The KM conclusion still requires seller evidence even when the vessel is already carried.

Relevant mutations invalidate inventory and assessments. The runtime avoids retrying the same command on unchanged evidence and caps each buy, fill, eat, or drink command at three counted attempts across refreshes until a need clears or the operator reissues the request. Unusable source results or a lack of usable sources trigger a five-second wait for unchanged inputs. Proposals recheck provision and wealth state at dispatch, along with any KM conclusions.

## Learning and recovery

| Server evidence | Learned fact |
| --- | --- |
| Complete `list` bound to a unique confirmed shopkeeper | Shop room and keeper. Listing prices and quantities stay local. |
| Purchase, inventory, and compatible identify in the same visit, with exactly one visible carried item matching the receipt | A food offering or a vessel sold by the shop. |
| The purchased vessel also has known liquid and a nonempty contents check | A bought-drink offering. |
| Successful default fill of a previously assessed vessel with a complete inventory | A drink source at the current room. Filling from a named container does not establish a fountain. |

Source records link to complete raw server replies. The mapper maintains player-scoped indexes and preserves unrelated retained shops and supplies on refresh. A complete listing can establish a shop before evidence identifies anything it sells. The typed view distinguishes missing indexes, empty results, and evidence gaps. An open-shop result indicates sufficient evidence for the KM rule, rather than current hours or live stock. See [KM Evidence](KmEvidence.md) and [Knowledge View](KnowledgeView.md).

Checkpoint restore archives prior needs, stock, and searches. A fresh live session relies on new observations while authenticated handoff replays eligible source evidence. KM acceptance, export, and local checkpoint writes remain separate. See [Runtime Persistence](RuntimePersistence.md).
