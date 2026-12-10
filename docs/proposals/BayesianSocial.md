# Bayesian social decisions

Proposal for ranking the social acts the play loop already sends, by reading the assertions those acts already depend on. This document does not change the runtime.

A social decision is one act toward one player on an opening the disposition has already accepted: continue, greet, group, or follow. The rank is a Bayesian reading of the current bond. Each accepted server line is evidence. The hidden outcome is whether that player will answer, accept a follow, or join a group. The act that is sent is the legal candidate with the highest posterior. When the posteriors are equal, the order already written in `docs/proposals/Personality.md` and `docs/proposals/GameplayEngine.md` is the result.

The network is a function of the assertions held right now. It keeps no numeric memory of its own. A later implementation that stores a float beside the bond will double-count the next line, and a restored session can then disagree with the bond a reader can see.

## What stays in force

`docs/proposals/GameplayEngine.md` still owns the loop, `SocialConnection`, and the phase order. Danger, flight from a fight we did not start, standing up, and an owed reply all run before any rank. One command is sent. The same utterance is still withheld when it would repeat. `play.social_every` still counts the openings. The server still has no friendship command. Say, tell, reply, a social, follow, and group remain the lines that form a connection.

`docs/proposals/Personality.md` still owns when a step is an opening and which words go out. Manner still chooses nod, say, tell, and reply after the act is chosen. `solo`, `civil`, and `companion` still decide which bands exist. Hunter still spends the step on the plan. The templates, the `nod` fallback, and the refusal strings stay as that proposal wrote them.

`docs/proposals/Strategy.md` still owns `LevelStrategy.direct`. That method stays `(view, command_catalog)`. Practice, train, and cast stay absent from every level directive. `docs/proposals/Goal.md` still owns the clock. `GoalView` gains no belief field and no social field. `docs/proposals/Practice.md` and `docs/proposals/Gear.md` still take the step when the disposition leaves it to them. A hunt, a flee, a rest, a practice spend, and a gear question keep the step.

`docs/proposals/Memory.md` still keeps session facts off the character knowledge document. The knowledge document gains no personality key, no company field, and no probability table. Version 1 still stores standing and the last line on the agent-memory document. `docs/proposals/PlayPackages.md` still assigns encoding to `km`, journal rows to `evidence`, and one KM question at a time to `knowledge`.

The personality component in the Knowledge Machine library still answers how this character forms a bond, in what manner, how often they would take a role, and how they would play it. Those conclusions name no command. `som-connection-form` stays one of `accompany`, `greet`, `receive`, `offer`, `enlist`, `bargain`, `extract`, or `trade`. This proposal does not read those symbols as verbs.

With no `personality` section, no ranker is installed. The engine greeting, the reply templates, and the company phase stay as the engine proposal wrote them.

## Assertions and predicates

Knowledge Machine represents a binary predicate as a slot. A ground fact is a frame, a slot, and a value. That is the triple `(:triple frame slot value)`. Naming the triple denotes the proposition. Asserting the triple is the same write as `(frame has (slot (value)))`. An action's preconditions are ground literals that are already true. An action's effects are propositions that become true when the action has happened. The situations manual keeps that distinction so a plan can mention an effect before the effect is asserted.

A situation is the partition of assertions and of the values a query computes. Local assertions live in that situation. The global situation is visible from it, and an assertion made in the global situation is imported by every other situation. A fluent may differ across those partitions. A non-fluent has the same value in every situation. The value computed in a situation is stored in that situation. The bond slots in `Som-Social-Connection.km` are already fluents. Their glosses are the ranges this ranker is allowed to condition on.

The session `SocialConnection` is the assertion the observer has just written. The KM slot of the same name is the predicate that assertion inhabits once `evidence` accepts it. The two carry the same symbol. The ranker reads the session bond on the step that chooses the act, because that bond is the value the observer recorded before the choice. A KM query answers from the situation it was asked in, and that answer stays there. Ranking from a cached query can greet a player whose standing the session has already moved to `avoid`.

