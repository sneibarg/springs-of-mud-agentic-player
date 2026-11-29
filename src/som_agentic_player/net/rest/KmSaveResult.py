from dataclasses import dataclass


@dataclass(frozen=True)
class KmSaveResult:
    ok: bool
    player: str
    file: str

    @classmethod
    def from_json(cls, data: dict) -> "KmSaveResult":
        if not isinstance(data, dict) or data.get("ok") is not True or not isinstance(data.get("player"), str) or not isinstance(data.get("file"), str) or not data["file"].strip():
            raise ValueError("KM player save did not confirm an exported resource")
        return cls(True, data["player"], data["file"])
