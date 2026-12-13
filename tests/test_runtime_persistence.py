import io
import json
import os
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.memory.PendingAction import PendingAction
from som_agentic_player.memory.PlaySession import PlaySession
from som_agentic_player.memory.WorkingMemory import WorkingMemory
from som_agentic_player.net.rest.KmClient import KmClient, KmError
from som_agentic_player.net.rest.KmPlayer import KmPlayer
from som_agentic_player.net.rest.KmSaveResult import KmSaveResult
from som_agentic_player.session.CheckpointStore import CheckpointStore
from som_agentic_player.evidence.EvidenceHandoff import EvidenceHandoff
from som_agentic_player.play.GameplayEngine import GameplayEngine
from som_agentic_player.session.KmPersistence import KmPersistence
from som_agentic_player.km.KmSyntax import frame
from som_agentic_player.km.WorldFrameNames import WorldFrameNames
from som_agentic_player.observe.ObservationPipeline import ObservationPipeline
from som_agentic_player.channel.PlayError import PlayError, PromptTimeout
from som_agentic_player.evidence.RecoveryHandoff import RecoveryHandoff
from som_agentic_player.session.RuntimeCheckpoint import RuntimeCheckpoint
from som_agentic_player.session.RuntimePersistence import RuntimePersistence
from som_agentic_player.session.SessionBinding import SessionBinding
from som_agentic_player.knowledge.WorldKnowledge import WorldKnowledge
from tests.test_evidence_handoff import _bound, _commands
from tests.test_gameplay_engine import _Clock, _QueueClient, _channel, _LOOK, _SCORE
from tests.test_km_client import _Response


def _saving():
    memory, account, agent, player, binding = _bound()
    player.save = Mock(return_value=KmSaveResult(True, "*" + player.name, "/server/player.km"))
    return memory, account, agent, player, binding


def _recovered():
    memory, account, agent, player, binding = _saving()
    old = _commands(memory, ["look"])
    memory.session.evidence.acknowledge([old.observation_id])
    memory, knowledge = RuntimeCheckpoint.capture(agent, memory).restore()
    account.session = SimpleNamespace(client=_QueueClient())
    binding = SessionBinding(account, agent, player, memory)
    binding.prepare()
    memory.session.last_prompt = "<30hp 10m 10mv>"
    binding.activate()
    fresh = _commands(memory, ["score"])
    return memory, account, agent, player, binding, old, fresh


