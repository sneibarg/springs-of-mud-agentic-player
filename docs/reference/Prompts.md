# Prompts

## Loading and submitting

Bootstrap reads the prompt collection from som-server-modulith with `GET /api/v1/agent-prompts`, using the configured path and available auth headers. `PromptClient.get(name)` also supports individual lookup and returns `None` on HTTP 404. `resources/collections/SOMDB.Prompts.json` is the test fixture. Its prompts specify `gpt-oss:20b`. Production model selection comes from the served document.

`Prompt.for_text(text)` replaces the single placeholder in `user` when exactly one is present. Otherwise it uses the supplied text as the entire user message. Blank user text is rejected before submission. `PromptSubmission.to_request()` sends `user` and includes `model`, `system`, and `jsonSchema` when present. The default completion endpoint is `POST /ollama/completions` on the configured som-nlp-service URL.

`OllamaClient.complete()` returns the nonblank response `text`. `PromptSubmission.read_completion()` parses JSON when the submission has a schema and otherwise returns text. It performs JSON parsing only. Bootstrap lesson parsers and observation guards decide which fields can be applied. See [Configuration](Configuration.md) and [Bootstrap](Bootstrap.md).

## Bootstrap prompts

| Prompt | Input and runtime use |
| --- | --- |
| `categories` | Bare `help` in `{categories}`. Applied categories fill missing command metadata. |
| `commands` | Server command list in `{commands}`. Model output is retained separately. The server parser grants availability. |
| `help` | Individual help page in `{help}`. Valid topics enrich local descriptions. For a command without a category, bootstrap adds category instructions and a required `category` response field. Blank pages skip the model. |
| `look`, `items`, `exits`, `mobs` | The observed room text in `{look}`. Only the `look` response can enrich room items, subject to room identity and observation freshness. The other results stay diagnostic. |

Full command enrichment requires all three command prompts and a completion client. If any is missing, bootstrap collects raw command/help output. Available room prompts can still run. Selective refresh uses the prompts for its branch. `bootstrap.defer` skips all completion calls while preserving server collection.

The `look` item schema distinguishes indented objects from inspectable objects named in room prose. The separate `items` extractor describes indented objects with `name`, `line`, and `itemType`. Server room identity, exits, and presence come from the observation pipeline. See [Output Patterns](OutputPatterns.md).

## Other fixture prompts

- `areas`, `who`, and `affects` use same-name placeholders. Bootstrap reads areas and roster through deterministic parsers.
- `score` supports `Prompt.tokenize(score_text, *intents)`. It fills `{intent}`, `{response}`, and `{score}` and narrows the schema to the selected fields. Normal gameplay parses score locally.
- `look_item`, `look_player`, `look_mobile`, and `look_direction` describe targeted look replies using `{item}`, `{player}`, `{mobile}`, and `{direction}`. Their schemas distinguish item results, character conditions and visible gear, and door state, respectively. These targeted prompts have no current runtime caller.

## Regex generation fixture

`regex_generate` takes a JSON extraction request through `{frames}`. The request includes `contractId`, `contractVersion`, `inputScope` (`line` or `frame`), `normalization` (`strip` or `preserve`), `allowedMethods`, `allowedFlags`, an ordered `captureContract` with token names, meanings, and requirements, source `frames`, and negative `counterexamples`. Each frame supplies `observationId`, `complete`, and ordered `lines`. Only complete frames support a candidate.

A successful response supplies a candidate Python pattern, flags, method, scope, normalization, and source-backed examples. Offsets are zero-based Python string indices with exclusive ends. Frame scope joins lines with a newline and uses `lineIndex: -1`. Captures preserve source strings, with null value and offsets for unmatched optional groups. The other statuses are `insufficient_evidence`, `ambiguous`, and `unsupported_contract`, each with a null candidate and empty examples.

The fixture defines the prompt contract. Runtime generation, independent pattern validation, and publication remain proposed. See [Collection-backed regular expressions](../proposals/Regex.md).
