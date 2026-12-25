# Authentication And Telnet

## Authentication sources

`auth.base_url` and `auth.login_path` are required configuration. Saved profiles come from `AgentConfig.connections_path` (`connections.path` in YAML), not a hard-coded catalog. Embedded applications supply their installation's catalog explicitly. See [Configuration](Configuration.md).

| Source | Behavior |
| --- | --- |
| Saved profile | `connect <name>` selects a profile case-insensitively. Parameterless `runtime.connect()` selects the first profile matching the service-defined agent account. Its password is base64-obfuscated, matching the UI format. |
| `credentials_provider` | Parameterless `runtime.connect()` requests the configured agent account's ephemeral password and uses the configured auth endpoint. |
| `authenticated_context` | Adopts a copied account/character list without another password login. The auth service and account must match configuration. |
| `host_session` | Supplies copied authentication and an existing game connection; no REST login or telnet logon is repeated. |

Injected sources bypass catalog loading. A password provider and authenticated context are mutually exclusive; HostSession supplies its own authentication. An explicit `runtime.connect(name)` selects a saved profile rather than the injected source; host-managed sessions reject connect/logon operations.

## REST login

`AuthClient.login()` posts `accountName` and `password` as JSON. The endpoint combines the profile's nonempty `server_url` (otherwise configured `auth.base_url`) with `auth.login_path`. Authentication URLs must be HTTP(S), without embedded credentials, query strings, fragments, or whitespace. Successful login retains the effective URL for deployment binding; a failed profile switch preserves the previous authentication and endpoint.

The response supplies the account `id` and `playerCharacterList`. The optional `Authorization` header is retained on the runtime-owned AuthClient. `get_auth_headers()` adds a Bearer prefix unless already present; without a token it returns no auth headers. A successful login body without that header is accepted, although `AuthClient.is_authenticated()` requires both account data and a token. Tokens and passwords are excluded from configuration, events, and game logon.

## Telnet logon and knowledge

`connect` authenticates only. Operator `list` displays returned characters; `logon <characterName>` selects one case-insensitively. PlayerSession opens telnet using the profile's host/port overrides or configured defaults and sends:

```text
logon {"accountId":"<account id>","characterId":"<character id>","characterName":"<name>"}
```

The JWT is absent from this line. A replacement session is installed after connection and send succeed; then the previous session closes. Sending logon does not consume or confirm the server's playing prompt. Telnet negotiation still refuses `WILL` with `DONT` and `DO` with `WONT`.

For the configured agent account/character, the runtime's logon operation also loads its retained KM situation into WorldKnowledge before returning. `wk` can browse it while idle. This read validates the selected login before/after the request without consuming login input. Failure raises retryable `knowledge_load_failed`, leaves the connection logged on and idle, and exposes no previous-login snapshot. Play/bootstrap can retry; another character's logon does not load the configured player's situation.

## Session authority and embedded hosts

SessionBinding validates the enabled agent, authenticated account/character IDs, KM player, and connected transport before reading knowledge. Preparation archives prior session evidence when needed for identity-checked recovery; activation requires a playing prompt. Play/bootstrap also verifies current command availability. A successful login or knowledge read alone cannot authorize gameplay.

Authentication/connection replacement, deployment changes, or disconnect invalidate prior authority. Archived pending journals support recovery, independently of the operator review queue; historical presence never becomes current authority. Serialized identity excludes credentials and live object references. See [Evidence Handoff](EvidenceHandoff.md) and [Runtime Persistence](RuntimePersistence.md).

HostSession attachment validates auth service/account, character ID/name, and configured telnet endpoint. Attachment initially leaves command ownership manual; play/bootstrap acquires a lease with a new session wrapper, and `manual()` returns it only after the exchange is fully observed. See [Host Sessions](HostSession.md) and [Agent Runtime](AgentRuntime.md).
