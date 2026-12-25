"""Opt-in, socket-free evaluation against the local companion engine, read-only."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.memory.InferenceRequest import InferenceRequest
from som_agentic_player.memory.PlayClock import PlayClock
from som_agentic_player.knowledge.AggressionQuestion import AggressionQuestion
from som_agentic_player.km.KmSyntax import area_frame, command_frame, frame, goal_view_frame, now_has, request_frame, seq
from som_agentic_player.evidence.KmEvidenceAdapter import KmEvidenceAdapter
from som_agentic_player.memory.EvidenceJournal import EvidenceJournal
from som_agentic_player.knowledge.LevelGoal import LevelGoal
from som_agentic_player.knowledge.LevelQuestion import LevelQuestion, MobileReading
from som_agentic_player.knowledge.RegearQuestion import RegearQuestion
from som_agentic_player.knowledge.RouteQuestion import RouteQuestion
from som_agentic_player.knowledge import KnowledgeQuestions as typed
from som_agentic_player.knowledge import KnowledgeDecoders as decode
from som_agentic_player.net.rest.KmAnswer import KmAnswer
from som_agentic_player.knowledge.PlayerSituation import PlayerSituation
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from som_agentic_player.memory.ProvisionSource import ProvisionSource
from som_agentic_player.km.KmSyntax import provision_frame
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from tests.TestNpcBootstrap import npc_bootstrap


@unittest.skipUnless(os.environ.get("SOM_KM_SOURCE"), "Set SOM_KM_SOURCE to the read-only companion checkout for actual KM evaluation")
class TestKmRequestIntegration(unittest.TestCase):
    def test_changed_score_presence_map_aggression_and_gear_in_one_retained_session(self):
        source = Path(os.environ["SOM_KM_SOURCE"]).resolve()
        cache = Path.home() / ".m2/repository/org/clojure"
        jars = [cache / "clojure/1.12.6/clojure-1.12.6.jar", cache / "data.json/2.5.2/data.json-2.5.2.jar", cache / "spec.alpha/0.5.238/spec.alpha-0.5.238.jar", cache / "core.specs.alpha/0.4.74/core.specs.alpha-0.4.74.jar"]
        self.assertTrue(all(path.is_file() for path in jars), "Actual KM test needs the cached companion dependencies")
        player = "Player-Freshness-Test"
        request = lambda kind: InferenceRequest.create(kind, player_name=player, session_id="integration")
        goal = LevelGoal(2, "steady", 0)
        clock = PlayClock(start_level=1, level=1, exp_to_level=1000, exp_span=1000, score_count=1, saves=1)
        first = LevelQuestion(goal, clock, [MobileReading("rat", "safe", True)], ["north"], areas_known=True, flee_hp=20, request=request("level"))
        empty = LevelQuestion(goal, first.clock, [], ["north"], areas_known=True, flee_hp=20, request=request("level"))
        clock.level = 2
        second = LevelQuestion(goal, clock, [], ["north"], areas_known=True, flee_hp=20, request=request("level"))
        before = first.expressions() + [f"(the som-current-level-as-fraction of {request_frame(first.request, 'View')})"]
        after = second.expressions() + [f"(the som-current-level-as-fraction of {request_frame(second.request, 'View')})", f"(the som-reading of {request_frame(second.request, 'Clock')})"]
        room_a, room_b = (frame(player, "room", identifier) for identifier in ("A", "B"))
        exit_a = frame(player, "exit", "edge")
        mobile = frame(player, "encounter", "rat")
        setup = [now_has(room_a, [("instance-of", "Som-Explored-Room"), ("som-room-exit", seq([exit_a]))]), now_has(room_b, [("instance-of", "Som-Explored-Room"), ("som-room-exit", seq([]))]), now_has(exit_a, [("instance-of", "Som-Room-Exit"), ("som-exit-direction", "north"), ("som-exit-to", room_b)]), now_has("*" + player, [("som-explored-room", seq([room_a, room_b]))])]
        route_before = RouteQuestion("A", "B", request=request("route"))
        route_after = RouteQuestion("A", "B", request=request("route"))
        aggression_before = AggressionQuestion("A", "B", request=request("aggression"))
        aggression_after = AggressionQuestion("A", "B", request=request("aggression"))
        sword = frame(player, "gear", "sword")
        gear_setup = [now_has(sword, [("instance-of", "Som-Gear-Piece"), ("som-short", '"sword"'), ("som-worn-slot", "wield"), ("som-gear-usable", "t")]), now_has("*Observed1", [("instance-of", "Som-Gear-State"), ("som-gear-confirmed", "t"), ("som-gear-owned", seq([])), ("som-gear-equipped", seq([])), ("som-gear-coins", "10"), ("som-gear-room", room_a), ("som-level", "1")]), now_has("*" + player, [("som-gear-state", "*Observed1"), ("som-known-gear-source", seq([]))])]
        equipped = [now_has("*Observed2", [("instance-of", "Som-Gear-State"), ("som-gear-confirmed", "t"), ("som-gear-owned", seq([sword])), ("som-gear-equipped", seq([sword])), ("som-gear-coins", "10"), ("som-gear-room", room_a), ("som-level", "1")]), now_has("*" + player, [("som-gear-state", "*Observed2")])]
        regear_before = RegearQuestion(["sword"], request=request("regear"))
        regear_after = RegearQuestion(["sword"], request=request("regear"))
        scenarios = [{"label": "level-before", "expressions": before}, {"label": "level-empty", "expressions": empty.expressions() + [f"(the som-reading of {request_frame(empty.request, 'Clock')})"]}, {"label": "level-after", "expressions": after}, {"label": "route-before", "expressions": setup + route_before.expressions()}, {"label": "route-after", "expressions": [now_has(room_a, [("som-room-exit", seq([]))])] + route_after.expressions()}, {"label": "aggression-before", "expressions": [now_has(mobile, [("instance-of", "Som-Mobile"), ("som-player", "f"), ("som-aggressive", "t"), ("som-wanders", "f")]), now_has("*" + player, [("som-known-mobile", seq([mobile]))])] + aggression_before.expressions()}, {"label": "aggression-after", "expressions": [now_has(mobile, [("som-aggressive", "f")])] + aggression_after.expressions()}, {"label": "gear-before", "expressions": gear_setup + regear_before.expressions()}, {"label": "gear-after", "expressions": equipped + regear_after.expressions()}]
        scenarios += [{"label": "typed-commands", "expressions": [now_has("*TypedCommand", [("instance-of", "Som-Known-Command"), ("som-command-name", "look"), ("som-command-help", '"Read carefully."')]), now_has("*" + player, [("som-known-command", seq(["*TypedCommand"]))])] + typed.commands(request("commands")).expressions()}, {"label": "typed-area", "expressions": [now_has("*TypedArea", [("instance-of", "Som-Area"), ("som-area-name", '"Temple"'), ("som-level-low", "1"), ("som-level-high", "5"), ("som-explored", "t")]), now_has("*" + player, [("som-area", seq(["*TypedArea"]))])] + typed.area(request("area"), 1).expressions()}, {"label": "typed-route", "expressions": [now_has(room_a, [("som-room-exit", seq([exit_a]))])] + typed.route(request("route"), "A", "B").expressions()}, {"label": "typed-mobile", "expressions": [now_has(mobile, [("som-mobile-name", '"rat"'), ("som-mobile-experience", "10"), ("som-mobile-experience-level", "1"), ("som-mobile-last-room", room_b)])] + typed.mobile(request("mobile"), "A", goal, first.clock).expressions()}, {"label": "typed-gear", "expressions": typed.gear(request("regear"), ["sword"]).expressions()}]
        scenarios.insert(next(index for index, scenario in enumerate(scenarios) if scenario["label"] == "gear-after"), {"label": "typed-gear-blocked", "expressions": typed.gear(request("regear"), ["sword"]).expressions()})
        scenarios.append({"label": "typed-gear-planned", "expressions": [now_has("*Observed3", [("instance-of", "Som-Gear-State"), ("som-gear-confirmed", "t"), ("som-gear-owned", seq([sword])), ("som-gear-equipped", seq([])), ("som-gear-coins", "10"), ("som-gear-room", room_a), ("som-level", "1")]), now_has("*" + player, [("som-gear-state", "*Observed3")])] + typed.gear(request("regear"), ["sword"]).expressions()})
        scenarios.append({"label": "typed-aggression-empty", "expressions": [now_has(room_a, [("som-room-in-area", "*TypedArea")]), now_has(room_b, [("som-room-in-area", "*TypedArea")])] + typed.aggression(request("aggression"), "A", "B").expressions()})
        scenarios.append({"label": "typed-aggression-danger", "expressions": [now_has(mobile, [("som-aggressive", "t"), ("som-wanders", "t"), ("som-wander-area", seq(["*TypedArea"]))])] + typed.aggression(request("aggression"), "A", "B").expressions()})
        scenarios.append({"label": "typed-aggression-incomplete", "expressions": [now_has(room_b, [("som-room-in-area", "nil")])] + typed.aggression(request("aggression"), "A", "B").expressions()})
        scenarios.append({"label": "recovery-revoked-gear", "expressions": [now_has("*" + player, [("som-gear-state", "nil")])] + typed.gear(request("regear"), ["sword"]).expressions()})
        scenarios.append({"label": "recovery-revoked-commands", "expressions": [now_has("*" + player, [("som-known-command", seq([]))])] + typed.commands(request("commands")).expressions()})
        commands = EvidenceJournal(stream_id="canonical-commands")
        adapter = KmEvidenceAdapter(player)
        first_command = commands.append("commands", origin="bootstrap", payload={"available": ["down"], "commands": [{"name": "down", "category": "movement", "help_text": "Initial help."}]}, transferable=True)
        raw_help = commands.append("help", origin="bootstrap", command="help down", payload={"command": "down", "text": "Raw help."}, transferable=True)
        model_help = commands.append("model_enrichment", origin="bootstrap", source="model", command="help down", source_ids=(raw_help.observation_id,), payload={"applied": True, "commands": [{"name": "down", "category": "movement", "help_text": "Enriched help."}]}, transferable=True)
        subject = command_frame(player, "down")
        command_queries = [f"(the som-known-command of *{player})", f"(the som-command-help of {subject})", f"(the som-command-category of {subject})"]
        for label, record in (("canonical-initial", first_command), ("canonical-raw", raw_help), ("canonical-enriched", model_help)):
            scenarios.append({"label": label, "expressions": list(adapter.plan(record, commands).expressions) + command_queries})
        fresh_commands = EvidenceJournal(stream_id="canonical-fresh")
        fresh_command = fresh_commands.append("commands", origin="restore", payload={"available": ["down"]}, transferable=True)
        scenarios.append({"label": "canonical-cleared", "expressions": list(KmEvidenceAdapter(player).plan(fresh_command, fresh_commands).expressions) + command_queries})
        scenarios.append({"label": "situation-snapshot", "expressions": [now_has("*" + player, [("som-bootstrap", "t")]), PlayerSituation.query(player)]})
        areas = EvidenceJournal(stream_id="readable-areas")
        area_adapter = KmEvidenceAdapter(player)
        listed = areas.append("listed_areas", origin="bootstrap", payload={"areas": [{"name": "In the Air", "author": "Romy", "level_range": "1-5"}]}, transferable=True)
        cleared = areas.append("listed_areas", origin="bootstrap", payload={"areas": [{"name": "In the Air", "level_range": "All"}]}, transferable=True)
        for label, record in (("readable-area", listed), ("readable-area-cleared", cleared)):
            scenarios.append({"label": label, "expressions": list(area_adapter.plan(record, areas).expressions) + [PlayerSituation.query(player)]})
        world = EvidenceJournal(stream_id="readable-world")
        world_adapter = KmEvidenceAdapter(player)
        edge = {"exit_id": "readable-edge", "direction": "north", "requires_open": False, "requires_unlock": False}
        altar = {"room_id": "readable-altar", "name": "By the Temple Altar", "exit_records": [edge]}
        garden = {"room_id": "readable-garden", "name": "Temple Garden", "exit_records": []}
        goblins = [{"being_id": identifier, "name": "a goblin", "kind": "mobile", "room_id": altar["room_id"], "aggressive": False} for identifier in ("goblin1", "goblin2")]
        first_world = world.append("room", origin="gameplay", payload={"complete": True, "room": altar, "beings": goblins, "visit": {"current": True, "fresh": ["goblin1"]}, "fresh_considers": {"goblin1": "safe"}}, transferable=True)
        updated_altar = {**altar, "exit_records": [{**edge, "destination_id": garden["room_id"]}]}
        second_world = world.append("room", origin="gameplay", payload={"complete": True, "room": garden, "room_updates": [updated_altar], "beings": [], "visit": {"current": True}}, transferable=True)
        world_names = WorldFrameNames(player, {altar["room_id"]: altar["name"], garden["room_id"]: garden["name"]}, {being["being_id"]: being["name"] for being in goblins})
        readable_route = RouteQuestion(altar["room_id"], garden["room_id"], request=request("route"), names=world_names)
        world_forms = list(world_adapter.plan(first_world, world).expressions) + list(world_adapter.plan(second_world, world).expressions)
        scenarios.append({"label": "readable-world", "expressions": world_forms + readable_route.expressions() + [PlayerSituation.query(player)]})
        npc_lesson, npc_client, npc_player = npc_bootstrap(player_name=player)
        npc_lesson.bootstrap()
        npc_journal = npc_lesson.memory.session.evidence
        npc_adapter = KmEvidenceAdapter(player)
        npc_forms = [expression for record in npc_journal.records for expression in npc_adapter.plan(record, npc_journal).expressions]
        npc_names = WorldFrameNames.from_memory(player, npc_lesson.memory)
        considered = {being.name: being for being in npc_lesson.memory.current_beings()}
        npc_view = goal_view_frame(player, "npc-classification", npc_journal.stream_id)
        npc_queries = [now_has(npc_view, [("instance-of", "Som-Npc-View")]), f"(the som-unattackable of {npc_view})", f"(the som-attackable of {npc_view})", f"(the som-npc-needs-evidence of {npc_view})", f"(the som-known-mobile of *{player})", PlayerSituation.query(player)]
        scenarios.append({"label": "bootstrap-npc-classification", "expressions": npc_forms + npc_queries})
        safe_lesson, safe_client, safe_player = npc_bootstrap(player_name=player, heal=True, room_lines=["By the Temple Altar", "[Exits: south up]", "A healer is here, selling spells."])
        safe_client._replies["consider healer"] = ["Not in this room.", "Don't even think about it."]
        safe_lesson.bootstrap()
        safe_journal = safe_lesson.memory.session.evidence
        safe_adapter = KmEvidenceAdapter(player)
        safe_forms = [expression for record in safe_journal.records for expression in safe_adapter.plan(record, safe_journal).expressions]
        safe_being = safe_lesson.memory.current_beings()[0]
        safe_names = WorldFrameNames.from_memory(player, safe_lesson.memory)
        safe_healer = safe_names.npc(safe_being.being_id, safe_being.name)
        scenarios.append({"label": "safe-room-healer", "expressions": safe_forms + [f"(the som-known-mobile of *{player})", f"(the som-known-npc of *{player})", PlayerSituation.query(player)]})
        safe_room = safe_names.room(safe_lesson.memory.session.room.room_id)
        safe_area = area_frame(player, "Temple")
        safe_missing_view = goal_view_frame(player, "safe-room-unlinked", safe_journal.stream_id)
        safe_area_view = goal_view_frame(player, "safe-room-area", safe_journal.stream_id)
        safe_queries = [now_has(safe_missing_view, [("instance-of", "Som-Safe-Room-View")]), f"(the som-safe-room-needs-evidence of {safe_missing_view})", now_has(safe_room, [("som-room-in-area", safe_area)]), now_has(safe_area_view, [("instance-of", "Som-Safe-Room-View"), ("som-safe-room-area", safe_area)]), f"(the som-safe-room-in-area of {safe_area_view})", f"(the som-safe-area of {safe_area_view})", f"(the som-safe-room-needs-evidence of {safe_area_view})"]
        scenarios.append({"label": "safe-room-queries", "expressions": safe_queries})
        provision_journal = EvidenceJournal(stream_id="provision-world")
        provision_adapter = KmEvidenceAdapter(player)
        provision_room = {"room_id": "supply-room", "name": "Supply room", "exit_records": []}
        provision_journal.append("room", origin="gameplay", payload={"complete": True, "room": provision_room, "beings": [], "visit": {"current": True}}, transferable=True)
        provision_raw = provision_journal.append("server_response", origin="gameplay", command="list", payload={"complete": True})
        provision_rows = [ProvisionSource("bakery", "shop", "Bakery", room_id="supply-room", vessels=()), ProvisionSource("bread", "food", "bread", shop_id="bakery"), ProvisionSource("water", "drink", "water", room_id="supply-room", means="fill", vessel="waterskin")]
        provision_journal.append("provision_sources", origin="gameplay", source_ids=(provision_raw.observation_id,), payload={"sources": [row.to_review() for row in provision_rows]}, transferable=True)
        provision_forms = [expression for record in provision_journal.records for expression in provision_adapter.plan(record, provision_journal).expressions]
        provision_first = request("provisions")
        external_shop = [now_has("*RemoteProvisionShop", [("instance-of", "Som-Provision-Shop"), ("som-shop-name", '"Remote shop"'), ("som-shop-room", room_a)]), now_has("*" + player, [("som-known-shop", seq(["*RemoteProvisionShop"]))])]
        scenarios.append({"label": "provisions-before", "expressions": external_shop + provision_forms + typed.provisions(provision_first).expressions()})
        provision_next_raw = provision_journal.append("server_response", origin="gameplay", command="list", payload={"complete": True})
        provision_next = provision_journal.append("provision_sources", origin="gameplay", source_ids=(provision_next_raw.observation_id,), payload={"sources": [ProvisionSource("bakery", "shop", "Bakery", room_id="supply-room", vessels=("waterskin",)).to_review()]}, transferable=True)
        provision_update = list(provision_adapter.plan(provision_next, provision_journal).expressions)
        scenarios.append({"label": "provisions-after", "expressions": provision_update + typed.provisions(request("provisions")).expressions() + [f"(the som-drink-supply of {request_frame(provision_first, 'ProvisionView')})"]})
        scenarios.append({"label": "provisions-retry", "expressions": provision_update + typed.provisions(request("provisions")).expressions()})
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "requests.json"
            data.write_text(json.dumps({"player": player, "scenarios": scenarios}), encoding="utf-8")
            java = os.environ.get("SOM_KM_JAVA") or (str(Path(os.environ["JAVA_HOME"]) / "bin/java.exe") if os.environ.get("JAVA_HOME") else shutil.which("java") or "java")
            command = [java, "-Xmx1g", "-cp", os.pathsep.join(str(path) for path in [source / "src", *jars]), "clojure.main", str(Path(__file__).parent / "support/inference_freshness.clj"), str(source / "src/resources/som-component-library"), str(data)]
            lines = []
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", cwd=Path(__file__).parent.parent) as process:
                def drain():
                    for line in process.stdout:
                        lines.append(line)
                        if line.startswith("FRESHNESS_PROGRESS "):
                            print(line.strip(), flush=True)

                reader = threading.Thread(target=drain, daemon=True)
                reader.start()
                try:
                    process.wait(timeout=240)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    self.fail("Actual KM timed out. " + "".join(lines)[-3000:])
                finally:
                    reader.join(timeout=5)
        self.assertEqual(process.returncode, 0, "".join(lines)[-3000:])
        line = next((line for line in lines if line.startswith("FRESHNESS_RESULT ")), "")
        self.assertTrue(line, "".join(lines))
        output = json.loads(line.removeprefix("FRESHNESS_RESULT "))
        self.assertFalse(output["load-errors"])
        by_name = {scenario["label"]: scenario["answers"] for scenario in output["results"]}
        for name, answers in by_name.items():
            for answer in answers:
                self.assertTrue(answer["ok"], (name, answer))
                self.assertFalse(answer["errors"], (name, answer))
        self.assertEqual(by_name["level-before"][-1]["answer"], "(1)")
        self.assertEqual(by_name["level-after"][-2]["answer"], "(2)")
        self.assertEqual(by_name["level-after"][-1]["answer"], "((:seq))")
        self.assertIn("rat", by_name["level-before"][-2]["answer"])
        self.assertNotIn("rat", by_name["level-after"][-3]["answer"])
        self.assertEqual(by_name["level-empty"][-1]["answer"], "((:seq))")
        self.assertNotIn("rat", by_name["level-empty"][-2]["answer"])
        self.assertEqual(by_name["route-before"][-1]["answer"], "((:seq north))")
        self.assertEqual(by_name["route-after"][-2]["answer"], "nil")
        self.assertIn(mobile, by_name["aggression-before"][-4]["answer"])
        self.assertNotIn(mobile, by_name["aggression-after"][-4]["answer"])
        self.assertNotEqual(by_name["gear-before"][-4]["answer"], "(complete)")
        self.assertEqual(by_name["gear-after"][-4]["answer"], "(complete)")
        answers = lambda name: [KmAnswer.from_json(answer) for answer in by_name[name]]
        first_supply = decode.provisions(answers("provisions-before"))[1]
        next_supply = decode.provisions(answers("provisions-after")[:-1])[1]
        retry_supply = decode.provisions(answers("provisions-retry"))[1]
        self.assertEqual(first_supply.food, (provision_frame(player, "food", "bread"),))
        self.assertEqual(first_supply.drink, ())
        self.assertIn(provision_frame(player, "drink", "water"), first_supply.needs_evidence)
        self.assertEqual(next_supply.drink, (provision_frame(player, "drink", "water"),))
        self.assertEqual(by_name["provisions-after"][-1]["answer"], "((:seq))")
        self.assertIn("*RemoteProvisionShop", next_supply.open_shops)
        self.assertEqual(next_supply, retry_supply)
        situation = PlayerSituation.from_text(player, answers("situation-snapshot")[-1].text)
        knowledge = WorldKnowledge()
        knowledge.apply_situation(situation)
        self.assertTrue(situation.bootstrap_complete)
        self.assertGreater(len(knowledge.situation_frames), 20)
        self.assertEqual(knowledge.commands.named("down").name, "down")
        self.assertEqual(knowledge.area_named("Temple").level_range, "1-5")
        self.assertIn(room_a, knowledge.situation_frames)
        self.assertIn(mobile, knowledge.situation_frames)
        self.assertIsNone(knowledge.room)
        exported_world = answers("readable-world")[-1].text
        saved_world = PlayerSituation.from_text(player, exported_world)
        for world_subject in (world_names.room(altar["room_id"]), world_names.room(garden["room_id"]), world_names.exit(second_world.observation_id, edge["exit_id"], "north", altar["room_id"]), world_names.mobile("goblin1"), world_names.mobile("goblin2"), world_names.reading(first_world.observation_id, "goblin1", "a goblin")):
            self.assertIsNotNone(saved_world.frame(world_subject))
        self.assertEqual(by_name["readable-world"][-2]["answer"], "((:seq north))")
        saved_exit = saved_world.frame(world_names.exit(second_world.observation_id, edge["exit_id"], "north", altar["room_id"]))
        self.assertEqual(saved_exit.scalar("som-exit-to").value, world_names.room(garden["room_id"]))
        healer = npc_names.npc(considered["A healer"].being_id, "A healer")
        baker = npc_names.npc(considered["Baker"].being_id, "Baker")
        goblin = npc_names.npc(considered["A goblin"].being_id, "A goblin")
        self.assertEqual(by_name["bootstrap-npc-classification"][-5]["answer"], f"((:seq {healer} {baker}))")
        self.assertEqual(by_name["bootstrap-npc-classification"][-4]["answer"], f"((:seq {goblin}))")
        self.assertEqual(by_name["bootstrap-npc-classification"][-3]["answer"], f"((:seq {healer}))")
        for name in ("A healer", "Baker"):
            self.assertNotIn(npc_names.mobile(considered[name].being_id), by_name["bootstrap-npc-classification"][-2]["answer"])
        saved_npcs = PlayerSituation.from_text(player, answers("bootstrap-npc-classification")[-1].text)
        self.assertEqual(saved_npcs.frame(healer).scalar("som-consider-mark").value, "mota")
        self.assertEqual(saved_npcs.frame(baker).scalar("som-npc-type").value, "shopkeeper")
        self.assertTrue(healer.startswith("*som-npc-a-healer--"))
        self.assertEqual(by_name["safe-room-healer"][-3]["answer"], "((:seq))")
        self.assertEqual(by_name["safe-room-healer"][-2]["answer"], f"((:seq {safe_healer}))")
        saved_safe = PlayerSituation.from_text(player, answers("safe-room-healer")[-1].text)
        self.assertEqual(saved_safe.frame(safe_healer).scalar("som-consider-mark").value, "room")
        self.assertEqual(saved_safe.frame(safe_healer).scalar("som-npc-type").value, "healer")
        self.assertEqual(saved_safe.frame(safe_room).scalar("som-safe-room").value, "t")
        self.assertEqual(by_name["safe-room-queries"][1]["answer"], f"((:seq {safe_room}))")
        self.assertEqual(by_name["safe-room-queries"][-3]["answer"], f"((:seq {safe_room}))")
        self.assertEqual(by_name["safe-room-queries"][-2]["answer"], f"((:seq {safe_area}))")
        self.assertEqual(by_name["safe-room-queries"][-1]["answer"], "((:seq))")
        for label, author, levels in (("readable-area", "Romy", "1-5"), ("readable-area-cleared", "", "")):
            exported = answers(label)[-1].text
            self.assertIn(area_frame(player, "In the Air"), exported)
            restored = WorldKnowledge()
            restored.apply_situation(PlayerSituation.from_text(player, exported))
            self.assertEqual(restored.area_named("In the Air").author, author)
            self.assertEqual(restored.area_named("In the Air").level_range, levels)
        self.assertEqual(decode.commands(answers("typed-commands"))[1][0].name, "look")
        self.assertEqual(decode.area(answers("typed-area"))[1].name, "Temple")
        self.assertEqual(decode.route(answers("typed-route"))[1].steps[0].direction, "north")
        self.assertEqual(decode.mobile(answers("typed-mobile"))[1].encounter_frame, mobile)
        self.assertEqual(decode.gear(answers("typed-gear"))[0], "complete")
        self.assertEqual(decode.gear(answers("typed-gear-blocked"))[0], by_name["gear-before"][-4]["answer"].strip("()"))
        self.assertEqual(decode.gear(answers("typed-gear-planned"))[0], "planned")
        self.assertEqual(decode.gear(answers("typed-gear-planned"))[1].strategy[0].kind, "equip")
        self.assertEqual(decode.aggression(answers("typed-aggression-empty"))[0], "empty")
        self.assertEqual(decode.aggression(answers("typed-aggression-danger"))[1].wanderers, (mobile,))
        self.assertEqual(decode.aggression(answers("typed-aggression-incomplete"))[0], "incomplete")
        self.assertNotIn(decode.gear(answers("recovery-revoked-gear"))[0], {"planned", "complete"})
        self.assertEqual(decode.commands(answers("recovery-revoked-commands")), ("empty", ()))
        for label in ("canonical-initial", "canonical-raw", "canonical-enriched", "canonical-cleared"):
            self.assertEqual(by_name[label][-3]["answer"], f"((:seq {subject}))")
        self.assertEqual(by_name["canonical-initial"][-2]["answer"], '("Initial help.")')
        self.assertEqual(by_name["canonical-raw"][-2]["answer"], '("Raw help.")')
        self.assertEqual(by_name["canonical-enriched"][-2]["answer"], '("Enriched help.")')
        self.assertEqual(by_name["canonical-cleared"][-2]["answer"], "nil")
        self.assertEqual(by_name["canonical-cleared"][-1]["answer"], "nil")


if __name__ == "__main__":
    unittest.main()