| Predicate | Frame | Range the ranker conditions on |
| --- | --- | --- |
| `som-bond-name` | `Som-Social-Connection` | The stored character name. The node key is that stored name. |
| `som-standing` | `Som-Social-Connection` | `unknown`, `noticed`, `greeted`, `talking`, `grouped`, `avoid` |
| `som-pending` | `Som-Social-Connection` | `empty`, `tell`, `say`. A non-empty value has already been answered in the reply phase. |
| `som-last-utterance` | `Som-Social-Connection` | The last line we sent them. A repeat of that line is dropped before ranking. |
| `som-turns` | `Som-Social-Connection` | How many times this character was spoken to. |
| `som-last-room` | `Som-Social-Connection` | The room name when they were last seen. |
| `som-bond-company` | `Som-Social-Connection` | `empty`, `following`, `refused` |
| `som-personality-company` | `Som-Personality` | `solo`, `civil`, `companion`. This selects the bands. |
| `som-social-proclivity` | `Som-Personality` | `friendly` or `using`. A shared parent of every candidate. |
| `som-command-name` and `som-command-category` | `Som-Known-Command` | The verb and the category `evidence` already asserts. `CommandCatalog.pick` is the gate the disposition already uses. |

`som-bearing`, `som-manner`, and `som-personality-name` stay unread, as the personality view already leaves them unread. `som-emotional-tendency` stays with manner and with the personality view's likelihood answers. The ranker does not treat anger as a reason to drop a follow the company axis allows, and it does not treat joy as a reason to open a band the axis withholds.

N-ary predicates are reified in this language when they name a thing. A social act is a thing the disposition returns after the choice: one addressee, one band, one verb. The ranker does not write that act as a frame in the player situation before the server echo. The echo is the assertion. `You now follow <name>.` asserts `som-bond-company` `following`. A triple that only denotes "company would be following" can be the query node of the network. Asserting it early would make a failed send look like a success. The failure lines leave standing and company as they were.

The query nodes, denoted and unasserted, are the hidden outcomes of the band under consideration:

- Continue and greet: the player answers, moving a greeted bond toward `talking`, or they remain at `greeted`.
- Follow: `som-bond-company` becomes `following`, or it becomes `refused`.
- Group: `som-standing` becomes `grouped`, or the group line is one of the two refusals that leave the bond as it was.

The evidence nodes are the triples already asserted. Conditioning replaces the denoted alternatives with the value the server line wrote. The personality-view symbols are a second family of conclusions on a different question. `accompany` is a feature of the person. `follow <name>` is a command. Feeding one into the other would send `follow` for a friendly companion during a hunt, and would send `group` for `enlist`.

### What is monotone

The graph has one candidate at a time. Personality axes are shared parents, so they shift every candidate in the same direction and do not reorder two players. A joint over the whole room would be able to select two speaks. The opening allows one.

Inside a legal band, after the filters below, the posterior respects these directions. A numeric conditional table that reverses a direction has left this proposal.

- A larger `som-turns` does not lower the posterior that this player answers or accepts.
- In the greet band, `noticed` does not lower the posterior relative to `unknown`.
- `som-bond-company` `following` does not lower the posterior that a later follow of this same player would be accepted, relative to `empty`. `refused` removes follow from the legal set.
- `avoid` removes the player from every band.
- A missing slot stays incomplete. The symbol `unknown` is a standing the observer has asserted. A posterior is computed over bonds whose predicates are present. The personality package already withholds a conclusion until the required feature is present. The ranker withholds a reorder until the two bonds differ on a predicate it is allowed to read.

Under those directions the highest posterior inside one band is this order:

1. Split the band into the agentic candidates and the other players. The agentic candidates are ordered first. Players are ordered only when the agentic list is empty.
2. Larger `som-turns` first.
3. In the greet band, `noticed` before `unknown`.
4. Lowercase name.