class TestKmPlayerSave(unittest.TestCase):
    def test_save_uses_scoped_endpoint_empty_body_and_bounded_timeout(self):
        request = Mock(return_value=_Response(payload={"ok": True, "player": "*Player-a-b", "file": "D:/exports/a.km"}))
        client = KmClient("http://nlp", request=request, players_path="/custom/players/")
        result = KmPlayer(client, "a", "b").save(timeout_s=0.5)
        self.assertEqual(result, KmSaveResult(True, "*Player-a-b", "D:/exports/a.km"))
        self.assertEqual(request.call_args.args, ("POST", "http://nlp/custom/players/Player-a-b/save"))
        self.assertEqual(request.call_args.kwargs["json"], {})
        self.assertEqual(request.call_args.kwargs["timeout"], 0.5)
        self.assertEqual(client.timeout_s, 120.0)

    def test_rejected_invalid_and_wrong_player_saves_never_confirm(self):
        for payload in ({"ok": False, "player": "*Player-a", "file": "a.km"}, {"ok": True, "player": "*Other", "file": "a.km"}, {"ok": True, "player": "*Player-a", "file": ""}, {"ok": "true", "player": "*Player-a", "file": "a.km"}):
            with self.subTest(payload=payload):
                client = KmClient(request=Mock(return_value=_Response(payload=payload)))
                with self.assertRaises(KmError):
                    client.save_player("Player-a")

    def test_invalid_names_do_not_send_a_save(self):
        request = Mock()
        client = KmClient(request=request)
        for name in ("Global", "*Global", "../other", "", None):
            with self.assertRaises(KmError):
                client.save_player(name)
        request.assert_not_called()

    def test_http_failure_and_timeout_remain_save_failures(self):
        for request in (Mock(return_value=_Response(status_code=404, payload={"error": "Player missing"})), Mock(side_effect=TimeoutError())):
            with self.assertRaises(KmError):
                KmClient(request=request).save_player("Player-a")

    def test_export_success_never_acknowledges_pending_evidence(self):
        memory, account, agent, player, binding = _saving()
        record = _commands(memory, ["look"])
        exporter = KmPersistence(memory, binding, validate=binding.guard)
        self.assertTrue(exporter.tick(reason="shutdown"))
        self.assertEqual(memory.session.km_save.status, "saved")
        self.assertEqual(memory.session.km_save.accepted_ids, [])
        self.assertNotIn(record.observation_id, memory.session.evidence.accepted_ids)

    def test_assertion_acceptance_does_not_imply_export_and_failed_export_preserves_it(self):
        memory, account, agent, player, binding = _saving()
        record = _commands(memory, ["look"])
        EvidenceHandoff(memory, binding, validate=binding.guard).tick(reason="bootstrap")
        self.assertEqual(memory.session.km_save.status, "never")
        player.save.side_effect = KmError("export failed")
        self.assertFalse(KmPersistence(memory, binding, validate=binding.guard).tick(reason="shutdown"))
        self.assertIn(record.observation_id, memory.session.evidence.accepted_ids)
        self.assertEqual(memory.session.km_save.status, "failed")

    def test_export_captures_only_accepted_subset_and_partial_receipts(self):
        memory, account, agent, player, binding = _saving()
        first = _commands(memory, [])
        second = _commands(memory, ["look"])
        memory.session.evidence.acknowledge([first.observation_id])
        memory.session.handoff.accepted_through = first.sequence
        memory.session.handoff.next_expression[second.observation_id] = 1
        exporter = KmPersistence(memory, binding, validate=binding.guard)
        self.assertTrue(exporter.tick())
        self.assertEqual(memory.session.km_save.accepted_ids, [first.observation_id])
        self.assertEqual(memory.session.km_save.accepted_through, first.sequence)
        self.assertNotIn(second.observation_id, memory.session.evidence.accepted_ids)

    def test_periodic_cadence_dirty_receipts_and_failure_backoff(self):
        memory, account, agent, player, binding = _saving()
        clock = _Clock()
        exporter = KmPersistence(memory, binding, validate=binding.guard, clock=clock)
        self.assertTrue(exporter.tick())
        clock.now = 31
        self.assertFalse(exporter.tick())
        record = _commands(memory, [])
        memory.session.evidence.acknowledge([record.observation_id])
        player.save.side_effect = KmError("failed")
        self.assertFalse(exporter.tick())
        self.assertFalse(exporter.tick(reason="shutdown"))
        self.assertEqual(player.save.call_count, 2)
        clock.now += 5
        player.save.side_effect = None
        self.assertTrue(exporter.tick())

    def test_identity_change_during_export_does_not_record_success(self):
        memory, account, agent, player, binding = _saving()
        player.save.side_effect = lambda **kwargs: setattr(account, "session", SimpleNamespace(client=_QueueClient())) or KmSaveResult(True, "*" + player.name, "a.km")
        self.assertFalse(KmPersistence(memory, binding, validate=binding.guard).tick(reason="idle"))
        self.assertEqual(memory.session.km_save.saved_at, "")

    def test_export_receipt_snapshot_does_not_claim_later_acceptance(self):
        memory, account, agent, player, binding = _saving()
        record = _commands(memory, [])
        player.save.side_effect = lambda **kwargs: memory.session.evidence.acknowledge([record.observation_id]) or KmSaveResult(True, "*" + player.name, "a.km")
        self.assertTrue(KmPersistence(memory, binding, validate=binding.guard).tick())
        self.assertEqual(memory.session.km_save.accepted_ids, [])


