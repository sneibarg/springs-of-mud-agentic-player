# Authentication And Telnet

1. `connect <connection-name>` loads that entry from `resources/connections.json`. The password field is base64, matching `springs-of-mud-ui` `ConnectionSettings._deobfuscate_password`. `AuthClient.login(account_name, password)` posts `{"accountName", "password"}` to `auth.base_url` plus `auth.login_path` from `resources/agent.yml`. The connection `server_url` is not the auth service.
2. The auth token is the `Authorization` response header. `get_auth_headers()` sends it as a Bearer token for later REST calls. A value that already starts with `Bearer ` is not prefixed again.
3. The login body supplies `id` and `playerCharacterList`. `list` prints those character names. `logon <characterName>` accepts only one of those names. `PlayerSession` then connects with `TelnetClient` and sends one line:

```text
logon {"accountId":"<account id>","characterId":"<character id>","characterName":"<name>"}
```

That line is the contract in `springs-of-mud-server` `MessageCodec`: a `logon ` prefix plus JSON becomes `MessageType.AUTH`. The game server currently accepts `accountId`, `characterId`, and `characterName`. Keep the JWT off the telnet line so it does not land in game logs. Hold it on `AuthClient` for REST calls.

`auth.base_url` and `auth.login_path` in `resources/agent.yml` are required. The live auth service is `http://dragon:8169`. A saved connection does not replace that URL. Its telnet host and port are used when they are set. Otherwise telnet uses `telnet.host` and `telnet.port` from `agent.yml`.

After the playing prompt, [SessionBinding](EvidenceHandoff.md) checks the actual authenticated account and character IDs against the enabled agent and its KM player. Connection/authentication object changes, deployment changes, or a disconnect invalidate prior authority. A new login starts fresh live memory and retains the prior pending journal in review. Runtime object references and credentials are excluded from serialized identity. The auth request and telnet logon line are unchanged.

Embedded hosts can supply an ephemeral password provider or an `AuthenticatedContext` instead of reading saved connections. Parameterless `runtime.connect()` uses the service-defined agent account; an injected context is adopted without a second login request. Its service/account must match, and its character list is copied before use. Tokens remain on the runtime-owned REST client and are excluded from configuration, events, and game logon. See [Configuration](Configuration.md).

A [HostSession](HostSession.md) supplies an already logged-on connection and its copied authentication. Attachment validates account, character ID/name, auth service, and telnet endpoint before claiming the connection. No password login or telnet logon is repeated. Each manual-to-agent control lease receives a new runtime session wrapper, so existing binding checks invalidate prior authority.
