import json
import logging
import re
from som_agentic_player.observe.HealerReader import healer_menu_speaker
from dataclasses import asdict

from typing import Callable, Iterable, Optional

from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.net.rest.KmClient import KmError
from som_agentic_player.net.rest.OllamaClient import OllamaClient, OllamaError
from som_agentic_player.bootstrap.CategoryLesson import CategoryLesson
from som_agentic_player.channel.CommandChannel import CommandChannel
from som_agentic_player.bootstrap.CommandLesson import CommandLesson
from som_agentic_player.bootstrap.HelpLesson import HelpLesson
from som_agentic_player.observe.HelpReader import parse_command_names, parse_help
from som_agentic_player.observe.WorldReader import parse_room
from som_agentic_player.text.OutputPatterns import match_output
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.bootstrap.BootstrapCompletion import BootstrapCompletion
from som_agentic_player.bootstrap.BootstrapLogging import enable_console_logging
from som_agentic_player.bootstrap.BootstrapExchange import BootstrapExchange
from som_agentic_player.bootstrap.KeepaliveCompletion import KeepaliveCompletion
from som_agentic_player.session.SessionKeepalive import SessionKeepalive
from som_agentic_player.channel.PlayError import PlayError, PromptTimeout
from som_agentic_player.knowledge.WorldKnowledge import HelpArticle, WorldKnowledge
from som_agentic_player.prompt.Prompt import Prompt
from som_agentic_player.prompt.PromptSubmission import PromptSubmission
from som_agentic_player.cli.ControlProtocol import BOOTSTRAP_BRANCHES

logger = logging.getLogger(__name__)


