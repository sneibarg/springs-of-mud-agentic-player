import os
import sys
import unittest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.SessionBeing import SessionBeing
from som_agentic_player.memory.SessionRoom import SessionRoom
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.channel.CommandChannel import CommandChannel, PromptTimeout
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.memory.PlayClock import PlayClock
from som_agentic_player.knowledge.WorldKnowledge import PlayerRecord, RoomSnapshot, WorldKnowledge


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _QueueClient:
    def __init__(self):
        self.connected = True
        self.sent: list[str] = []
        self.pending: list[str] = []
        self.on_send: dict[str, list[str]] = {}

    def send_line(self, text: str) -> None:
        self.sent.append(text)
        self.pending.extend(self.on_send.get(text, []))

    def poll_line(self):
        if self.pending:
            return self.pending.pop(0)
        return None


class _Km:
    def __init__(self, attempts="nil", *, notch="steady", rule="10", pace=""):
        self.attempts = attempts
        self.notch = notch
        self.rule = rule
        self.pace = pace
        self.questions = []

    def baseline(self, expressions):
        self.questions.append(list(expressions))
        answers = [KmAnswer(ok=True, answer="(*Frame)")] * len(expressions)
        if self.pace:
            answers[-5] = KmAnswer(ok=True, answer=f"({self.pace})")
        answers[-4] = KmAnswer(ok=True, answer=f"({self.notch})")
        answers[-3] = KmAnswer(ok=True, answer="(0)")
        answers[-2] = KmAnswer(ok=True, answer=f"({self.rule})")
        answers[-1] = KmAnswer(ok=True, answer=self.attempts)
        return answers


class _Situation:
    def __init__(self, attempts="nil"):
        self.name = "Player-test-Example"
        self.attempts = attempts
        self.queries = []
        self.assertions = []

    def query(self, expression):
        self.queries.append(expression)
        if "som-attempts" in expression:
            return KmAnswer(ok=True, answer=self.attempts)
        if "som-notch" in expression:
            return KmAnswer(ok=True, answer="(steady)")
        if "som-cooldown" in expression:
            return KmAnswer(ok=True, answer="(0)")
        if "som-licensed-rule" in expression:
            return KmAnswer(ok=True, answer="(10)")
        return KmAnswer(ok=True, answer="nil")

    def assert_expression(self, expression):
        self.assertions.append(expression)
        return KmAnswer(ok=True, answer="(*Frame)")


def _channel(client: _QueueClient) -> CommandChannel:
    clock = _Clock()
    return CommandChannel(client, timeout_s=0.2, poll_interval_s=0.1, clock=clock, sleep=clock.sleep)


def _witness_kill(engine, name="a goblin"):
    visit = engine.memory.session.room
    engine.memory.observe_room(visit.name, exits=list(visit.exits), beings=[SessionBeing(name, "mobile")], room_id=visit.room_id)
    engine.observations.feed([f"{name} is DEAD!!"], f"kill {name}", origin="gameplay", prompt="<30hp 100m 100mv>")


def _engine(client, km, *, goal=True, room_current=False, clock=None, commands=None, player=None):
    memory = WorkingMemory()
    if clock is not None:
        memory.session.progress = clock
    memory.observe_commands(commands or ["look", "score", "north", "flee", "kill", "save", "consider"])
    knowledge = WorldKnowledge()
    if room_current:
        knowledge.room = RoomSnapshot(name="The Temple of Mota", description="", exits=["north"])
    level_goal = LevelGoal(target_level=5, risk="cautious", minutes=0) if goal else None
    return GameplayEngine(_channel(client), memory, knowledge, km, goal=level_goal, room_current=room_current, player=player)


_SCORE = ["You are Example the novice, level 1, 17 years old (0 hours).", "You have 30/30 hit, 100/100 mana, 100/100 movement.", "You need 1000 exp to level.", "You are standing.", "<30hp 100m 100mv>"]
_LOOK = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "a goblin is here.", "<30hp 100m 100mv>"]