class TestRuntimeCheckpoint(unittest.TestCase):
    def test_checkpoint_preserves_immutable_payloads_and_opaque_encounter_keys(self):
        memory, account, agent, player, binding = _saving()
        observations = ObservationPipeline(memory, WorldKnowledge())
        observations.receive(_LOOK, "look", origin="gameplay")
        target = memory.current_beings()[0]
        memory.session.pending_action = PendingAction("consider a goblin", target_id=target.being_id)
        record = observations.receive(["A goblin looks like an easy kill."], "consider a goblin", origin="gameplay")
        self.assertEqual(record.payload["fresh_considers"][target.being_id], "safe")
        memory.session.evidence.append("opaque", origin="gameplay", payload={"Opaque-MapKey": {"Frame-AbCd": "unchanged"}})
        restored = WorkingMemory.from_json(json.loads(json.dumps(memory.to_review())))
        self.assertEqual(restored.session.evidence.to_review(), memory.session.evidence.to_review())
        self.assertEqual(restored.to_review(), memory.to_review())

    def test_unbound_login_provenance_can_be_archived_but_never_replayed(self):
        memory, account, agent, player, binding = _saving()
        login = PlaySession()
        login.evidence.append("server_response", origin="bootstrap", command="login", lines=["partial login"])
        memory.prior_sessions.append(login)
        restored, _knowledge = RuntimeCheckpoint.capture(agent, memory).restore()
        self.assertFalse(restored.prior_sessions[0].recovery_pending)
        self.assertEqual(restored.prior_sessions[0].evidence.records[0].lines, ("partial login",))
        login.evidence.append("commands", origin="bootstrap", payload={"available": ["look"]}, transferable=True)
        with self.assertRaisesRegex(ValueError, "authenticated"):
            RuntimeCheckpoint.capture(agent, memory).restore()

    def test_full_review_round_trip_preserves_ids_map_items_and_encounter_considers(self):
        memory, account, agent, player, binding = _saving()
        observations = ObservationPipeline(memory, WorldKnowledge())
        observations.receive(_LOOK, "look", origin="gameplay")
        target = memory.current_beings()[0]
        memory.remember_consider(target.name, ["A goblin looks like an easy kill."], kind="mobile", being_id=target.being_id)
        memory.remember_room("Same title", room_id="Room-UpperA", items=[{"name": "sword", "item_id": "Item-UpperA"}])
        memory.remember_room("Same title", room_id="Room-UpperB", items=[])
        memory.remember_player("Friend", agentic=True, being_id="Being-UpperCase")
        memory.remember_conversation("trade", "room", "Temple", participants=["Friend"], interest=4)
        restored = WorkingMemory.from_json(json.loads(json.dumps(memory.to_review())))
        self.assertEqual(restored.to_review(), memory.to_review())
        self.assertEqual(restored.consider_for_id(target.being_id), memory.consider_for_id(target.being_id))
        room = restored.room_by_id(memory.session.room.room_id)
        self.assertIs(restored.exit_by_id(room.exit_records[0].exit_id), room.exit_records[0])

    def test_restart_preserves_pending_work_but_starts_fresh_tactical_state(self):
        memory, account, agent, player, binding = _saving()
        knowledge = WorldKnowledge()
        observations = ObservationPipeline(memory, knowledge)
        observations.receive(_LOOK, "look", origin="gameplay")
        observations.receive(_SCORE, "score", origin="gameplay")
        session = memory.session
        target = memory.current_beings()[0]
        session.combat.engage(target.being_id)
        session.pending_action = PendingAction("kill a goblin", target_id=target.being_id)
        session.evidence.acknowledge([session.evidence.pending()[0].observation_id])
        session.handoff.next_expression[session.evidence.pending()[0].observation_id] = 1
        before = len(session.evidence.records)
        restored, restored_knowledge = RuntimeCheckpoint.capture(agent, memory, knowledge).restore()
        old = restored.prior_sessions[-1]
        self.assertEqual(len(old.evidence.records), before)
        self.assertTrue(old.recovery_pending)
        self.assertEqual(old.progress.level, 1)
        self.assertEqual(old.pending_action.command, "kill a goblin")
        self.assertFalse(old.evidence.accepted_ids)
        self.assertFalse(old.handoff.next_expression)
        self.assertFalse(restored.session.room.current)
        self.assertFalse(restored.current_beings())
        self.assertFalse(restored.session.combat.fighting)
        self.assertFalse(restored.session.commands_observed)
        self.assertIsNone(restored.session.pending_action)
        self.assertIsNone(restored.session.inference.active_request)
        self.assertEqual(restored.session.progress.level, 0)
        self.assertEqual(restored_knowledge.commands.records(), knowledge.commands.records())

    def test_atomic_write_failure_preserves_previous_checkpoint_and_cleans_temp(self):
        memory, account, agent, player, binding = _saving()
        with tempfile.TemporaryDirectory() as directory:
            store = CheckpointStore(directory)
            destination = store.save(agent, memory)
            before = destination.read_bytes()
            _commands(memory, ["look"])
            with patch("som_agentic_player.session.CheckpointStore.os.replace", side_effect=PermissionError()), self.assertRaises(PermissionError):
                store.save(agent, memory)
            self.assertEqual(destination.read_bytes(), before)
            self.assertEqual(list(Path(directory).glob(".checkpoint-*.tmp")), [])

    def test_store_read_checksum_version_and_owner_validation(self):
        memory, account, agent, player, binding = _saving()
        with tempfile.TemporaryDirectory() as directory:
            store = CheckpointStore(directory)
            self.assertIsNone(store.load(agent))
            path = store.save(agent, memory)
            self.assertEqual(store.load(agent).version, 1)
            payload = json.loads(path.read_text())
            payload["checkpoint"]["memory"]["session"]["last_prompt"] = "tampered"
            path.write_text(json.dumps(payload))
            with self.assertRaisesRegex(ValueError, "checksum"):
                store.load(agent)
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                RuntimeCheckpoint.from_json({**asdict(RuntimeCheckpoint.capture(agent, memory)), "version": 99})
            with self.assertRaisesRegex(ValueError, "another owner"):
                replace(RuntimeCheckpoint.capture(agent, memory), owner={**RuntimeCheckpoint.owner_for(agent), "agent_id": "Other"}).restore()

    def test_identity_boundaries_and_source_order_are_checked(self):
        memory, account, agent, player, binding = _saving()
        record = _commands(memory, [])
        snapshot = asdict(RuntimeCheckpoint.capture(agent, memory))
        snapshot["memory"]["session"]["identity"]["session_id"] = "wrong-stream"
        with self.assertRaisesRegex(ValueError, "stream"):
            RuntimeCheckpoint.from_json(snapshot).restore()
        snapshot = asdict(RuntimeCheckpoint.capture(agent, memory))
        snapshot["memory"]["session"]["evidence"]["records"][0]["source_ids"] = ["foreign:1"]
        with self.assertRaisesRegex(ValueError, "source"):
            RuntimeCheckpoint.from_json(snapshot).restore()

    def test_checkpoint_excludes_connections_authentication_tokens_and_query_cache(self):
        memory, account, agent, player, binding = _saving()
        account.auth.jwt_token = "never-store-token"
        account.auth.password = "never-store-password"
        knowledge = WorldKnowledge()
        text = json.dumps(asdict(RuntimeCheckpoint.capture(agent, memory, knowledge)))
        self.assertNotIn("never-store", text)
        self.assertNotIn('"authentication"', text)
        self.assertNotIn('"connection"', text)
        self.assertNotIn('"conclusions"', text)

    def test_checkpoint_configuration_defaults_to_repository_state_directory(self):
        config = AgentConfig.load("resources/agent.yml")
        self.assertEqual(config.checkpoint_directory.resolve(), Path("state/checkpoints").resolve())


