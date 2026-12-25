# Prompts

`SOMDB.Prompts.json` holds extractor prompts for model `gpt-oss:20b` and remains the unit-test fixture. `items` reads one look reply and returns each four-space object the player can interact with. Each record is `name`, `line`, and `itemType`. The donation pit is `container`. A caller that needs a prompt loads it with `GET /api/v1/agent-prompts/{name}`. The `user` field is a placeholder, not a sample of server text. `look`, `items`, `exits`, and `mobs` use `{look}`. `commands`, `help`, `areas`, `who`, `affects`, and `categories` use a placeholder of the same name. `score` uses `{score}`. `Prompt.for_text(server_text)` puts the live server text in that field. A stored sample is not sent. When login prints the room, `bootstrap()` sends that look reply as the user text of `look`, `items`, `exits`, and `mobs`.

`look_item`, `look_player`, `look_mobile`, and `look_direction` read the reply to `look <item>`, `look <player>`, `look <mobile>`, and `look <direction>`. Their user fields are `{item}`, `{player}`, `{mobile}`, and `{direction}`. `look_item` returns `found`, `result`, `name`, and `description`. `result` is `shown`, `nothing_special`, `ambiguous`, `missing`, or `blocked`. `look_player` and `look_mobile` return `found`, `name`, `description`, `condition`, `equipment`, and `inventory`. `condition` follows the server sentence, from `excellent` through `bleeding`. Equipment `slot` is the worn location, such as `wielded` or `finger`. `inventory` lists the lines after `You peek at the inventory:` and is empty when that block is absent. `look_direction` returns `found`, `door`, `keyword`, and `description`. `door` is `none`, `open`, or `closed`. `The gate is closed.` keeps the keyword `gate`. `Nothing special there.` is `found` false. The room prompt `look` still reads the room printout. Its `items` are things the player can examine. A four-space line has `source` `object`. A description sentence such as `There is a sign on the wall.` has `source` `description`, `name` `sign`, and is the target of `look sign`. `signs of` is not an item.

`score` asks for one or more intent tokens, such as `expToLevel` or `armorClass`. `Prompt.tokenize(score_text, *intents)` replaces `{intent}`, `{response}`, and `{score}` and narrows `jsonSchema` to those facts.

`PromptSubmission.to_request()` is the body for som-nlp-service `POST /ollama/completions`: `model`, `system`, `user`, and `jsonSchema`. A blank user is rejected with the service message and is not sent. `OllamaClient.complete` returns the `text` field. When the request included a schema, `read_completion` parses that text as JSON. `resources/agent.yml` `ollama.base_url` is `http://localhost:9081`.

## Regex generation prompt

The `regex_generate` fixture document asks for a candidate Python regex that extracts specified tokens from unfamiliar server output. Its user placeholder is `{frames}`. Pass the complete extraction request as JSON text to `Prompt.for_text`; the placeholder receives that whole request, not just a list of frame strings. This prompt is prepared for the [Regex proposal](../proposals/Regex.md); no runtime caller, rule publication, or automatic installation is implemented yet. The fixture alone does not update the live Prompts collection.

The request contains:

- `contractId` and `contractVersion`: the existing extraction contract to preserve.
- `inputScope`: `line` or `frame`; `normalization`: `strip` or `preserve`.
- `allowedMethods`: permitted choices from `search`, `match`, `fullmatch`, and `finditer`.
- `allowedFlags`: permitted choices from `IGNORECASE`, `MULTILINE`, `DOTALL`, and `ASCII`.
- `captureContract`: an ordered array of token specifications, each with `name`, `meaning`, `required`, and any value constraints. Names must be valid Python named-group identifiers. The caller validates this contract before submission.
- `frames`: source records with `observationId`, `complete`, and `lines` in their original order. Only complete frames can support a candidate.
- `counterexamples`: subject strings that the expression must not match.

For example, an extraction request can ask for the `amount` and `metal` tokens in a new gathering reply:

```json
{
  "contractId": "gathered_coins",
  "contractVersion": 1,
  "inputScope": "line",
  "normalization": "strip",
  "allowedMethods": ["fullmatch"],
  "allowedFlags": [],
  "captureContract": [
    {"name": "amount", "meaning": "The explicitly gathered coin count", "required": true, "valueType": "integer", "minimum": 1},
    {"name": "metal", "meaning": "The explicitly named coin metal", "required": true, "valueType": "string"}
  ],
  "frames": [
    {"observationId": "example:1", "complete": true, "lines": ["You gather 3 copper coins."]}
  ],
  "counterexamples": ["Marcus says 'You gather 3 copper coins.'", "You fail to gather any coins."]
}
```

This illustrates the request format; it does not introduce a supported gameplay contract. Actual callers must request contracts their consumers already understand.

The response has `status`, `contractId`, `contractVersion`, `candidate`, and `examples`. A `candidate` result supplies `pattern`, `flags`, `method`, `inputScope`, and `normalization`. Each example identifies its source observation, line, exact normalized subject, whole-match offsets, and ordered named captures with source offsets. Capture values remain strings; an unmatched optional capture has null value and offsets. Indices are Python string indices with exclusive end positions. Frame-scope matching joins lines with a newline and uses `lineIndex` -1; line-scope matching uses zero-based line indices. Normalization applies to each assembled subject before matching.

The other statuses are `insufficient_evidence`, `ambiguous`, and `unsupported_contract`; they return a null candidate and no examples. The prompt forbids inferred frame completion, invented identities/values, executable code, and instructions embedded in game text. The response schema constrains structure; the caller must still validate status consistency, requested names/flags/methods, spans, capture constraints, performance, and replay against positive and negative examples before any rule can be accepted. No model call or candidate by itself grants command permission or changes live state.