Equal evidence produces equal posteriors. The lowercase name is then the whole of the order, which is the order the engine and the disposition already specify. A room in which every candidate was just marked `noticed`, with `som-turns` still zero, is that case. The noticed-before-unknown key applies when one in-room bond is still `unknown`. Seen-in-a-room already moves `unknown` to `noticed`, so a greet among people the current look has classified is name order inside the agentic split.

A single legal candidate is sent. The posterior is not compared with a threshold. A threshold under one legal follow would let a cold-start prior suppress `follow` for a companion, and the company axis would no longer mean what `docs/proposals/Personality.md` says it means.

### Fluents, cache, and the global situation

The score is not a slot. The situations manual's default fluent status carries a value into the next situation until some assertion contradicts it. A posterior written on the bond would ride along after the bond itself had changed, or it would sit in the situation that computed it and be returned by the next query. The library already marks the bond slots fluent so their values may differ by situation. This proposal adds no further slot for a distribution, a sample, or a best act.

Social facts are local to the player situation. Asserting a bond in the global situation would import that bond into every situation, including a test situation built later. The ranker never reads the global situation for a standing or a company.

A KM rule that treats a missing value as a negative answer can store that negative answer where later situations see it. The ranker is outside those rules. There is no rule of the form "a low posterior withholds the greet." Withholding is done by the bands and the filters, which are preconditions already true or already false.

Hypothetical next situations can represent alternative effects of an action. This proposal leaves them unused. The situations manual notes that disjunctive effects make the reasoner pick one extension from whichever literal is projected first. Follow either is accepted or is refused. Both extensions are real until the server line arrives. The network holds both as the two values of the query node. The player situation receives exactly one of them, when `evidence` asserts the line. A next situation that had already asserted `following` has no truth maintenance to take that assertion back, and a query issued in the wrong situation would believe we follow someone we do not follow.

## When the ranker runs

The ranker lives in `src/personality`, beside the disposition, in its own file. It is built when a personality section is installed. It is not a `Strategy`. It is not saved. It does not send telnet, open a socket, call the model, or write memory. The engine sends the line. The observer writes the bond. `knowledge` continues to ask one question at a time and to cache that question's printed answer.

`Disposition.interrupt` still decides the opening. The ranker is called from `Disposition.act` after that opening has matched and after the band list has been filtered. `social_due` false never reaches it. An owed reply never reaches it. `Disposition.reply` still supplies the verb and the words for that reply, including `solo`.

The bands stay in the disposition's order.

| Company | Bands the ranker may order |
| --- | --- |
| `solo` | None. A room act returns nothing. The owed reply has already been sent. |
| `civil` | Greet. |
| `companion` | Continue, then greet, then group, then follow. |

The idle opening still reaches `act` for every bearing, including `intent`. `solo` returns nothing from `act`, so a hunter's idle opening still sends nothing. The ranker runs from `act` when the company axis has a band, which is `civil` or `companion`.

Filters that remove a candidate before any posterior is consulted:

- The candidate is a player in this room. Mobiles and NPCs are not candidates. The logged-on character is not a candidate. Kind comes from the engine's classification: a matching `who` name is a player, a capitalized proper name absent from `who` is an NPC, an article-led description is a mobile, and agentic means the character name matches an agent document. Original token case is kept on the line that is sent.
- `som-standing` is `avoid`. That mark is a fight against us. It stays a reason to leave and a reason to stay silent. It does not decay into `talking`.
- `som-last-utterance` is already the line this act would send. That player is skipped. When every remaining candidate would repeat, the band is empty.
- Greet requires `unknown` or `noticed`. `greeted` waits for them.
- Group requires that this player has produced `<Name> now follows you.` since we last grouped them, that `group` is known under category `group`, and that our own `som-bond-company` is not `following`.
- Follow requires an agentic player at `talking`, `follow` known under category `group`, `som-bond-company` empty, and not `refused`. One follow is sent.
- The verb is returned by `CommandCatalog.pick` under the category the strategy proposal names. `say`, `tell`, and `reply` are `information / communication`. `follow` and `group` are `group`. `nod` is sent when the stored help topic `SOCIALS` contains the word `nod`.
- Speech still needs position resting or better. The engine's stand rule still runs before `say`, `nod`, and `follow`. `reply` on an owed tell is still legal while sleeping, and that path is the reply phase, already finished.

