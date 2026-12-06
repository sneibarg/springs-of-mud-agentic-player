from dataclasses import dataclass, field
from urllib.parse import urlsplit

from som_agentic_player.net.rest.AuthResponse import AuthResponse


@dataclass(frozen=True)
class AuthenticatedContext:
    """Host-supplied REST authentication, with no game socket or credential file."""

    auth_base_url: str
    auth: AuthResponse = field(repr=False)
    jwt_token: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.auth_base_url, str):
            raise ValueError("Authenticated context requires an auth service URL")
        origin = self.auth_base_url.strip().rstrip("/")
        try:
            parsed = urlsplit(origin)
            valid = parsed.scheme in ("http", "https") and parsed.hostname and parsed.port != 0 and parsed.username is None and parsed.password is None and not parsed.query and not parsed.fragment and not any(character.isspace() for character in origin)
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Authenticated context requires an auth service URL without credentials")
        if self.jwt_token is not None and (not isinstance(self.jwt_token, str) or "\r" in self.jwt_token or "\n" in self.jwt_token):
            raise ValueError("Authenticated context token must be a string or None")
        object.__setattr__(self, "auth_base_url", origin)
        object.__setattr__(self, "auth", self.snapshot())

    def snapshot(self) -> AuthResponse:
        if not isinstance(self.auth, AuthResponse):
            raise ValueError("Authenticated context requires an AuthResponse")
        auth = self.auth
        if not isinstance(auth.id, str) or not auth.id.strip() or not isinstance(auth.account_name, str) or not auth.account_name.strip():
            raise ValueError("Authenticated context requires account ID and name")
        return AuthResponse.from_json({"id": auth.id, "accountName": auth.account_name, "firstName": auth.first_name, "lastName": auth.last_name, "emailAddress": auth.email_address, "playerCharacterList": [{"id": item.id, "name": item.name, "level": item.level} for item in auth.player_character_list]})

    def matches_service(self, base_url: str) -> bool:
        expected = urlsplit(base_url)
        actual = urlsplit(self.auth_base_url)
        return (expected.scheme, expected.hostname, expected.port or (443 if expected.scheme == "https" else 80), expected.path.rstrip("/")) == (actual.scheme, actual.hostname, actual.port or (443 if actual.scheme == "https" else 80), actual.path.rstrip("/"))

    @classmethod
    def from_json(cls, data: dict, *, auth_base_url: str, jwt_token: str | None = None) -> "AuthenticatedContext":
        return cls(auth_base_url=auth_base_url, auth=AuthResponse.from_json(data), jwt_token=jwt_token)
