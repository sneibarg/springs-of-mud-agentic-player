# Beliefs

Proposal for SOMDB Belief documents that the Bayesian inference service can revise from facts asserted into the Knowledge Machine. This document does not change the runtime.

The `Beliefs` collection holds many Belief documents. Each document is one belief of one type, with its own `_id`. A character id is a foreign key on the beliefs that character holds, the same way `areaId` is a foreign key on a reset. Two beliefs about the same character are two documents.

The server checkout has no `SOMDB.Beliefs.json`, and the modulith has no Belief document type. The shape below matches the collections that are there: an array of documents, `_id` as `$oid`, camelCase fields, hex foreign keys, and a `_class` string. `POST /bayes/inferences` is the computation the document is built for. That route currently returns marginals and retains nothing. This proposal makes the bayes module the writer that stores those marginals back onto the Belief document in SOMDB. The service's `NLP` database does not keep a second copy.

## What the two sides already do

`POST /bayes/inferences` accepts one network, a list of cases, and a list of query node ids. A network node has `id`, `states`, `parents`, and `rows`. Each row has `when` and `probabilities`. A case has `id` and `evidence`, a map from node id to one declared state. The response has `algorithm` (`EXACT`) and, per case, `marginals`: each query node mapped to a state-to-probability map. A node may have 8 states and 4 parents. A request may have 32 nodes, 64 cases, and 16 queries. Probabilities are finite, between zero and one, and sum to one per row within `1e-9`. An impossible case fails the whole request. The service does not learn a new conditional table.

The agent asserts accepted observations into the player's KM situation with `now-has`. That write is the assertible fact: a frame, a slot, and a value, encoded as `(<frame> now-has (<slot> (<value>)))`. Mapped facts include area names and level ranges, explored rooms, beings with `som-player` and `som-aggressive`, a fresh consider outlook (`safe`, `even`, `risky`, `fatal`), a confirmed gear state with `som-level` and equipped pieces, and experience yielded by an observed mobile. A score is stored on the evidence record and is not asserted. Speech, socials, combat, arrivals, and departures have no KM mapping. The `who` roster is held for review and is not asserted. Bond slots such as `som-standing` and `som-turns` are described in `docs/proposals/BayesianSocial.md` and are not written by the runtime.

`SessionIdentity.character_id` is the `Characters` document id, a 24-hex string. In the collection file that id is `_id.$oid`. The character document also carries `accountId`, `name`, `level`, `characterAttributes`, `armorClass`, and `equipped`.

## What stays in force

`docs/proposals/BayesianSocial.md` still owns which legal social candidate leads a band. A cooperation belief supplies a marginal. It does not open a band, clear `avoid`, or replace that proposal's order.

`docs/proposals/GameplayEngine.md` still owns the loop. Danger, flight from a fight we did not start, standing up, and an owed reply all run before any belief is consulted. One command is sent.

`docs/proposals/Personality.md` still owns when a step is an opening and which words go out. `docs/proposals/Strategy.md` still owns `LevelStrategy.direct`. `docs/proposals/Goal.md` still owns the clock. `GoalView` gains no belief field. `docs/proposals/Practice.md` and `docs/proposals/Gear.md` still take the step when the disposition leaves it to them.

`docs/proposals/Memory.md` still keeps session facts off the character knowledge document. `docs/proposals/PlayPackages.md` still assigns encoding to `km`, journal rows to `evidence`, and one KM question at a time to `knowledge`. `KmEvidenceAdapter` continues to plan KM text only.

## Document

Collection `Beliefs`, exported as `resources/collections/SOMDB.Beliefs.json`. `_class` is `org.springy.som.modulith.domain.belief.internal.BeliefDocument`. The document `_id` is its own ObjectId. `characterId` is the observing character. `type` selects the network template. The subject foreign key depends on the type: `subjectCharacterId` for another player character, `areaId` for an area. One belief exists for a given character, type, and subject.

`network` and `queries` use the inference request field names, so the service can submit the stored object without renaming it. `evidence` links the KM facts that currently condition the belief. `marginals` and `algorithm` are the inference response fields the service writes.