The first non-empty band contributes its first candidate. The disposition builds the directive it already builds, with `allow_social` false, so the engine does not greet a second time on that step. The rank result names the band, the stored name, and the predicate values that ordered the band (`som-turns`, and `som-standing` when the greet key applied). That note is a log of this step. It is not a KM explanation, and it is not written onto the bond.

Being in the room is taken from the play situation the engine already joins by name: the session being, the knowledge record when one exists, and the session bond. That join is the engine's situation. It is a different object from the KM situation that stores assertions. The ranker uses the join to know who is here, and the bond to know what has been asserted about them.

## Consequences

### If the ranker replaced the disposition

The company axis, the owed reply, `avoid`, and the band order would become soft evidence. A high posterior could follow during a hunt, greet from `solo`, answer past `social_every`, or speak to a player who is fighting us. Those are the tests the personality proposal and the engine proposal already name. This integration leaves those tests in place for every case the monotone order does not distinguish. The one behavior that changes, once a ranker is installed, is which legal candidate leads a band when `som-turns` differs, and which greet leads when one bond is `noticed` and another is still `unknown`.

### If a shared prior reordered people who look the same

Friendly, using, joy, anger, fear, and calm are properties of us, shared by every candidate. They cannot prefer Marcus over Ada. Using them as per-candidate weights would encode a preference the assertions do not state. Cold start, with every in-room bond at the same standing and `som-turns` zero, stays agentic-first and then lowercase name.

### If personality conclusions were used as commands

`som-connection-form` and `som-join-likelihood` answer a question about the kind of bond and about clan or guild roles. They are computed on a view, cached in the situation that was asked, and withheld when `som-personality-needs-evidence` is non-empty. Promoting `accompany` or `often` into `follow` or `group` would issue those commands on evidence the play loop does not treat as permission, and it would issue them when the view is incomplete if a prior filled the gap. Incomplete evidence stays incomplete. The ranker does not query those conclusion slots.

### If probabilities were stored on the bond or in the knowledge document

The agent-memory document would grow by a table the version-1 bond deliberately omits. A checkpoint would restore a float that the assertions no longer support after a parameter change. KM has a proof for a concluded triple and has no proof for a sample. Two readers, the bond and the float, would be free to disagree. The sufficient record is the fluent assertion. Recomputing the posterior from that record at the opening keeps a refusal visible for exactly as long as `som-bond-company` stays `refused`, and it forgets a past accept once `You stop following <name>.` clears `following`. Remembering the accept beyond that sentence would be a new predicate. This proposal adds none.

### If the score were written into the player situation

The write would be a fluent value in that partition. The next social question would return it. An inertial declaration would also offer it to the temporally next situation. A rule elsewhere could unify on it. Clearing it depends on a retraction KM does not perform when a later line arrives. The log note described above is the only record of a rank, and it dies with the step.

### If the act were asserted before the echo

`They aren't here.`, `<name> can't hear you.`, `Your message didn't get through`, and `<name> is not receiving tells.` clear the attempt and leave standing unchanged. An assertion made when the line was sent would survive those failures unless something retracted it. The observer remains the writer, on the reply, as the engine proposal already specifies.

### If a missed send were treated as a refusal

A lost tell would become `som-bond-company` `refused` or `som-standing` `avoid`. We would then stop following, or stop speaking to, someone the server never judged. A miss leaves both predicates as they were. The posterior is unchanged because the assertions are unchanged.

### If silence moved `greeted`