class TestCheckpointLifecycle(unittest.TestCase):
    def test_before_send_and_after_outcome_checkpoints_preserve_action_boundary(self):
        memory, account, agent, player, binding = _saving()
        memory.observe_commands(["look"])
        client = account.session.client
        client.on_send["look"] = _LOOK
        snapshots = []
        memory.checkpoint_callback = lambda: snapshots.append((len(client.sent), memory.session.to_review()))
        engine = GameplayEngine(_channel(client), memory, WorldKnowledge(), None)
        self.assertEqual(engine.step(), "look")
        self.assertEqual(snapshots[0][0], 0)
        self.assertEqual(snapshots[0][1]["pending_action"]["command"], "look")
        self.assertIsNone(snapshots[-1][1]["pending_action"])
        self.assertTrue(snapshots[-1][1]["room"]["current"])

    def test_failed_before_send_checkpoint_prevents_game_command(self):
        memory, account, agent, player, binding = _saving()
        memory.observe_commands(["look"])
        runtime = RuntimePersistence(Mock(save=Mock(side_effect=PermissionError())), agent, memory)
        engine = GameplayEngine(_channel(account.session.client), memory, WorldKnowledge(), None)
        with self.assertRaisesRegex(PlayError, "checkpoint"):
            engine.step()
        self.assertEqual(account.session.client.sent, [])
        self.assertEqual(memory.session.pending_action.command, "look")

    def test_interrupted_exchange_retains_raw_partial_reply_and_pending_action(self):
        memory, account, agent, player, binding = _saving()
        memory.observe_commands(["look"])
        account.session.client.on_send["look"] = ["Some partial text"]
        snapshots = []
        memory.checkpoint_callback = lambda: snapshots.append(memory.to_review())
        engine = GameplayEngine(_channel(account.session.client), memory, WorldKnowledge(), None)
        with self.assertRaises(PromptTimeout):
            engine.step()
        latest = snapshots[-1]["session"]
        self.assertEqual(latest["pending_action"]["command"], "look")
        self.assertTrue(latest["evidence"]["records"])
        self.assertEqual(account.session.client.sent, ["look"])

    def test_export_failure_still_writes_local_checkpoint(self):
        memory, account, agent, player, binding = _saving()
        player.save.side_effect = KmError("not saved")
        with tempfile.TemporaryDirectory() as directory:
            store = CheckpointStore(directory)
            runtime = RuntimePersistence(store, agent, memory)
            runtime.exporter = KmPersistence(memory, binding, validate=binding.guard)
            runtime.maintain(reason="shutdown")
            snapshot = store.load(agent)
            self.assertEqual(snapshot.memory["session"]["km_save"]["status"], "failed")
            self.assertEqual(snapshot.memory["session"]["km_save"]["saved_at"], "")