class TestGameplayEngine(unittest.TestCase):
    def test_recreating_the_engine_preserves_progress_fresh_readings_and_combat(self):
        client = _QueueClient()
        client.on_send["look"] = list(_LOOK)
        client.on_send["score"] = list(_SCORE)
        client.on_send["consider a goblin"] = ["A goblin looks like an easy kill.", "<30hp 100m 100mv>"]
        client.on_send["kill a goblin"] = ["You attack a goblin.", "<10hp 100m 100mv>"]
        client.on_send["flee"] = ["You flee north.", "<10hp 100m 100mv>"]
        km = _Km('((:args survey "information / communication" consider "a goblin"))')
        engine = _engine(client, km)
        self.assertEqual(engine.step(), "look")
        self.assertEqual(engine.step(), "score")
        self.assertEqual(engine.step(), "consider a goblin")
        session = engine.memory.session
        session.progress.cooldown_steps = 4
        session.progress.saves = 2
        session.areas_unread = True

        km.attempts = '((:args engage combat kill "a goblin"))'
        recreated = GameplayEngine(_channel(client), engine.memory, engine.knowledge, km, goal=engine.goal)
        self.assertIs(recreated.memory.session, session)
        self.assertEqual(session.progress.cooldown_steps, 4)
        self.assertEqual(session.progress.saves, 2)
        self.assertEqual(recreated.step(), "kill a goblin")
        question = "\n".join(km.questions[-1])
        self.assertIn("(som-outlook (safe))", question)
        self.assertIn("(som-fresh (t))", question)
        self.assertIn("(som-score-count (1))", question)
        self.assertIn("(som-cooldown-steps (4))", question)
        self.assertIn("(som-saves (2))", question)
        self.assertTrue(session.combat.fighting)
        self.assertIn(engine.memory.resolve_current_being("a goblin").being_id, session.combat.engaged)
        self.assertIsNone(session.pending_action)

        questions = len(km.questions)
        after_attack = GameplayEngine(_channel(client), engine.memory, engine.knowledge, km, goal=engine.goal)
        self.assertEqual(after_attack.channel.last_prompt, "")
        self.assertEqual(after_attack.step(), "flee")
        self.assertEqual(len(km.questions), questions)
        self.assertFalse(session.combat.fighting)
        self.assertEqual(client.sent, ["look", "score", "consider a goblin", "kill a goblin", "flee"])

    def test_recreating_the_engine_preserves_tried_exits_and_uninvited_threats(self):
        client = _QueueClient()
        client.on_send["north"] = ["You cannot go that way.", "<30hp 100m 100mv>"]
        client.on_send["look"] = ["The Temple of Mota", "Obvious exits:", "North", "East", "a wolf is here, fighting YOU!", "<30hp 100m 100mv>"]
        client.on_send["east"] = ["You cannot go that way.", "<30hp 100m 100mv>"]
        km = _Km('((:args travel movement north ""))')
        engine = _engine(client, km, room_current=True, clock=PlayClock(score_count=1, level=1), commands=["look", "north", "east", "flee"])
        self.assertEqual(engine.step(), "north")
        self.assertEqual(engine.memory.session.room.tried, {"north"})

        recreated = GameplayEngine(_channel(client), engine.memory, engine.knowledge, km, goal=engine.goal, room_current=True)
        client.pending = list(client.on_send["look"])
        recreated._observe(recreated.channel.drain(), "")
        self.assertEqual(recreated.memory.session.combat.threats, {recreated.memory.resolve_current_being("a wolf").being_id})
        after_look = GameplayEngine(_channel(client), engine.memory, engine.knowledge, km, goal=engine.goal)
        self.assertEqual(after_look.step(), "east")
        self.assertEqual(client.sent, ["north", "east"])
        self.assertEqual(len(km.questions), 1)

    def test_an_interrupted_exchange_remains_visible_and_is_not_resent(self):
        client = _QueueClient()
        engine = _engine(client, _Km(), goal=False)
        with self.assertRaises(PromptTimeout):
            engine.step()
        pending = engine.memory.session.pending_action
        self.assertEqual(pending.command, "look")
        self.assertFalse(pending.response_received)
        self.assertEqual(engine.memory.to_review()["session"]["pending_action"]["command"], "look")

        recreated = GameplayEngine(_channel(client), engine.memory, engine.knowledge, engine.km)
        self.assertEqual(recreated.step(), "")
        self.assertIs(recreated.memory.session.pending_action, pending)
        self.assertEqual(client.sent, ["look"])

    def test_unread_reply_markers_survive_engine_recreation_and_clear_resets_it(self):
        client = _QueueClient()
        client.on_send["look"] = ["You cannot see anything.", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km(), goal=False)
        self.assertEqual(engine.step(), "look")
        recreated = GameplayEngine(_channel(client), engine.memory, engine.knowledge, engine.km)
        self.assertEqual(recreated.step(), "")
        self.assertEqual(client.sent, ["look"])

        engine.memory.clear()
        engine.memory.observe_commands(["look"])
        self.assertEqual(recreated.step(), "look")
        self.assertEqual(client.sent, ["look", "look"])

    def test_a_queued_line_is_drained_and_does_not_send(self):
        client = _QueueClient()
        client.pending = ["Marcus tells you 'Hello.'", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km(), goal=False, room_current=True)

        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])
        self.assertEqual(engine.channel.last_prompt, "<30hp 100m 100mv>")

    def test_restore_looks_once_then_scores_then_asks_km_for_one_command(self):
        client = _QueueClient()
        client.on_send["look"] = list(_LOOK)
        client.on_send["score"] = list(_SCORE)
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        km = _Km('((:args travel movement north ""))')
        engine = _engine(client, km, room_current=False)

        self.assertEqual(engine.step(), "look")
        self.assertEqual(km.questions, [])
        self.assertEqual(engine.step(), "score")
        self.assertEqual(km.questions, [])
        self.assertEqual(engine.step(), "north")
        self.assertEqual(len(km.questions), 1)
        text = "\n".join(km.questions[0])
        self.assertIn("(som-level (1))", text)
        self.assertIn("(som-prior-notch (cautious))", text)
        self.assertIn("(som-untried-exits ((:seq north)))", text)
        self.assertIn('(som-mobile-name ("a goblin"))', text)
        self.assertNotIn("(som-outlook", text)
        self.assertEqual(client.sent, ["look", "score", "north"])

    def test_level_readings_rank_a_safe_target_ahead_of_an_earlier_risky_name(self):
        engine = _engine(_QueueClient(), _Km(), room_current=True, clock=PlayClock(score_count=1, level=1))
        wolf = SessionBeing("Wolf", "mobile")
        ant = SessionBeing("ant", "mobile")
        orc = SessionBeing("orc", "mobile")
        titan = SessionBeing("titan", "mobile")
        bandit = SessionBeing("bandit", "mobile")
        goblin = SessionBeing("goblin", "mobile")
        player = SessionBeing("Marcus", "player")
        healer = SessionBeing("healer", "npc", attackable=False)
        engine.memory.observe_room("The Temple of Mota", exits=["north"], beings=[ant, player, healer, wolf, orc, titan, bandit, goblin])
        lines = [(wolf, ["You can kill Wolf naked and weaponless."], True), (orc, ["The perfect match!"], True), (ant, ["ant says 'Do you feel lucky, punk?'."], True), (titan, ["Death will thank you for your gift."], True), (goblin, ["You can kill goblin naked and weaponless."], False)]
        for being, text, fresh in lines:
            engine.memory.remember_consider(being.name, text, kind=being.kind, being_id=being.being_id, create_subject=False)
            if fresh:
                engine.memory.session.room.note_consider(being.being_id)
        self.assertEqual([(reading.name, reading.outlook, reading.fresh) for reading in engine._readings()], [("Wolf", "safe", True), ("orc", "even", True), ("ant", "risky", True), ("titan", "fatal", True), ("bandit", "", False), ("goblin", "", False)])

    def test_an_empty_room_recalls_when_the_level_view_yields(self):
        client = _QueueClient()
        client.on_send["recall"] = ["The Temple of Mota", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil", rule="14", pace="open"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=["look", "score", "recall", "where", "north"])
        engine.memory.observe_room("The Temple of Mota", exits=[])

        self.assertEqual(engine.step(), "recall")
        self.assertEqual(client.sent, ["recall"])

    def test_a_rejected_exit_recalls_when_the_level_view_names_no_attempt(self):
        client = _QueueClient()
        client.on_send["recall"] = ["The Temple of Mota", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil", rule="12"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=["look", "score", "north", "recall", "where"])

        self.assertEqual(engine.memory.session.room.untried(), ["north"])
        self.assertEqual(engine.step(), "recall")
        self.assertEqual(client.sent, ["recall"])

    def test_an_exhausted_room_saves_before_it_recalls(self):
        client = _QueueClient()
        client.on_send["save"] = ["Saving.", "<30hp 100m 100mv>"]
        client.on_send["recall"] = ["The Temple of Mota", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil", rule="14"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=0), commands=["look", "score", "save", "recall", "where"])
        engine.memory.observe_room("The Temple of Mota", exits=[])

        self.assertEqual(engine.step(), "save")
        self.assertEqual(client.sent, ["save"])

    def test_an_exhausted_room_asks_where_when_recall_is_unknown(self):
        client = _QueueClient()
        client.on_send["where"] = ["You are in The Temple of Mota.", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil", rule="14"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=["look", "score", "where", "north"])
        engine.memory.observe_room("The Temple of Mota", exits=[])

        self.assertEqual(engine.step(), "where")
        self.assertEqual(client.sent, ["where"])

    def test_a_met_goal_or_repop_hold_does_not_leave_an_empty_room(self):
        client = _QueueClient()
        clock = PlayClock(score_count=1, level=1, saves=1)
        commands = ["look", "score", "recall", "where", "save"]
        met = _engine(client, _Km("nil", rule="1"), room_current=True, clock=clock, commands=commands)
        met.memory.observe_room("The Temple of Mota", exits=[])
        held = _engine(client, _Km("nil", rule="11"), room_current=True, clock=clock, commands=commands)
        held.memory.observe_room("The Temple of Mota", exits=[])

        self.assertEqual(met.step(), "")
        self.assertEqual(held.step(), "")
        self.assertEqual(client.sent, [])

    def test_a_room_that_produced_a_kill_waits_at_open_pace_instead_of_traveling(self):
        client = _QueueClient()
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        km = _Km('((:args travel movement north ""))', rule="10", pace="open")
        engine = _engine(client, km, room_current=True, clock=PlayClock(score_count=1, level=1, saves=0), commands=["look", "score", "north", "save", "recall", "where"])
        room_id = engine.memory.session.room.room_id
        engine.memory.observe_room("The Temple of Mota", exits=["north"], beings=[SessionBeing("a wanderer", "player")], room_id=room_id)
        engine.observations.feed(["a wanderer is DEAD!!"], "kill a wanderer", origin="gameplay", prompt="<30hp 100m 100mv>")
        self.assertFalse(engine.memory.room_by_id(room_id).repop_room)
        _witness_kill(engine)

        self.assertTrue(engine.memory.room_by_id(room_id).repop_room)
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])
        question = " ".join(km.questions[-1])
        self.assertIn("(som-repop-room (t))", question)
        self.assertIn("(the som-pace of ", question)
        restored = WorkingMemory.from_json(engine.memory.to_review())
        self.assertTrue(restored.room_by_id(room_id).repop_room)
        review = engine.memory.room_by_id(room_id).to_review()
        review.pop("repop_room")
        self.assertFalse(SessionRoom.from_json(review).repop_room)

    def test_a_room_that_produced_a_kill_still_takes_an_exit_when_pace_is_behind(self):
        client = _QueueClient()
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        km = _Km('((:args travel movement north ""))', rule="10", pace="behind")
        engine = _engine(client, km, room_current=True, clock=PlayClock(score_count=1, level=1, saves=1))
        _witness_kill(engine)

        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["north"])

    def test_a_room_that_produced_a_kill_does_not_recall_at_open_pace(self):
        client = _QueueClient()
        client.on_send["recall"] = ["The Temple of Mota", "<30hp 100m 100mv>"]
        client.on_send["save"] = ["Saving.", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil", rule="14", pace="open"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=0), commands=["look", "score", "save", "recall", "where", "north"])
        engine.memory.observe_room("The Temple of Mota", exits=[])
        _witness_kill(engine)

        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])

    def test_a_blocked_consider_takes_an_untried_exit(self):
        client = _QueueClient()
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km('((:args survey "information / communication" consider "a goblin"))', rule="8"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1))
        room_id = engine.memory.session.room.room_id
        engine.memory.observe_room("The Temple of Mota", exits=["north"], beings=[SessionBeing("a goblin", "mobile")], room_id=room_id)
        engine.memory.session.intent.block(room_id, "consider a goblin")

        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["north"])
        self.assertIsNone(engine.memory.session.intent.outcome)

    def test_a_blocked_kill_recalls_when_the_room_has_no_exit(self):
        client = _QueueClient()
        client.on_send["recall"] = ["The Temple of Mota", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km('((:args engage combat kill "a goblin"))', rule="9"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=["look", "score", "kill", "recall", "where"])
        room_id = engine.memory.session.room.room_id
        engine.memory.observe_room("The Temple of Mota", exits=[], beings=[SessionBeing("a goblin", "mobile")], room_id=room_id)
        engine.memory.session.intent.block(room_id, "kill a goblin")

        self.assertEqual(engine.step(), "recall")
        self.assertEqual(client.sent, ["recall"])

    def test_a_blocked_consider_leaves_a_productive_room_without_taking_its_exit(self):
        client = _QueueClient()
        client.on_send["recall"] = ["The Temple of Mota", "<30hp 100m 100mv>"]
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km('((:args survey "information / communication" consider "a goblin"))', rule="8", pace="open"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=["look", "score", "north", "consider", "recall", "where"])
        _witness_kill(engine)
        room_id = engine.memory.session.room.room_id
        engine.memory.observe_room("The Temple of Mota", exits=["north"], beings=[SessionBeing("a goblin", "mobile")], room_id=room_id)
        engine.memory.session.intent.block(room_id, "consider a goblin")

        self.assertEqual(engine.step(), "recall")
        self.assertEqual(client.sent, ["recall"])

    def test_a_blocked_kill_with_no_leave_records_a_blocked_outcome(self):
        client = _QueueClient()
        engine = _engine(client, _Km('((:args engage combat kill "a goblin"))', rule="9"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=["look", "score", "kill"])
        room_id = engine.memory.session.room.room_id
        engine.memory.observe_room("The Temple of Mota", exits=[], beings=[SessionBeing("a goblin", "mobile")], room_id=room_id)
        engine.memory.session.intent.block(room_id, "kill a goblin")

        self.assertEqual(engine.step(), "")
        outcome = engine.memory.session.intent.outcome
        self.assertEqual(outcome.kind, "blocked")
        self.assertEqual(outcome.reason, "unavailable")
        self.assertEqual(outcome.goal, "level 5")
        self.assertEqual(outcome.evidence, "kill a goblin")
        self.assertEqual(outcome.reconsideration, "that command is available again")
        restored = WorkingMemory.from_json(engine.memory.to_review())
        self.assertEqual(restored.session.intent.outcome, outcome)

    def test_a_met_goal_a_repop_hold_and_a_yield_record_distinct_outcomes(self):
        client = _QueueClient()
        clock = PlayClock(score_count=1, level=1, saves=1)
        commands = ["look", "score", "recall", "where", "save"]
        met = _engine(client, _Km("nil", rule="1"), room_current=True, clock=clock, commands=commands)
        met.memory.observe_room("The Temple of Mota", exits=[])
        held = _engine(client, _Km("nil", rule="11", pace="on"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=commands)
        held.memory.observe_room("The Temple of Mota", exits=[])
        yielded = _engine(client, _Km("nil", rule="14"), room_current=True, clock=PlayClock(score_count=1, level=1, saves=1), commands=["look", "score"])
        yielded.memory.observe_room("The Temple of Mota", exits=[])

        self.assertEqual(met.step(), "")
        self.assertEqual(held.step(), "")
        self.assertEqual(yielded.step(), "")
        self.assertEqual(client.sent, [])
        self.assertEqual(met.memory.session.intent.outcome.kind, "goal")
        self.assertEqual(met.memory.session.intent.outcome.evidence, "rule 1")
        self.assertEqual(met.memory.session.intent.outcome.reconsideration, "a new goal")
        self.assertEqual(held.memory.session.intent.outcome.kind, "hold")
        self.assertEqual(held.memory.session.intent.outcome.reason, "repop")
        self.assertEqual(yielded.memory.session.intent.outcome.kind, "yield")
        self.assertEqual(yielded.memory.session.intent.outcome.reason, "nothing to hunt")

    def test_a_yield_sends_nothing_and_a_second_step_observes_before_it_asks_again(self):
        client = _QueueClient()
        client.pending = ["You gain 20 experience.", "<30hp 100m 100mv>"]
        km = _Km("nil")
        clock = PlayClock(start_level=1, level=1, exp_to_level=1000, exp_span=1000, score_count=1, saves=1)
        engine = _engine(client, km, room_current=True, clock=clock)

        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])
        self.assertEqual(client.pending, [])
        self.assertEqual(len(km.questions), 1)
        client.pending = ["A city guard arrives.", "<30hp 100m 100mv>"]
        client.on_send["look"] = _LOOK
        self.assertEqual(engine.step(), "look")
        self.assertEqual(len(km.questions), 1)
        self.assertEqual(engine.step(), "")
        self.assertEqual(len(km.questions), 2)

    def test_a_player_situation_is_asked_and_baseline_is_not(self):
        client = _QueueClient()
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        km = _Km('((:args travel movement north ""))')
        player = _Situation('((:args travel movement north ""))')
        clock = PlayClock(start_level=1, level=1, exp_to_level=1000, exp_span=1000, score_count=1, saves=1)
        engine = _engine(client, km, room_current=True, clock=clock, player=player)

        self.assertEqual(engine.step(), "north")
        self.assertEqual(km.questions, [])
        self.assertTrue(player.queries)
        self.assertTrue(all(item.startswith("(the ") for item in player.queries))
        self.assertTrue(player.assertions)
        self.assertFalse(any(item.startswith("(the ") for item in player.assertions))

    def test_an_uninvited_fight_leaves_and_does_not_ask_km_to_kill(self):
        client = _QueueClient()
        client.pending = ["a goblin is here, fighting YOU!", "<30hp 100m 100mv>"]
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        km = _Km("((:args engage combat kill goblin))")
        clock = PlayClock(start_level=1, level=1, exp_to_level=1000, exp_span=1000, score_count=1)
        engine = _engine(client, km, room_current=True, clock=clock)

        self.assertEqual(engine.step(), "north")
        self.assertEqual(km.questions, [])
        self.assertNotIn("kill goblin", client.sent)
        self.assertFalse(engine.memory.session.combat.fighting)

    def test_active_fight_holds_hunting_and_exploration_until_observed_death(self):
        client = _QueueClient()
        client.pending = list(_LOOK)
        client.on_send["north"] = ["The North Road", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        km = _Km('((:args survey objects look ""))')
        engine = _engine(client, km, clock=PlayClock(level=1, score_count=1))
        self.assertTrue(engine.observe())
        goblin = engine.memory.resolve_current_being("a goblin")
        session = engine.memory.session
        session.combat.engage(goblin.being_id)

        self.assertEqual(engine.step(), "")
        self.assertEqual(session.intent.outcome.kind, "hold")
        self.assertEqual(session.intent.outcome.reason, "combat")
        self.assertEqual(session.intent.outcome.reconsideration, "combat ends")
        self.assertEqual(km.questions, [])
        session.explore.enable("bold")
        self.assertEqual(engine.step(), "")
        self.assertEqual(client.sent, [])

        client.pending = ["a goblin is DEAD!!", "<30hp 100m 100mv>"]
        self.assertEqual(engine.step(), "north")
        self.assertFalse(session.combat.fighting)
        self.assertEqual(session.progress.deaths, 0)
        self.assertEqual(client.sent, ["north"])

    def test_death_cooldown_overrides_an_expired_budget_for_thirty_steps(self):
        client = _QueueClient()
        client.pending = ["You have been KILLED!!", *_LOOK]
        km = _Km(notch="bold")
        clock = PlayClock(level=1, hours=1, score_count=1, prior_notch="bold")
        engine = _engine(client, km, clock=clock)
        engine.goal = LevelGoal(target_level=5, risk="bold", minutes=10)

        self.assertEqual(engine.step(), "")
        self.assertEqual(clock.deaths, 1)
        self.assertEqual(clock.death_cooldown_steps, 30)
        self.assertEqual(clock.prior_notch, "cautious")
        self.assertEqual(engine.memory.session.room.name, "The Temple of Mota")
        last_question = " ".join(km.questions[-1])
        self.assertIn("(som-prior-notch (cautious))", last_question)
        self.assertIn("(som-risk-ceiling (cautious))", last_question)
        self.assertIn("(som-budget-minutes (0))", last_question)
        self.assertIn("(som-elapsed-minutes (60))", last_question)
        self.assertIn("(som-cooldown-steps (30))", last_question)

        restored = WorkingMemory.from_json(engine.memory.to_review())
        engine = GameplayEngine(_channel(client), restored, engine.knowledge, km, goal=engine.goal)
        clock = engine.memory.session.progress
        engine._observe([_SCORE[0].replace("0 hours", "2 hours"), *_SCORE[1:]], "score")
        for remaining in range(29, -1, -1):
            self.assertEqual(engine.step(), "")
            self.assertEqual(clock.death_cooldown_steps, remaining)
            self.assertEqual(clock.prior_notch, "cautious")
        self.assertIn("(som-cooldown-steps (1))", " ".join(km.questions[-1]))
        self.assertEqual(engine.step(), "")
        last_question = " ".join(km.questions[-1])
        self.assertIn("(som-budget-minutes (10))", last_question)
        self.assertIn("(som-elapsed-minutes (120))", last_question)
        self.assertEqual(clock.prior_notch, "bold")

    def test_death_in_kill_reply_clears_the_old_fight_and_restarts_cooldown(self):
        client = _QueueClient()
        client.pending = list(_LOOK)
        client.on_send["kill goblin"] = ["You have been KILLED!!", "<1hp 1m 1mv>"]
        km = _Km("((:args engage combat kill goblin))", notch="bold")
        clock = PlayClock(level=1, score_count=1, deaths=1, death_cooldown_steps=7)
        engine = _engine(client, km, clock=clock)
        self.assertTrue(engine.observe())
        session = engine.memory.session
        goblin = engine.memory.resolve_current_being("goblin")

        self.assertEqual(engine.step(), "")
        self.assertEqual(clock.death_cooldown_steps, 6)
        engine._observe(["The perfect match!"], "consider goblin")
        self.assertIn(goblin.being_id, session.room.fresh)
        self.assertEqual(engine.step(), "")
        engine._observe(["You can kill a goblin naked and weaponless."], "consider goblin")
        self.assertIn(goblin.being_id, session.room.fresh)
        self.assertEqual(engine.step(), "kill goblin")
        self.assertEqual(clock.deaths, 2)
        self.assertEqual(clock.death_cooldown_steps, 30)
        self.assertFalse(session.combat.fighting)
        self.assertFalse(session.room.current)
        self.assertTrue(session.room.refresh_required)

    def test_only_a_complete_personal_death_notice_starts_cooldown(self):
        engine = _engine(_QueueClient(), _Km())
        clock = engine.memory.session.progress
        engine._observe(["You have been KILLED!!"], "help death")
        engine._observe(["Mota says 'You have been KILLED!!'", "a goblin is DEAD!!"], "")
        self.assertEqual(clock.deaths, 0)
        engine.observations.feed(["You have been KILLED!!"], "", origin="gameplay", complete=False)
        self.assertEqual(clock.deaths, 0)
        engine.observations.feed([], "", origin="gameplay", prompt="<1hp 1m 1mv>")
        self.assertEqual(clock.deaths, 1)
        self.assertEqual(clock.death_cooldown_steps, 30)

    def test_flee_into_a_new_threat_keeps_destination_combat_active(self):
        client = _QueueClient()
        client.on_send["flee"] = ["The North Road", "Obvious exits:", "South", "a wolf is here, fighting YOU!", "<10hp 100m 100mv>"]
        engine = _engine(client, _Km(), room_current=True)
        session = engine.memory.session
        session.combat.fighting = True
        session.combat.hit = 10

        self.assertEqual(engine.step(), "flee")
        self.assertTrue(session.combat.fighting)
        self.assertTrue(session.combat.has_uninvited_threat())

    def test_low_hit_points_while_fighting_flee_before_a_hunt(self):
        client = _QueueClient()
        client.on_send["flee"] = ["You flee north.", "<10hp 100m 100mv>"]
        km = _Km("((:args engage combat kill goblin))")
        clock = PlayClock(start_level=1, level=1, exp_to_level=1000, exp_span=1000, score_count=1)
        engine = _engine(client, km, room_current=True, clock=clock)
        engine.memory.session.combat.fighting = True
        engine.memory.session.combat.hit = 10
        engine.memory.session.combat.max_hit = 30
        engine.channel.last_prompt = "<10hp 100m 100mv>"
        engine.memory.session.combat.engaged.add("goblin")

        self.assertEqual(engine.step(), "flee")
        self.assertEqual(km.questions, [])

    def test_unknown_verb_is_skipped_and_quit_is_not_sent(self):
        client = _QueueClient()
        client.on_send["north"] = ["The North Road", "<30hp 100m 100mv>"]
        km = _Km('((:seq (:args survey "information / communication" areas "") (:args checkpoint other quit "") (:args travel movement north "")))')
        clock = PlayClock(start_level=1, level=1, exp_to_level=1000, exp_span=1000, score_count=1, saves=1)
        engine = _engine(client, km, room_current=True, clock=clock)

        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["north"])

    def test_a_player_is_not_offered_to_the_level_question(self):
        client = _QueueClient()
        km = _Km("nil")
        clock = PlayClock(start_level=1, level=1, exp_to_level=1000, exp_span=1000, score_count=1, saves=1)
        engine = _engine(client, km, room_current=True, clock=clock)
        client.pending = ["The Temple of Mota", "Obvious exits:", "North", "Marcus is here.", "goblin is here.", "<30hp 100m 100mv>"]
        engine.knowledge.remember_player(PlayerRecord(name="Marcus", level=1, race="human", character_class="War"))
        engine._observe(engine.channel.drain(), "")
        goblin = engine.memory.resolve_current_being("goblin")
        engine.memory.remember_consider("goblin", ["goblin looks like an easy kill."], kind="mobile", being_id=goblin.being_id)
        engine.memory.session.room.note_consider(goblin.being_id)

        self.assertEqual(engine.step(), "")
        text = "\n".join(km.questions[0])
        self.assertNotIn("Marcus", text)
        self.assertIn("(som-outlook (safe))", text)
        self.assertIn("(som-fresh (t))", text)

    def test_cautious_explore_scans_each_direction_and_stores_km_assertions(self):
        client = _QueueClient()
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "East", "<30hp 100m 100mv>"]
        client.on_send["scan north"] = ["You peer intently north.", "a goblin, nearby to the north.", "a wolf, not far north.", "a dragon, off in the distance north.", "<30hp 100m 100mv>"]
        client.on_send["scan east"] = ["You peer intently east.", "<30hp 100m 100mv>"]
        client.on_send["east"] = ["The East Road", "Dust.", "Obvious exits:", "West", "<30hp 100m 100mv>"]
        player = _Situation('((:args engage combat kill goblin))')
        engine = _engine(client, _Km("nil"), commands=["look", "scan", "north", "east", "score"], player=player)
        engine.memory.session.explore.enable()

        self.assertEqual(engine.step(), "look")
        engine.memory.note_aggressive("a goblin")
        engine.memory.note_aggressive("a wolf")
        engine.memory.note_aggressive("a dragon")
        self.assertEqual(engine.step(), "scan north")
        self.assertEqual(engine.step(), "scan east")
        self.assertEqual(engine.step(), "east")
        self.assertEqual(client.sent, ["look", "scan north", "scan east", "east"])
        self.assertEqual(player.queries, [])
        stored = "\n".join(engine.memory.session.explore.assertions)
        self.assertIn("(instance-of (Som-Explored-Room))", stored)
        self.assertIn('(som-place-name ("The Temple of Mota"))', stored)
        self.assertIn('(som-place-name ("The East Road"))', stored)
        self.assertIn("(som-exit-direction (north))", stored)
        self.assertIn("(som-exit-direction (east))", stored)
        self.assertIn("(som-explored-room", stored)
        self.assertIn("*Player-test-Example", stored)
        self.assertEqual(len(engine.memory.session.explore.room_ids), 2)

    def test_cautious_explore_walks_toward_a_mobile_that_is_not_known_aggressive(self):
        client = _QueueClient()
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "East", "<30hp 100m 100mv>"]
        client.on_send["scan north"] = ["You peer intently north.", "a goblin, nearby to the north.", "a wolf, not far north.", "<30hp 100m 100mv>"]
        client.on_send["north"] = ["The North Road", "Dust.", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil"), commands=["look", "scan", "north", "east"], player=_Situation())
        engine.memory.session.explore.enable()

        self.assertEqual(engine.step(), "look")
        self.assertEqual(engine.step(), "scan north")
        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["look", "scan north", "north"])

    def test_cautious_explore_retakes_a_traveled_direction_past_a_known_aggressive_mobile(self):
        client = _QueueClient()
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "East", "<30hp 100m 100mv>"]
        client.on_send["scan north"] = ["You peer intently north.", "a goblin, nearby to the north.", "<30hp 100m 100mv>"]
        client.on_send["north"] = ["The North Road", "Dust.", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil"), commands=["look", "scan", "north", "east"], player=_Situation())
        engine.memory.session.explore.enable()

        self.assertEqual(engine.step(), "look")
        engine.memory.note_aggressive("a goblin")
        room = engine.memory.room_by_id(engine.memory.session.room.room_id)
        next(entry for entry in room.exit_records if entry.direction == "north").note_destination("Room-north")
        self.assertEqual(engine.step(), "scan north")
        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["look", "scan north", "north"])

    def test_steady_explore_uses_one_scan_for_every_direction(self):
        client = _QueueClient()
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "East", "<30hp 100m 100mv>"]
        client.on_send["scan"] = ["Looking around you see:", "a guard, right here.", "a goblin, nearby to the north.", "<30hp 100m 100mv>"]
        client.on_send["east"] = ["The East Road", "Dust.", "Obvious exits:", "West", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil"), commands=["look", "scan", "north", "east"], player=_Situation())
        engine.memory.session.explore.enable("steady")

        self.assertEqual(engine.step(), "look")
        engine.memory.note_aggressive("a goblin")
        self.assertEqual(engine.step(), "scan")
        self.assertEqual(engine.step(), "east")
        self.assertEqual(client.sent, ["look", "scan", "east"])

    def test_steady_explore_does_not_avoid_a_player_or_someone_in_the_current_room(self):
        client = _QueueClient()
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "East", "<30hp 100m 100mv>"]
        client.on_send["scan"] = ["Looking around you see:", "a wolf, right here.", "Marcus, nearby to the north.", "<30hp 100m 100mv>"]
        client.on_send["north"] = ["The North Road", "Dust.", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil"), commands=["look", "scan", "north", "east"], player=_Situation())
        engine.memory.session.explore.enable("steady")
        engine.memory.note_aggressive("a wolf")
        marcus = engine.memory.remember_player("Marcus")
        marcus.aggressive = True

        self.assertEqual(engine.step(), "look")
        self.assertEqual(engine.step(), "scan")
        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["look", "scan", "north"])

    def test_steady_explore_retakes_a_traveled_direction_past_a_known_aggressive_mobile(self):
        client = _QueueClient()
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "East", "<30hp 100m 100mv>"]
        client.on_send["scan"] = ["Looking around you see:", "a goblin, nearby to the north.", "<30hp 100m 100mv>"]
        client.on_send["north"] = ["The North Road", "Dust.", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil"), commands=["look", "scan", "north", "east"], player=_Situation())
        engine.memory.session.explore.enable("steady")

        self.assertEqual(engine.step(), "look")
        engine.memory.note_aggressive("a goblin")
        room = engine.memory.room_by_id(engine.memory.session.room.room_id)
        next(entry for entry in room.exit_records if entry.direction == "north").note_destination("Room-north")
        self.assertEqual(engine.step(), "scan")
        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["look", "scan", "north"])

    def test_bold_explore_walks_without_scanning(self):
        client = _QueueClient()
        client.on_send["look"] = ["The Temple of Mota", "A quiet temple.", "Obvious exits:", "North", "East", "<30hp 100m 100mv>"]
        client.on_send["north"] = ["The North Road", "Dust.", "Obvious exits:", "South", "<30hp 100m 100mv>"]
        engine = _engine(client, _Km("nil"), commands=["look", "scan", "north", "east"], player=_Situation())
        engine.memory.session.explore.enable("bold")

        self.assertEqual(engine.step(), "look")
        self.assertEqual(engine.step(), "north")
        self.assertEqual(client.sent, ["look", "north"])


if __name__ == "__main__":
    unittest.main()