class Bootstrapper:
    """Build the agent's first picture of the game after a successful logon.

    Command categories come from the bare `help` index first. A command the
    index does not list is categorized from its own help page.
    """

    def __init__(self, session, agent_character_names: Iterable[str], self_character: str, channel: Optional[CommandChannel] = None, memory: Optional[WorkingMemory] = None, replace_existing: str = "Y", on_commands: Optional[Callable[[WorldKnowledge], None]] = None, prompts: Optional[dict] = None, ollama: Optional[OllamaClient] = None, defer: bool = False, player=None, request_prompt: bool = False, on_prompt=None, validate=None, on_progress=None, knowledge: Optional[WorldKnowledge] = None):
        self.channel = channel or CommandChannel(session.client, replace_existing=replace_existing)
        self.agent_character_names = {name.strip().lower() for name in agent_character_names if name and str(name).strip()}
        self.self_character = self_character.strip()
        self.memory = memory if memory is not None else WorkingMemory()
        self.knowledge = knowledge if knowledge is not None else WorldKnowledge()
        self.knowledge.commands.replace(self.knowledge.commands.merged_with(self.memory.command_knowledge).records())
        self.memory.command_knowledge = self.knowledge.commands
        self._on_commands = on_commands
        self._prompts = {str(name).strip().lower(): prompt for name, prompt in (prompts or {}).items()}
        self._ollama = ollama
        self._defer = defer
        self.player = player
        self.request_prompt = request_prompt
        self.on_prompt = on_prompt
        self.validate = validate
        self.on_progress = on_progress
        self._bound = False
        self._origin = "bootstrap"
        self._npc_roster_ready = False
        self.observations = ObservationPipeline(self.memory, self.knowledge, agent_character_names=self.agent_character_names, self_character=self.self_character)
        self._room_evidence = None
        self.keepalive = SessionKeepalive(self.channel, self.observations, validate=self._validate_connection)

    def _validate_connection(self) -> None:
        if self._bound and self.validate is not None:
            self.validate()

    def bootstrap(self, branch: str = "") -> WorldKnowledge:
        if branch:
            if branch not in BOOTSTRAP_BRANCHES:
                raise ValueError("Unknown bootstrap branch")
            return self._refresh(branch)
        self._origin = "bootstrap"
        enable_console_logging()
        progress = self.memory.session.bootstrap
        progress.begin(self.player.name if self.player is not None else "")
        logger.info("Bootstrap attempt %s started: character=%s defer=%s model_commands=%s request_prompt=%s.", progress.attempt_id, self.self_character, self._defer, self._can_learn_commands(), self.request_prompt)
        self.memory.session.clear_command_availability()
        try:
            self._notify_progress()
            if self.request_prompt:
                login_lines = self._exchange("")
            else:
                try:
                    login_lines = self.channel.read_until_prompt()
                except PlayError as exc:
                    self.observations.receive(exc.lines, "login", origin="bootstrap", complete=False)
                    raise
            self._receive(login_lines, "login", complete=self.channel.saw_prompt)
            if not self.channel.saw_prompt:
                raise PromptTimeout("No playing prompt after logon.", login_lines)
            if self.on_prompt is not None:
                self.on_prompt()
                self._bound = True
            if self.player is not None:
                try:
                    BootstrapCompletion(self.memory).reset(self.player)
                except KmError as exc:
                    progress.error = str(exc)
                    logger.warning("Bootstrap marker reset failed: %s", exc)
            progress.stages["login"] = True
            self._notify_progress()
            if self._defer or not self._can_learn_commands():
                self._read_server_help()
            else:
                self._learn_command_knowledge()
                self._publish_commands()
            help_records = [record for record in self.memory.session.evidence.records if record.observation_id in progress.required_ids and record.kind == "help"]
            progress.stages["help"] = bool(help_records)
            self._notify_progress()
            logger.info("Reading areas, players, and the current room.")
            self._receive(self._exchange("areas"), "areas")
            self._notify_progress()
            self._receive(self._exchange("who"), "who")
            self._notify_progress()
            look_lines = self._exchange("look")
            look_lines = self._observe_room(look_lines)
            if not self._defer:
                self._send_room_prompts(look_lines)
            self._consider_mobiles()
            progress.finish_collection()
            logger.info("Bootstrap collection finished: status=%s stages=%s required=%d; %s", progress.status, progress.stages, len(progress.required_ids), WorldKnowledge.summary(self.knowledge))
            self._notify_progress()
        except Exception as exc:
            logger.error("Bootstrap collection failed: error_type=%s stages=%s.", exc.__class__.__name__, progress.stages)
            progress.status = "incomplete"
            progress.error = str(exc)
            self._notify_progress()
            raise
        return self.knowledge

    def _refresh(self, branch: str) -> WorldKnowledge:
        """Refresh one branch without replacing the full bootstrap acceptance gate."""
        enable_console_logging()
        self._origin = "bootstrap_refresh"
        logger.info("Bootstrap refresh started: branch=%s character=%s defer=%s.", branch, self.self_character, self._defer)
        if self.request_prompt:
            lines = self._exchange("")
        else:
            try:
                lines = self.channel.read_until_prompt()
            except PlayError as exc:
                self.observations.receive(exc.lines, "login", origin=self._origin, complete=False)
                raise
        self._receive(lines, "login", complete=self.channel.saw_prompt)
        if not self.channel.saw_prompt:
            raise PromptTimeout("No playing prompt before bootstrap refresh.", lines)
        if self.on_prompt is not None:
            self.on_prompt()
            self._bound = True
        if branch == "commands":
            self.memory.session.clear_command_availability()
            if self._defer or not self._can_learn_commands():
                self._read_server_help()
            else:
                self._learn_command_knowledge()
                self._publish_commands()
        elif branch == "categories":
            if not self._defer and self._ollama is not None and "categories" in self._prompts:
                self.learn_categories(self._prompts["categories"], self._ollama)
            else:
                self._receive(self._exchange("help"), "help")
            self._publish_commands()
        elif branch == "help":
            names = self.commands_for_help()
            if not names:
                names = self._remember_commands()
            if not self._defer and self._ollama is not None and "help" in self._prompts:
                self.learn_help(self._prompts["help"], self._ollama, names=names)
            else:
                for name in names:
                    self._receive(self._exchange(f"help {name}"), f"help {name}")
            self._publish_commands()
        elif branch in {"areas", "who"}:
            self._receive(self._exchange(branch), branch)
        else:
            if branch in {"look", "mobs"} and self.memory.session.command_available("consider"):
                self._receive(self._exchange("who"), "who")
            lines = self._observe_room(self._exchange("look"))
            self._send_room_prompts(lines, names=None if branch == "look" else (branch,))
            if branch in {"look", "mobs"}:
                self._consider_mobiles()
        logger.info("Bootstrap refresh finished: branch=%s; %s", branch, WorldKnowledge.summary(self.knowledge))
        return self.knowledge

    def _consider_mobiles(self) -> None:
        session = self.memory.session
        if not session.room.current or not session.room.presence_complete or not self._npc_roster_ready or not session.command_available("consider") or session.pending_action is not None:
            return
        captured = (session.room.room_id, session.room.revision)
        beings = list(self.memory.current_beings())
        words = {being.being_id: [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z'-]*", being.name)] for being in beings}
        for being in beings:
            if being.kind == "player" or being.name.lower() == self.self_character.lower():
                continue
            if captured != (session.room.room_id, session.room.revision) or being not in self.memory.current_beings():
                break
            target = next((word for word in words[being.being_id] if word not in {"a", "an", "the", "some"} and sum(any(candidate.startswith(word) for candidate in tokens) for tokens in words.values()) == 1), "")
            if not target:
                logger.info("NPC discovery left %s unresolved: no unambiguous visible target keyword.", being.name)
                continue
            command = "consider " + target
            session.pending_action = PendingAction(command, target_id=being.being_id, room_id=session.room.room_id)
            self.memory.checkpoint()
            lines = self._exchange(command)
            if captured != (session.room.room_id, session.room.revision) or being not in self.memory.current_beings():
                self.observations.receive(lines, command, origin=self._origin, complete=False)
                session.pending_action = None
                self.memory.checkpoint()
                break
            self._receive(lines, command)
            session.pending_action = None
            self.memory.checkpoint()
            logger.info("NPC discovery considered %s: mark=%s type=%s attackable=%s.", being.name, being.consider_mark or "unknown", being.npc_type or "unknown", being.attackable)
        if captured == (session.room.room_id, session.room.revision):
            self._discover_healer()

    def _discover_healer(self) -> None:
        session = self.memory.session
        if not session.room.current or not session.room.presence_complete or not session.command_available("heal") or session.pending_action is not None:
            return
        if not any(being.kind != "player" and being.consider_mark in {"room", "mota"} and not being.npc_type for being in self.memory.current_beings()):
            return
        captured = (session.room.room_id, session.room.revision)
        session.pending_action = PendingAction("heal", room_id=session.room.room_id)
        self.memory.checkpoint()
        lines = self._exchange("heal")
        if captured == (session.room.room_id, session.room.revision) and healer_menu_speaker(lines):
            self._receive(lines, "heal")
        else:
            session.evidence.append("server_response", origin=self._origin, command="heal", lines=lines, payload={"complete": True, "prompt": getattr(self.channel, "last_prompt", ""), "classification_applied": False})
        session.pending_action = None
        self.memory.checkpoint()

    def _enrich(self, name, response, **kwargs):
        return self.observations.enrich(name, response, origin=self._origin, **kwargs)

    def _notify_progress(self) -> None:
        if self.on_progress is not None:
            self.on_progress()

    def _exchange(self, command: str) -> list[str]:
        logger.info("Bootstrap requesting %r.", command)
        lines = BootstrapExchange(self.channel, self.observations, validate=self.validate if self._bound else None, origin=self._origin).exchange(command)
        logger.info("Bootstrap reply to %r: lines=%d prompt=%r preview=%r.", command, len(lines), getattr(self.channel, "last_prompt", ""), [line[:200] for line in lines[:3]])
        return lines

    def _receive(self, lines: list[str], command: str, *, complete: bool = True, source_ids=()):
        record = self.observations.receive(lines, command, origin=self._origin, prompt=getattr(self.channel, "last_prompt", ""), allow_partial_room=True, complete=complete, source_ids=source_ids)
        if command == "who":
            self._npc_roster_ready = complete and bool(record.payload.get("players"))
        if command == "commands":
            logger.info("Bootstrap parsed %d available commands: %s.", len(record.payload.get("available", [])), record.payload.get("available", []))
        progress = self.memory.session.bootstrap
        if complete and progress.status == "collecting" and self._origin == "bootstrap":
            if command == "commands":
                progress.stages["commands"] = bool(record.payload["available"])
            elif command == "areas":
                progress.stages["areas"] = bool(record.payload["areas"])
            elif command == "who":
                progress.stages["who"] = bool(record.payload["players"])
            elif command == "look":
                progress.stages["look"] = record.payload["complete"]
        return record

    def learn_commands(self, prompt: Prompt, client: OllamaClient) -> CommandLesson:
        """Remember the `commands` list, then ask the commands prompt to read it.

        The user message is the server text. The system text and schema come from
        the `commands` prompt. The raw model text is kept for prompt review.
        """
        logger.info("Remembering the commands the server made available.")
        lines = self._exchange("commands")
        names = parse_command_names(lines)
        source = self._receive(lines, "commands")
        if self._defer:
            logger.info("Deferring the commands prompt.")
            self._publish_commands()
            return CommandLesson(prompt={}, response="", commands=names)
        try:
            request = _commands_submission(prompt, "\n".join(lines)).to_request()
        except ValueError as exc:
            self._enrich("commands", "", source_id=source.observation_id, error=str(exc))
            return CommandLesson(prompt={}, response="", commands=names, error=str(exc))
        try:
            response = KeepaliveCompletion(client, self.keepalive).complete(request)
            error = ""
        except OllamaError as exc:
            response = ""
            error = str(exc)
        self._enrich("commands", response, source_id=source.observation_id, error=error)
        return CommandLesson(prompt=request, response=response, commands=names, error=error)

    def learn_categories(self, prompt: Prompt, client: OllamaClient) -> CategoryLesson:
        """Read bare `help` and store each listed command's category.

        The user message is the server text. The system text and schema come
        from the `categories` prompt. A category already stored is left in place.
        """
        logger.info("Reading command categories from the help index.")
        lines = self._exchange("help")
        source = self._receive(lines, "help")
        if self._defer:
            logger.info("Deferring the categories prompt.")
            return CategoryLesson(prompt={}, response="")
        try:
            request = _submission(prompt, "\n".join(lines), "{categories}").to_request()
        except ValueError as exc:
            self._enrich("categories", "", source_id=source.observation_id, error=str(exc))
            return CategoryLesson(prompt={}, response="", error=str(exc))
        try:
            response = KeepaliveCompletion(client, self.keepalive).complete(request)
            error = ""
        except OllamaError as exc:
            response = ""
            error = str(exc)
        lesson = CategoryLesson(prompt=request, response=response, error=error)
        parsed, _parse_error = lesson.parsed_categories()
        if parsed:
            self._remember_categories(parsed)
        self._enrich("categories", response, source_id=source.observation_id, error=error or _parse_error, applied=bool(parsed))
        return lesson

    def learn_help(self, prompt: Prompt, client: OllamaClient, names: list[str] | None = None, on_lesson=None) -> list[HelpLesson]:
        """Read `help` for each command and store the help prompt's topics.

        The user message is the server page. The system text and schema come from
        the `help` prompt. A command the columnar list omitted still gets a page
        when it is already stored. When its category is empty, that request also
        asks for one category. Each raw model response is kept for prompt review.
        """
        command_names = self.commands_for_help(names)
        categories = _known_categories(self.knowledge)
        lessons = []
        total = len(command_names)
        for index, name in enumerate(command_names, start=1):
            logger.info("Reading help for %s (%s/%s).", name, index, total)
            current = self.knowledge.commands.named(name)
            needs_category = current is None or not current.category.strip()
            lines = self._exchange(f"help {name}")
            source = self._receive(lines, f"help {name}")
            empty_page = not any(line.strip() for line in lines)
            if self._defer or empty_page:
                if empty_page:
                    logger.warning("Server returned an empty help page for %s followed by a playing prompt; retaining missing help without a model request.", name)
                lessons.append(HelpLesson(command=name, prompt={}, response="", error="Server returned an empty help page" if empty_page else ""))
                if on_lesson is not None:
                    on_lesson(lessons[-1])
                continue
            lesson = _ask_help(prompt, KeepaliveCompletion(client, self.keepalive), name, lines, categories if needs_category else None)
            self._remember_help(name, lines, lesson)
            if needs_category:
                category, _category_error = lesson.parsed_category()
                if category:
                    self.knowledge.remember_command(name, category=category)
            parsed, parse_error = lesson.parsed_help()
            self._enrich(f"help {name}", lesson.response, source_id=source.observation_id, error=lesson.error or parse_error, applied=parsed is not None)
            lessons.append(lesson)
            if on_lesson is not None:
                on_lesson(lesson)
        return lessons

    def commands_for_help(self, listed: list[str] | None = None) -> list[str]:
        """Names to read with `help`, in the order their pages should be fetched.

        The columnar `commands` list comes first. A command already stored from
        the help index and missing from that list, such as `!`, is appended.
        Passing no list uses every learned command description, including index-only names.
        """
        names = []
        seen: set[str] = set()
        for name in listed or []:
            token = name.strip().lower()
            if not token or token in seen:
                continue
            seen.add(token)
            names.append(token)
        for command in self.knowledge.command_records():
            if command.name not in seen:
                seen.add(command.name)
                names.append(command.name)
        return names

    def _remember_categories(self, categories: list[dict]) -> None:
        for category in categories:
            for name in category["commands"]:
                current = self.knowledge.commands.named(name)
                if current is not None and current.category.strip():
                    continue
                self.knowledge.remember_command(name, category=category["name"])

    def _remember_server_help(self, name: str, lines: list[str]) -> None:
        """Store one server help page without asking Ollama."""
        self._receive(lines, f"help {name}")

    def _remember_help(self, name: str, lines: list[str], lesson: HelpLesson) -> None:
        topic = parse_help(name, lines)
        parsed, _parse_error = lesson.parsed_help()
        self.knowledge.remember_command(name)
        if parsed is None:
            self.knowledge.remember_help(topic)
            return
        articles = [HelpArticle(keyword=item["keyword"], text=item["text"]) for item in parsed["topics"]]
        topic.missing = parsed["missing"]
        topic.topics = articles
        if articles:
            topic.keyword = articles[0].keyword
            topic.text = _help_text(articles)
            self.knowledge.remember_command(name, help_text=topic.text)
        else:
            topic.keyword = ""
            topic.text = ""
        self.knowledge.remember_help(topic)

    def _publish_commands(self) -> None:
        """Fill server-help gaps and publish the knowledge checkpoint when a saver is installed."""
        for command in self.knowledge.command_records():
            if command.help_text.strip():
                continue
            topic = self.knowledge.help_for(command.name)
            if topic is not None and str(topic.text or "").strip():
                self.knowledge.remember_command(command.name, help_text=topic.text.strip())
        if self._on_commands is not None:
            self._on_commands(self.knowledge)

    def _can_learn_commands(self) -> bool:
        """True when the live command bootstrap can run: categories, commands, help, and Ollama."""
        return self._ollama is not None and all(name in self._prompts for name in ("categories", "commands", "help"))

    def _learn_command_knowledge(self) -> None:
        """The same order as the live command bootstrap.

        Bare `help` supplies categories. `commands` adds the columnar list
        without clearing those categories. `help <name>` then covers that list
        plus any index command the list omitted, and stores each extracted topic.
        """
        self.learn_categories(self._prompts["categories"], self._ollama)
        lesson = self.learn_commands(self._prompts["commands"], self._ollama)
        self.learn_help(self._prompts["help"], self._ollama, names=self.commands_for_help(lesson.commands))

    def _read_server_help(self) -> None:
        """Store the server command list and each help page without asking Ollama."""
        command_names = self._remember_commands()
        logger.info("Reading help for the commands the server made available.")
        for index, name in enumerate(command_names, start=1):
            logger.info("Reading raw help for %s (%d/%d).", name, index, len(command_names))
            self._receive(self._exchange(f"help {name}"), f"help {name}")
        self._publish_commands()

    def _remember_commands(self) -> list[str]:
        """Store the names from `commands`. This step does not categorize them."""
        logger.info("Remembering the commands the server made available.")
        record = self._receive(self._exchange("commands"), "commands")
        return record.payload["available"]

    def _observe_room(self, lines: list[str]) -> list[str]:
        sources = ()
        observation = parse_room(lines, list(self.knowledge.players.values()))
        if observation.room.name and not observation.complete and self.memory.session.command_available("exits"):
            logger.info("Look omitted its exits section; requesting the observed exits command.")
            journal = self.memory.session.evidence
            look = journal.append("server_response", origin=self._origin, command="look", lines=lines, payload={"complete": True, "prompt": self.channel.last_prompt})
            room_revision = (self.memory.session.room.room_id, self.memory.session.room.revision)
            exits_lines = self._exchange("exits")
            exits = journal.append("server_response", origin=self._origin, command="exits", lines=exits_lines, payload={"complete": True, "prompt": self.channel.last_prompt})
            sources = (look.observation_id, exits.observation_id)
            exit_rows = any(line.strip().split()[0].lower() in {"north", "east", "south", "west", "up", "down"} for line in exits_lines if line.strip()) or any(line.strip().lower() in {"none", "none.", "[none]", "[exits: none]"} for line in exits_lines)
            if exit_rows and any(match_output("exit_header", line.strip()) is not None for line in exits_lines) and room_revision == (self.memory.session.room.room_id, self.memory.session.room.revision):
                lines = lines + exits_lines
            else:
                logger.warning("Separate exits reply could not complete the captured room observation.")
        self._room_evidence = self._receive(lines, "look", source_ids=sources)
        if not self._room_evidence.payload.get("complete"):
            logger.warning("Bootstrap look is incomplete; full server reply: %r", lines)
        return lines

    def _send_room_prompts(self, lines: list[str], *, names=None) -> None:
        """Send the printed room as the user text of the room prompts."""
        if self._defer or self._ollama is None:
            return
        text = "\n".join(lines)
        source = self._room_evidence
        if source is None:
            source = self._receive(lines, "look")
        observed_room_id = source.payload["visit"]["room_id"]
        observed_revision = source.payload["visit"]["revision"]
        for name in _ROOM_PROMPTS if names is None else names:
            prompt = self._prompts.get(name)
            if prompt is None:
                continue
            try:
                request = prompt.for_text(text).to_request()
            except ValueError as exc:
                logger.warning("Room prompt %s was not sent: %s", name, exc)
                self._enrich(name, "", source_id=source.observation_id, error=str(exc))
                continue
            logger.info("Sending the room printout as the user prompt for %s.", name)
            try:
                response = KeepaliveCompletion(self._ollama, self.keepalive).complete(request)
            except OllamaError as exc:
                logger.warning("Room prompt %s failed: %s", name, exc)
                self._enrich(name, "", source_id=source.observation_id, error=str(exc))
                continue
            applied = False
            if name == "look":
                applied = self._remember_look_items(response, room_id=observed_room_id, revision=observed_revision)
            room = self.memory.room_by_id(observed_room_id)
            self._enrich(name, response, source_id=source.observation_id, applied=applied, payload={"room_id": observed_room_id, "revision": observed_revision, "applied_fields": ["items"] if applied else [], "items": [asdict(item) for item in room.items] if applied and room is not None else []})

    def _remember_look_items(self, response: str, *, room_id: str | None = None, revision: int | None = None) -> bool:
        """Store the look prompt's items on the session room.

        A sign named in the description is one of those items. Later play
        reads the saved room instead of asking the model again.
        """
        try:
            parsed = json.loads(response)
        except json.JSONDecodeError:
            logger.warning("Room prompt look was not stored: the response was not JSON.")
            return False
        if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
            logger.warning("Room prompt look was not stored: the response did not list items.")
            return False
        visit = self.memory.session.room
        identifier = room_id if room_id is not None else visit.room_id
        observed_revision = revision if revision is not None else visit.revision
        if not self.memory.apply_room_items(identifier, observed_revision, parsed["items"]):
            logger.info("Discarded look enrichment for an older room observation.")
            return False
        return True


def _commands_submission(prompt: Prompt, command_text: str) -> PromptSubmission:
    return _submission(prompt, command_text, "{commands}")


def _ask_help(prompt: Prompt, client: OllamaClient, command: str, lines: list[str], categories: list[str] | None = None) -> HelpLesson:
    requested = categories is not None
    try:
        request = _submission(prompt, "\n".join(lines), "{help}").to_request()
    except ValueError as exc:
        return HelpLesson(command=command, prompt={}, response="", error=str(exc), category_requested=requested)
    if requested:
        request = _with_category(request, command, categories)
    try:
        response = client.complete(request)
        error = ""
    except OllamaError as exc:
        response = ""
        error = str(exc)
    return HelpLesson(command=command, prompt=request, response=response, error=error, category_requested=requested)


def _with_category(request: dict, command: str, categories: list[str]) -> dict:
    body = dict(request)
    system = body.get("system") if isinstance(body.get("system"), str) else ""
    body["system"] = system.rstrip() + "\n\n" + _category_instruction(command, categories)
    schema = json.loads(json.dumps(body.get("jsonSchema") or {"type": "object"}))
    properties = schema.setdefault("properties", {})
    properties["category"] = {"type": "string"}
    required = schema.setdefault("required", [])
    if "category" not in required:
        required.append("category")
    body["jsonSchema"] = schema
    return body


def _category_instruction(command: str, categories: list[str]) -> str:
    lines = ["The category for this command is not known yet.", f"The command name is {command}."]
    if categories:
        lines.append("Choose exactly one of these category names and copy it exactly: " + ", ".join(categories) + ".")
        lines.append("Do not invent a category name.")
    else:
        lines.append("Choose a short category name for this command.")
    lines.append('Add a "category" string to the JSON object.')
    lines.append( 'If the page is exactly "No help on that word.", return missing true, an empty topics list, and the category.')
    lines.append("If the page has help text, return the topics and the category.")
    return "\n".join(lines)


def _known_categories(knowledge: WorldKnowledge) -> list[str]:
    names = []
    seen: set[str] = set()
    for command in knowledge.command_records():
        category = command.category.strip().lower()
        if category and category not in seen:
            seen.add(category)
            names.append(category)
    return names


_ROOM_PROMPTS = ("look", "items", "exits", "mobs")


def _submission(prompt: Prompt, server_text: str, placeholder: str) -> PromptSubmission:
    """The user message is the server text. A sample stored on the prompt is not sent."""
    submission = prompt.for_text(server_text)
    if placeholder in prompt.user and placeholder in submission.user:
        raise ValueError(f"Prompt '{prompt.name}' did not fill {placeholder}.")
    return submission


def _help_text(articles: list[HelpArticle]) -> str:
    if len(articles) == 1:
        return articles[0].text.strip() or articles[0].keyword
    return "\n\n".join(f"{article.keyword}\n{article.text}".strip() for article in articles)