```json
{
  "_id": { "$oid": "6a2f0c11aa01ad366676e501" },
  "characterId": "697e4a9edf39f7359b41cbfe",
  "type": "area-safety",
  "areaId": "69f7cce94bd2496a0564dc6d",
  "name": "In the Air",
  "model": "area-safety-1",
  "queries": ["safety"],
  "network": {
    "nodes": [
      {
        "id": "levelFit",
        "states": ["below", "inside", "above"],
        "parents": [],
        "rows": [{ "when": {}, "probabilities": [0.25, 0.5, 0.25] }]
      },
      {
        "id": "gear",
        "states": ["bare", "partial", "ready"],
        "parents": [],
        "rows": [{ "when": {}, "probabilities": [0.34, 0.33, 0.33] }]
      },
      {
        "id": "pressure",
        "states": ["calm", "aggressive"],
        "parents": [],
        "rows": [{ "when": {}, "probabilities": [0.5, 0.5] }]
      },
      {
        "id": "safety",
        "states": ["held", "fled", "died"],
        "parents": ["levelFit", "gear", "pressure"],
        "rows": [
          { "when": { "levelFit": "inside", "gear": "ready", "pressure": "aggressive" }, "probabilities": [0.6, 0.3, 0.1] }
        ]
      }
    ]
  },
  "evidence": [
    {
      "observationId": "7f3a:18",
      "frame": "*SOM-example",
      "slot": "som-aggressive",
      "value": "t",
      "node": "pressure",
      "state": "aggressive"
    }
  ],
  "algorithm": "EXACT",
  "marginals": {
    "safety": { "held": 0.6, "fled": 0.3, "died": 0.1 }
  },
  "_class": "org.springy.som.modulith.domain.belief.internal.BeliefDocument"
}
```

The `safety` node in a stored document has one row for every parent-state combination. The sample shows the row that matches its linked evidence. Root rows use an empty `when` map. Probabilities follow the node's `states` order. The sample numbers are a template, not a calibrated table.

`model` names the state lists and the required slots. A later template does not revise a document whose `model` it does not know. `marginals` is absent until the first successful revision. The service is the only writer of `marginals` and `algorithm`.

## Types

A type is a network template plus the KM slots that may supply evidence, and which of those slots are required before the service may run. Each supplied slot names the node and the state that value becomes. A value that is not one of that node's states is not linked.

`player-cooperation` is one belief per other player character. The subject key is `subjectCharacterId`, a `Characters` id. The query node is `answer`, with states `yes` and `no`. The parent nodes are `standing` (`unknown`, `noticed`, `greeted`, `talking`, `grouped`), `turns` (`0`, `1`, `2plus`), and `company` (`empty`, `following`, `refused`). `avoid` stays a hard exclusion and is not a standing state. The KM slots are `som-standing`, `som-turns`, and `som-bond-company` on that other character's bond frame. All three are required. Those slots are not asserted today, so a cooperation belief is not revised until they are. A follow acceptance and a group acceptance are further types of this same shape, `player-follow` and `player-group`, each with its own query node. They are separate documents.

`area-safety` is one belief per area. The subject key is `areaId`, an `Areas` id. The query node is `safety`, with states `held`, `fled`, and `died`. The parent nodes are `levelFit` (`below`, `inside`, `above`), `gear` (`bare`, `partial`, `ready`), and `pressure` (`calm`, `aggressive`). `levelFit` is required and comes from `som-level` on the confirmed gear state compared with `som-level-low` and `som-level-high` on the area. `gear` comes from the confirmed equipped weapon and body-armor slots. `pressure` comes from `som-aggressive` on a mobile whose room is in the area. Five standing values, three turn buckets, and three company values are 45 rows on a cooperation belief. Three level bands, three gear bands, and two pressure values are 18 rows on an area belief. Both fit the service limits. One belief is one case.