class TestRecoveryHandoff(unittest.TestCase):
    def test_historical_replay_and_tactical_reset_precede_new_evidence(self):
        memory, account, agent, player, binding, old, fresh = _recovered()
        handoff = RecoveryHandoff(memory, binding)
        self.assertFalse(handoff.synchronize())
        self.assertIn(old.observation_id, memory.prior_sessions[-1].evidence.accepted_ids)
        self.assertNotIn(fresh.observation_id, memory.session.evidence.accepted_ids)
        self.assertEqual(handoff.tick(reason="bootstrap").status, "recovery_pending")
        self.assertIn("som-gear-state (nil)", player.calls[-1][0])
        self.assertFalse(memory.prior_sessions[-1].recovery_pending)
        self.assertTrue(handoff.synchronize())
        self.assertIn(fresh.observation_id, memory.session.evidence.accepted_ids)
        self.assertIn("score", player.calls[-2][0])
        self.assertFalse(account.session.client.sent)

    def test_recovered_identity_or_world_mismatch_prevents_replay(self):
        for mismatch in ("account", "character", "world"):
            memory, account, agent, player, binding, old, fresh = _recovered()
            identity = memory.prior_sessions[-1].identity
            if mismatch == "account":
                identity.account_id = "wrong"
            elif mismatch == "character":
                identity.character_id = "wrong"
            else:
                identity.world_key = "wrong"
            handoff = RecoveryHandoff(memory, binding)
            self.assertEqual(handoff.tick(reason="bootstrap").status, "recovery_failed")
            self.assertFalse(player.calls)
            self.assertNotIn(fresh.observation_id, memory.session.evidence.accepted_ids)

    def test_unsupported_historical_work_remains_pending_and_blocks_new_queries(self):
        memory, account, agent, player, binding, old, fresh = _recovered()
        historical = memory.prior_sessions[-1]
        unsupported = historical.evidence.append("players", origin="bootstrap", payload={"players": []}, transferable=True)
        handoff = RecoveryHandoff(memory, binding)
        self.assertEqual(handoff.tick(reason="bootstrap").status, "recovery_blocked")
        self.assertNotIn(unsupported.observation_id, historical.evidence.accepted_ids)
        self.assertFalse(handoff.synchronize())
        self.assertNotIn(fresh.observation_id, memory.session.evidence.accepted_ids)

    def test_failed_replay_retries_same_expression_before_fresh_work(self):
        memory, account, agent, player, binding, old, fresh = _recovered()
        clock = _Clock()
        player.fail_at = 1
        handoff = RecoveryHandoff(memory, binding, clock=clock)
        self.assertEqual(handoff.tick(reason="bootstrap").status, "recovery_failed")
        first = player.calls[0][0]
        clock.now += 5
        player.fail_at = None
        self.assertEqual(handoff.tick(reason="bootstrap").status, "recovery_pending")
        self.assertEqual(player.calls[1][0], first)
        self.assertNotIn(fresh.observation_id, memory.session.evidence.accepted_ids)

    def test_new_world_indexes_retain_observed_historical_rooms_and_encounters(self):
        memory, account, agent, player, binding = _saving()
        ObservationPipeline(memory, WorldKnowledge()).receive(_LOOK, "look", origin="gameplay")
        old_room = memory.session.room.room_id
        old_being = memory.current_beings()[0].being_id
        memory, _knowledge = RuntimeCheckpoint.capture(agent, memory).restore()
        account.session = SimpleNamespace(client=_QueueClient())
        binding = SessionBinding(account, agent, player, memory)
        binding.prepare()
        memory.session.last_prompt = "<30hp 10m 10mv>"
        binding.activate()
        ObservationPipeline(memory, WorldKnowledge()).receive(["Another Room", "Obvious exits:", "South"], "look", origin="gameplay")
        handoff = RecoveryHandoff(memory, binding)
        self.assertEqual(handoff.tick(reason="bootstrap").status, "recovery_pending")
        self.assertEqual(handoff.tick(reason="bootstrap").status, "recovery_pending")
        player.calls.clear()
        self.assertTrue(handoff.synchronize())
        assertions = "\n".join(call[0] for call in player.calls)
        names = WorldFrameNames.from_memory(player.name, memory)
        self.assertIn(names.room(old_room), assertions)
        self.assertIn(names.mobile(old_being), assertions)
        self.assertNotIn(old_being, memory.session.room.occupant_ids)