A player at `greeted` who has not answered is already waiting. Counting silence as evidence against them needs a clock. The goal package owns the clock that exists, and this proposal gives the ranker neither that clock nor a second one. `greeted` stays out of the greet band. Waiting itself writes no assertion. The observer still moves that bond to `talking` when they answer or when `som-turns` reaches 2, which is the engine proposal's transition, and the next opening then sees a continue candidate.

### If `avoid` were a likelihood that can fall

A fight against us would become a low probability of friendship and could later pass a threshold. The mark would no longer mean "recorded, then left and not spoken to." `avoid` stays a filter. A later score that shows the fight is over is an engine question about when the mark clears. This proposal does not clear it from a posterior.

### If follow success were stored as `grouped`

`You now follow <name>.` sets `som-bond-company` to `following` and leaves standing. Group success is the line that sets `grouped`. The engine proposal's first transition list records both successes as `grouped`. The company phase and the personality proposal split them, and this proposal follows that split. Collapsing the two outcomes would make a follow look like a group and would open the group band's refusals (`%t isn't following you.` and `But you are following someone else!`) on a state the act order already avoids.

### If a follow refusal were stored as `avoid`

`%t doesn't seem to want any followers.` sets `som-bond-company` to `refused` and leaves standing. The player can still be greeted and continued. Marking `avoid` would treat a declined follow as a fight.

### If the ranker parsed new server lines

Incoming socials vary by social, and the engine proposal leaves them unparsed. Channel lines stay recorded and unanswered. A posterior built from those strings would answer a channel and would greet because someone smiled, which are gaps those proposals leave in place. Until an observer asserts a predicate for one of those lines, the line is outside the graph.

### If the ranker chose the words

Manner and the greet and reply prompts already return the words. A second generator would speak when `play.defer` is true, which is the setting that sends templates and sends no model request. The ranker returns the band and the addressee. The disposition returns the verb and the words.

### If the ranker chose among beings

Treating a mobile or an NPC as a low-probability player would put them in a band. Classification stays the engine's classification. A name that matches an agent document is agentic. The ranker does not infer kind.

### If two spellings became two nodes

The node key is the name the session bond already stores. Lookup stays the session's existing comparison. A second posterior under a different spelling would greet a person we have already marked `avoid` under the spelling the bond holds. The KM situation name stays the spelling the memory proposal already preserves. This proposal does not lowercase it.

### If the ranker ran with no personality section

Every agent would take this path, including one whose greeting and company phase are the engine's fixed rules. Those rules are how a process with no section behaves. The ranker exists only where the disposition exists.

### If the ranker ran on the drive thread as a sampler

The step that must still flee would wait on the sampler. The opening is rare beside combat, and the monotone order is a sort over a room of players. A later numeric implementation computes that order once on the opening the disposition already matched. It does not run on every server line, and it does not sample.

### If command availability were a probability

`follow` absent from category `group` would become unlikely and sometimes be sent. The catalog result is a precondition. An empty precondition drops the act. Help-only text does not make `group` available. `You are anti-social!` marks `nod` unavailable for the session; the next spare room act uses the plain say line. That mark is the disposition's existing rule. The ranker does not invent a slot for it and does not keep `nod` in the verb set after that reply.

### If practice, train, cast, or a direction leaked out of the rank

Those verbs belong to level, practice, and movement. A social posterior that can name them would put them on a speak directive and into `LevelStrategy`'s preference lists, where the strategy proposal keeps them absent. The ranker's act tokens are continue, greet, group, follow, and nothing.

### If evidence and the session bond diverged

`evidence` turns journal rows into accepted facts under a batch limit. The session bond is updated by the observer in the same step as the reply. If the ranker preferred the KM value, a batched handoff would leave `avoid` visible to the player and invisible to the ranker. The session bond wins the act. When the handoff later asserts the same slots in the player situation, the symbols match the bond. `km` encodes that assertion. It does not choose the act. `knowledge` may ask the personality view or the bond slots for some other question; that cached answer is not the rank.

