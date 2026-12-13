# Authentication And Telnet

1. `connect <connection-name>` loads that entry from `resources/connections.json`. The password field is base64, matching `springs-of-mud-ui` `ConnectionSettings._deobfuscate_password`. `AuthClient.login(account_name, password)` posts `{"accountName", "password"}` to the selected connection's `server_url` plus configured `auth.login_path`, matching the human UI pane. An empty `server_url` falls back to configured `auth.base_url`. Embedded credentials, query strings, and fragments are rejected so authentication endpoints cannot leak credentials into deployment identity.
2. The auth token is the `Authorization` response header. `get_auth_headers()` sends it as a Bearer token for later REST calls. A value that already starts with `Bearer ` is not prefixed again.
3. The login body supplies `id` and `playerCharacterList`. `list` prints those character names. `logon <characterName>` accepts only one of those names. `PlayerSession` then connects with `TelnetClient` and sends one line:

```text
logon {"accountId":"<account id>","characterId":"<character id>","characterName":"<name>"}
```

That line is the contract in `springs-of-mud-server` `MessageCodec`: a `logon ` prefix plus JSON becomes `MessageType.AUTH`. The game server currently accepts `accountId`, `characterId`, and `characterName`. Keep the JWT off the telnet line so it does not land in game logs. Hold it on `AuthClient` for REST calls.

`auth.base_url` and `auth.login_path` in `resources/agent.yml` are required. They supply defaults for ephemeral credentials and saved profiles without an authentication URL. A saved profile's nonempty `server_url` selects the auth service for that connection. After successful login, the effective URL is retained for session/deployment binding; a failed profile switch preserves the previous authentication and endpoint. Its telnet host and port are used when they are set. Otherwise telnet uses `telnet.host` and `telnet.port` from `agent.yml`.

After opening telnet for the configured agent character, the runtime's `logon` operation reads that player's KM situation into WorldKnowledge before returning. `wk` can browse it immediately in idle mode. The snapshot read validates the selected login before and after the KM request, but does not consume the pending login prompt or authorize gameplay. Play still verifies that prompt and current server commands. Failed KM loading returns retryable `knowledge_load_failed` for logon, leaves the connection idle, and exposes no stale snapshot from the prior login; subsequent play/bootstrap can retry. Logging on another available character does not load the configured player's situation.

After the playing prompt, [SessionBinding](EvidenceHandoff.md) checks the actual authenticated account and character IDs against the enabled agent and its KM player. Connection/authentication object changes, deployment changes, or a disconnect invalidate prior authority. A new login starts fresh live memory and retains the prior pending journal in review. Runtime object references and credentials are excluded from serialized identity. The auth request and telnet logon line are unchanged.

Embedded hosts can supply an ephemeral password provider or an `AuthenticatedContext` instead of reading saved connections. Parameterless `runtime.connect()` uses the service-defined agent account; an injected context is adopted without a second login request. Its service/account must match, and its character list is copied before use. Tokens remain on the runtime-owned REST client and are excluded from configuration, events, and game logon. See [Configuration](Configuration.md).

A [HostSession](HostSession.md) supplies an already logged-on connection and its copied authentication. Attachment validates account, character ID/name, auth service, and telnet endpoint before claiming the connection. No password login or telnet logon is repeated. Each manual-to-agent control lease receives a new runtime session wrapper, so existing binding checks invalidate prior authority.

An embedded UI supplies its active installation catalog through public `AgentConfig.connections_path`; the runtime does not copy credentials or infer another checkout's catalog. `connect` authenticates only. `list` in the operator console lists the returned characters, then `logon` opens telnet. In the human UI console, the corresponding local character-list command is `ui-list`; bare `list` is a game command.
