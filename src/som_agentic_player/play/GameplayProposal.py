from dataclasses import dataclass


@dataclass(frozen=True)
class GameplayProposal:
    command: str = ""
    conclusions: tuple = ()
    investigation_id: str = ""
    provision_context: str = ""
    training_context: str = ""