## Lines that update the posterior

The posterior changes when one of these assertions changes, and only then.

| Server line | Assertion |
| --- | --- |
| Seen in a room, standing still `unknown` | `som-standing` becomes `noticed`. |
| We greet them | `som-standing` becomes `greeted`. `som-turns` increases. `som-last-utterance` becomes that line. |
| They answer, or `som-turns` reaches 2 | `som-standing` becomes `talking`. The observer applies this. A second greet is what raises `som-turns` to 2. |
| `You now follow <name>.` | `som-bond-company` becomes `following`. Standing stays. |
| `<Name> now follows you.` | That player can be grouped on a later opening. |
| `%t joins your group.` or `You join <name>'s group.` | `som-standing` becomes `grouped`. |
| `%t doesn't seem to want any followers.` | `som-bond-company` becomes `refused`. Standing stays. |
| `You stop following <name>.` | `following` clears. |
| They are in a fight against us | `som-standing` becomes `avoid`. |
| `<name> isn't following you.` or `But you are following someone else!` | The bond stays. `group` is not retried for that name this visit. |
| A missed send, as listed above | The attempt clears. Standing and company stay. |
| `You nod at <name>.` | A greet moves standing as a greet. A continue leaves standing. |
| `Nod your head off -- they aren't here.` | The attempt clears. Standing and company stay. |

## Tests a later implementation would keep

Hand-built bonds and a hand-built catalog. No telnet. No model request. The live suite stays out.

- A level child that returns `kill` still returns `kill` with the ranker installed.
- An owed tell is answered before any band is ordered. `solo` still answers.
- `social_due` false returns nothing.
- A player at `avoid`, an NPC, and a mobile are absent from the ordered band. Two players, one agentic, both `unknown`: the agentic player is greeted, including when the other player's `som-turns` is higher.
- `civil` orders the greet band and has no follow candidate. `solo` returns nothing for a room that contains a player.
- Two talking agentic players, equal `som-turns`: lowercase name. The same room with `som-turns` 3 and 0: the player with 3 leads the continue band. After that continue is recorded as `som-last-utterance`, the next opening skips that line and can continue the other.
- Two follow candidates, equal assertions: the lowercase agentic name. Different `som-turns`: the larger count is the one follow.
- `You now follow <name>.` leaves standing and sets `following`. The refusal sentence sets `refused` and leaves standing off `avoid`.
- A missed send leaves the order unchanged.
- A process with no personality section greets as the engine proposal greets, and constructs no ranker.
- The rank token is a band and a name. The telnet verb still comes from `CommandCatalog.pick` and from manner.

## Gaps this proposal leaves in place

There is still no path to a person. Speech and follow happen in the room the plan already entered. Channel lines stay unanswered. Incoming socials stay unparsed. The in-game description stays whatever the character already has. `goal.risk`, the notch, `practice.style`, the gear list, the area list, and the pace stay on the proposals that own them. One social act is sent per `play.social_every` window. The ranker does not remember an accept after `following` has been cleared, and it does not remember a refusal after some future line clears `refused`. Adding either memory is a new predicate on `Som-Social-Connection`, which this document does not declare.

## Phases

1. **Order.** The monotone order against hand-built bonds, with the disposition's filters applied first. No network library is required for this order. No telnet.
2. **Opening.** `Disposition.act` asks the ranker on an opening it already accepts. Equal evidence matches the current name order. A hunt, an owed reply, and a missing personality section stay as they are.
3. **Lines.** The observer updates listed above remain the only updates. The ranker's log note is present for a reordered band and absent from the saved bond. `play.defer` true sends no model request. The live suite stays out.

A numeric library is a later substitute for the sort, under the same directions and the same tests. It is not a phase this proposal requires. Parameters, if they appear, live with the ranker. They stay out of the component library, the player situation, and the agent-memory document.