Strength, intelligence, wisdom, dexterity, and constitution live on `Characters.characterAttributes` and are not asserted. Score text yields level, hours, experience-to-level, hit points, and position, and that record is not mapped. Until a mapped assertion carries those five numbers, `area-safety` has no stats parent. Armor class and hit/dam roll stay on the character document as well. `gear` means the confirmed worn weapon and body armor. A death, a flee, and holding the area are combat outcomes and are not asserted. Experience on a mobile is a yield at a level. Those three outcomes need their own acknowledged facts before they are linked as the `safety` observation. A listed area supplies the level range and does not mark the area explored.

A session being id is local to the visit and is never stored in `subjectCharacterId`. A name that does not resolve to exactly one character id does not create a `player-cooperation` belief. `who` remains unmapped, so that resolution is a lookup on `Characters` by unique name when the outcome is accepted.

## Evidence links

A link is one assertible fact that supplies one evidence state:

| Field | Role |
| --- | --- |
| `observationId` | The acknowledged journal record. The same id on the same belief does not link twice. |
| `frame`, `slot`, `value` | The KM fact. `value` is the symbol or number inside the `now-has` pair. |
| `node`, `state` | The inference evidence entry. `state` is one of that node's declared states. |

The fact is the expression `now_has` already submits, for example `(*SOM-example now-has (som-aggressive (t)))`. The link stores the frame, slot, and value of that pair rather than a second copy of the sentence. The node assignment is the translation the type defines, so `som-aggressive` `t` becomes `pressure` `aggressive`.

A belief keeps at most one link per node. A later `now-has` for the same slot replaces that link, which matches KM replacing the slot. Links for other nodes stay. The service's evidence map is the current links: `{ "pressure": "aggressive", "levelFit": "inside", "gear": "ready" }`. The case id is the belief's `_id` hex. Historical links are the evidence. They are not also written into `rows`.

A required node with no link means the service is not called. An omitted node would be marginalized, and a missing fact would be treated as a prior. The stored marginals stay as they are until every required node has a link.

## Revision

Revision runs only after `EvidenceHandoff` acknowledges a record whose plan status is `mapped`. The player tells the bayes module which new fact was asserted, naming the character id, the observation id, and the frame, slot, and value. The module selects the Belief documents of that `characterId` whose type accepts the slot and whose subject is the frame's subject. It replaces the link for that node.

It then builds one inference request from the stored document. `network` and `queries` are copied. The single case is `{ "id": "<belief _id>", "evidence": <node-to-state map of the current links> }`. The module runs the same validation and exact inference as `POST /bayes/inferences`. On success it writes `algorithm` and that case's `marginals` onto this document and leaves `network` unchanged. On a timeout, a 400, a 422, a 503, or a 500, it writes nothing: the new link is not kept, and the previous `marginals` stay. The conditional table remains the type template. The service conditions that table. It does not replace row probabilities with counts.

The same KM fact may link to every belief of the matching type for that character. A new `som-level` revises each `area-safety` belief whose area range can be read. Each belief is its own request. One impossible belief does not discard the marginals of another.

The player does not open Mongo, does not write `SOMDB.Beliefs.json`, and does not calculate a distribution. A `CharacterDeletedEvent` removes every Belief whose `characterId` is that id.

## What a posterior is allowed to decide

The cooperation marginal answers which legal candidate leads a band the disposition has already opened. It does not open a band, clear `avoid`, speak during a hunt, or replace the order in `docs/proposals/BayesianSocial.md` (agentic characters first, then more turns, then `noticed` before `unknown`, then lowercase name) until a test shows the table produces that order. One candidate is still sent. There is no probability cutoff. The marginal used is the one stored on that other character's `player-cooperation` belief.

The area marginal answers whether an aggressive area is tenable for this character's current level and confirmed gear. `som-optimal-area` and the route-danger conclusions stay in force. A low `held` probability can withhold an area the level range would otherwise rank. It does not itself send a direction. The marginal used is the one stored on that area's `area-safety` belief.

`play.defer` continues to suppress language-model requests. This call is not a language-model request. A failed or late revision never blocks a flee or an owed reply. A stored marginal is used only when the belief's `characterId` is the playing character and the parent links still match the facts in that character's KM situation.