class TestRuntimeCheckpointStartup(unittest.TestCase):
    def _run(self, directory, memory, account, agent, player, drive, *, engine=None):
        from som_agentic_player.runtime.RuntimeSession import RuntimeSession

        account.close = Mock()
        config = SimpleNamespace(checkpoint_directory=directory, connections_path="unused", auth_base_url="http://game:9080", login_path="/login", telnet_host="game", telnet_port=6969, api_base_url="http://game:9080", control_host="127.0.0.1", control_port=12345, initial_bootstrap=False)
        control = Mock()
        control.drive.side_effect = drive
        player.ensure = Mock()
        with patch("som_agentic_player.runtime.RuntimeSession.load_registry", return_value=SimpleNamespace(require=lambda _name: agent)), patch("som_agentic_player.runtime.RuntimeSession.KmPlayer", return_value=player), patch("som_agentic_player.runtime.RuntimeSession._km_client"), patch("som_agentic_player.runtime.RuntimeSession.ConnectionCatalog.load"), patch("som_agentic_player.runtime.RuntimeSession.AccountSession", return_value=account), patch("som_agentic_player.runtime.RuntimeSession.WorkingMemory", return_value=memory), patch("som_agentic_player.runtime.RuntimeSession.PlayerControl", return_value=control) as build_control, patch("som_agentic_player.main.ControlServer") as server, patch("som_agentic_player.runtime.RuntimeSession.GameplayOutput"), patch("som_agentic_player.runtime.RuntimeSession._begin_play", return_value=engine) as begin, patch("sys.stdout", new=io.StringIO()), patch("sys.stderr", new=io.StringIO()):
            session = RuntimeSession(agent.name, config, lambda kind, message: None)
            code = 0
            try:
                session.open()
                session.initial_bootstrap()
                session.drive(lambda: None, lambda: False)
            except KeyboardInterrupt:
                pass
            except Exception:
                code = 1
            finally:
                code = max(code, int(bool(session.close())))
        return code, begin, server, build_control

    def test_startup_uses_checkpoint_pending_archive_and_fresh_session(self):
        memory, account, agent, player, binding = _saving()
        record = _commands(memory, [])
        with tempfile.TemporaryDirectory() as directory:
            store = CheckpointStore(directory)
            store.save(agent, memory, WorldKnowledge())
            def drive(on_play, **kwargs):
                on_play()
                raise KeyboardInterrupt
            code, begin, server, _control = self._run(directory, WorkingMemory(), account, agent, player, drive)
            self.assertEqual(code, 0)
            restored = begin.call_args.args[4]
            self.assertFalse(restored.session.room.current)
            self.assertEqual(restored.prior_sessions[-1].evidence.records[0].observation_id, record.observation_id)
            self.assertIsNotNone(begin.call_args.kwargs["checkpoint_knowledge"])
            server.assert_not_called()

    def test_corrupt_checkpoint_stops_before_control_and_preserves_file(self):
        memory, account, agent, player, binding = _saving()
        with tempfile.TemporaryDirectory() as directory:
            store = CheckpointStore(directory)
            path = store.save(agent, memory)
            path.write_text("broken-json")
            code, begin, server, control = self._run(directory, memory, account, agent, player, lambda *args, **kwargs: None)
            self.assertEqual(code, 1)
            self.assertEqual(path.read_text(), "broken-json")
            begin.assert_not_called()
            control.assert_not_called()
            server.assert_not_called()
            account.close.assert_called_once()

    def test_idle_and_shutdown_export_and_checkpoint_independently(self):
        memory, account, agent, player, binding = _saving()
        engine = GameplayEngine(_channel(account.session.client), memory, WorldKnowledge(), None, player=binding, handoff=EvidenceHandoff(memory, binding, validate=binding.guard))
        def drive(on_play, **kwargs):
            on_play()
            kwargs["on_maintenance"]("idle")
            raise KeyboardInterrupt
        with tempfile.TemporaryDirectory() as directory:
            code, begin, server, control = self._run(directory, memory, account, agent, player, drive, engine=engine)
            self.assertEqual(code, 0)
            self.assertEqual(player.save.call_count, 2)
            self.assertEqual(CheckpointStore(directory).load(agent).memory["session"]["km_save"]["status"], "saved")
            account.close.assert_called_once()

    def test_checkpoint_failure_during_shutdown_still_closes_resources(self):
        memory, account, agent, player, binding = _saving()
        with tempfile.TemporaryDirectory() as directory, patch("som_agentic_player.session.CheckpointStore.os.replace", side_effect=PermissionError()):
            code, begin, server, control = self._run(directory, memory, account, agent, player, lambda *args, **kwargs: None)
            self.assertEqual(code, 1)
            server.assert_not_called()
            account.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
