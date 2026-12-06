import threading
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

from som_agentic_player import AuthenticatedContext, HostSession, HostSessionBusy, HostSessionError
from som_agentic_player.channel.CommandChannel import CommandChannel


PROMPT = "<30hp 100m 100mv>"


class TestHostSession(unittest.TestCase):
    def setUp(self):
        self.context = AuthenticatedContext.from_json({"id": "account-id", "accountName": "account", "playerCharacterList": [{"id": "character-id", "name": "Example"}]}, auth_base_url="http://auth", jwt_token="private-token")
        self.send = Mock()
        self.close = Mock()
        self.host = HostSession(self.context, "Example", telnet_host="game", telnet_port=6969, send_line=self.send, close=self.close)

    def _lease(self):
        session = self.host._attach()
        self.host.feed_line(PROMPT)
        session = self.host._acquire(session.token)
        self.assertEqual(session.client.poll_line(), PROMPT)
        return session

    def test_construction_is_inert_and_identity_is_detached(self):
        self.context.auth.player_character_list.clear()
        self.assertEqual(self.host.character_id, "character-id")
        self.assertEqual(self.host.authentication.auth.character_named("Example").id, "character-id")
        self.assertNotIn("private-token", repr(self.host))
        self.assertEqual(self.host.status().owner, "manual")
        self.send.assert_not_called()
        self.close.assert_not_called()
        with self.assertRaises(FrozenInstanceError):
            self.host.status().owner = "runtime"

    def test_host_transcript_keeps_input_and_output_in_one_normal_flow(self):
        transcript = []

        def submit(line):
            transcript.append(("input", line))
            for received in ("A room.", PROMPT):
                transcript.append(("output", received))
                self.host.feed_line(received)

        self.send.side_effect = submit
        self.host.feed_line(PROMPT)
        self.host.send_manual("look")
        human = list(transcript)
        transcript.clear()
        session = self.host._attach()
        session = self.host._acquire(session.token)
        session.client.poll_line()
        self.assertEqual(CommandChannel(session.client).exchange("look"), ["A room."])
        self.assertEqual(transcript, human)

    def test_host_rendering_does_not_consume_or_drop_agent_replies(self):
        session = self._lease()
        transcript = []
        for index in range(1200):
            line = f"line {index}"
            transcript.append(line)
            self.host.feed_line(line)
        self.host.feed_line(PROMPT)
        incoming = [session.client.poll_line() for _ in range(1201)]
        self.assertEqual(incoming, transcript + [PROMPT])
        self.assertIsNone(session.client.poll_line())

    def test_manual_and_runtime_commands_cannot_overlap_and_old_leases_stay_invalid(self):
        session = self._lease()
        with self.assertRaises(HostSessionBusy):
            self.host.send_manual("north")
        self.host._release(session.token)
        self.assertFalse(session.client.connected)
        self.host.send_manual("look")
        with self.assertRaises(HostSessionBusy):
            self.host._acquire(session.token)
        self.host.feed_line("A changed room.")
        self.host.feed_line(PROMPT)
        fresh = self.host._acquire(session.token)
        self.assertFalse(session.client.connected)
        self.assertTrue(fresh.client.connected)
        with self.assertRaises(HostSessionBusy):
            session.client.send_line("look")
        self.assertEqual(fresh.client.poll_line(), PROMPT)
        self.assertIsNone(fresh.client.poll_line())
        self.assertEqual(self.send.call_args_list[0].args, ("look",))

    def test_takeover_waits_for_the_manual_send_callback_and_response(self):
        self.host.feed_line(PROMPT)
        attached = self.host._attach()
        entered, release = threading.Event(), threading.Event()

        def send(line):
            entered.set()
            release.wait(2)

        self.send.side_effect = send
        sender = threading.Thread(target=lambda: self.host.send_manual("look"))
        sender.start()
        self.assertTrue(entered.wait(1))
        result = []

        def take():
            try:
                result.append(self.host._acquire(attached.token))
            except HostSessionBusy:
                result.append("waiting for prompt")

        takeover = threading.Thread(target=take)
        takeover.start()
        try:
            self.assertEqual(result, [])
        finally:
            release.set()
            sender.join(2)
            takeover.join(2)
        self.assertEqual(result, ["waiting for prompt"])

    def test_single_attachment_and_connection_close_policy(self):
        session = self.host._attach()
        with self.assertRaises(HostSessionBusy):
            self.host._attach()
        session.close()
        session.close()
        self.close.assert_not_called()
        self.assertFalse(self.host.status().attached)
        owned = HostSession(self.context, "Example", telnet_host="game", telnet_port=6969, send_line=self.send, close=self.close, close_on_stop=True)
        session = owned._attach()
        session.close()
        session.close()
        self.close.assert_called_once()
        self.assertFalse(owned.connected)

    def test_disconnect_invalidates_authority_and_rejects_another_stream(self):
        session = self._lease()
        self.host.disconnected()
        self.assertFalse(session.client.connected)
        with self.assertRaises(HostSessionError):
            self.host.feed_line(PROMPT)
        with self.assertRaises(HostSessionError):
            session.client.send_line("look")
        session.close()
        self.close.assert_not_called()

    def test_pending_response_blocks_detach_to_manual_until_explicit_recovery(self):
        session = self._lease()
        session.client.send_line("north")
        session.close()
        self.assertEqual(self.host.status().owner, "blocked")
        with self.assertRaises(HostSessionBusy):
            self.host.send_manual("look")
        with self.assertRaises(HostSessionBusy):
            self.host.recover_manual()
        self.host.feed_line("The northern room.")
        self.host.feed_line(PROMPT)
        self.host.recover_manual()
        self.assertEqual(self.host.status().owner, "manual")
        self.send.assert_called_once_with("north")

    def test_send_failure_cannot_reuse_a_prompt_observed_before_the_failure(self):
        session = self._lease()

        def uncertain(line):
            self.host.feed_line(PROMPT)
            raise OSError("write outcome unknown")

        self.send.side_effect = uncertain
        with self.assertRaises(HostSessionError):
            session.client.send_line("look")
        session.close()
        with self.assertRaises(HostSessionBusy):
            self.host.recover_manual()
        self.host.feed_line(PROMPT)
        self.host.recover_manual()
        self.send.assert_called_once_with("look")

    def test_pager_replies_complete_the_same_exchange_without_another_writer(self):
        session = self._lease()

        def server(line):
            for text in (["First page.", "[Hit Enter to continue]"] if line == "look" else ["Second page.", PROMPT]):
                self.host.feed_line(text)

        self.send.side_effect = server
        channel = CommandChannel(session.client, timeout_s=0.1, poll_interval_s=0.001)
        self.assertEqual(channel.exchange("look"), ["First page.", "Second page."])
        self.assertEqual([call.args[0] for call in self.send.call_args_list], ["look", ""])
        self.host._release(session.token)

    def test_disconnect_during_a_failed_send_keeps_disconnected_ownership(self):
        session = self._lease()

        def send(line):
            self.host.disconnected()
            raise OSError("connection closed while sending")

        self.send.side_effect = send
        with self.assertRaises(HostSessionError):
            session.client.send_line("look")
        self.assertEqual(self.host.status().owner, "disconnected")
        self.assertFalse(session.client.connected)

    def test_incomplete_unsolicited_frame_blocks_handoff(self):
        session = self._lease()
        self.host.feed_line("A partial arrival message.")
        self.assertFalse(self.host.status().at_prompt)
        with self.assertRaises(HostSessionBusy):
            self.host._release(session.token)
        self.assertEqual(session.client.poll_line(), "A partial arrival message.")
        self.host.feed_line(PROMPT)
        self.assertEqual(session.client.poll_line(), PROMPT)
        self.host._release(session.token)

    def test_adapter_rejects_multiline_input_and_ambiguous_ownership(self):
        with self.assertRaises(ValueError):
            self.host.feed_line("one\ntwo")
        with self.assertRaises(ValueError):
            self.host.send_manual("look\r\nquit")
        with self.assertRaises(ValueError):
            HostSession(self.context, "Example", telnet_host="game", telnet_port=6969, send_line=self.send, close_on_stop=True)


if __name__ == "__main__":
    unittest.main()
