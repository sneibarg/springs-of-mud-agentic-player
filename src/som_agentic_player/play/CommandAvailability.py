from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.channel.CommandChannel import CommandChannel
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.channel.PlayError import PlayError, PromptTimeout
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge


def restore_commands(channel: CommandChannel, memory: WorkingMemory, knowledge: WorldKnowledge, *, on_prompt=None, validate=None) -> None:
    """Restore descriptions, then verify availability once for this logged-on session."""
    memory.session.clear_command_availability()
    knowledge.commands.replace(memory.command_knowledge.merged_with(knowledge.commands).records())
    memory.command_knowledge = knowledge.commands
    observations = ObservationPipeline(memory, knowledge)
    try:
        lines = channel.read_until_prompt()
    except PlayError as exc:
        observations.receive(exc.lines, "login", origin="restore", complete=False)
        raise
    observations.receive(lines, "login", origin="restore", prompt=channel.last_prompt, complete=channel.saw_prompt)
    if not channel.saw_prompt:
        raise PromptTimeout("No playing prompt before command availability verification.")
    if on_prompt is not None:
        on_prompt()
    try:
        if validate is not None:
            validate()
        lines = channel.exchange("commands")
        if validate is not None:
            validate()
    except PlayError as exc:
        observations.receive(exc.lines, "commands", origin="restore", complete=False)
        raise
    record = observations.receive(lines, "commands", origin="restore", prompt=channel.last_prompt)
    names = record.payload["available"]
    for name in names:
        command = knowledge.commands.named(name)
        topic = knowledge.help_for(name)
        if command is not None and not command.help_text and topic is not None:
            knowledge.remember_command(name, help_text=topic.text or "")
    memory.session.last_prompt = channel.last_prompt
