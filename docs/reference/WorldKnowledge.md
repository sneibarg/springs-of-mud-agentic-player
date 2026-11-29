# World Knowledge

WorldKnowledge holds current-process observation descriptions and exposes the [typed KM knowledge view](KnowledgeView.md). Bootstrap and queries of the knowledge base populate that view. ObservationPipeline retains source-attributed evidence and updates local descriptions; current presence and command availability remain on WorkingMemory.

The pre-KM world-knowledge snapshot store has been removed. There is no KnowledgeClient, legacy document import, knowledge-path setting, or GET/PUT call to `/api/v1/agent-knowledge`. A fresh process bootstraps unless its supported KM-era runtime checkpoint supplies command descriptions; restored descriptions still require one new server `commands` exchange. Help-only documents no longer skip bootstrap.

`to_checkpoint` / `from_checkpoint` serialize only the local description portion of an authenticated runtime checkpoint. They do not restore a service document or include character/agent REST identity metadata. `apply_checkpoint` replaces descriptions atomically without granting presence or availability. Typed conclusions and caches are excluded from checkpoint descriptions; revision changes invalidate them.

KnowledgeQueries evaluates commands, area choice, routes, remembered mobile destinations, aggression, and gear recovery in the bound KM player. Callers inspect explicit result status and freshness. No route or predicted gear result establishes observed completion. See [Feedback-driven Gameplay](FeedbackGameplay.md), [Evidence Handoff](EvidenceHandoff.md), and [Runtime Persistence](RuntimePersistence.md).
