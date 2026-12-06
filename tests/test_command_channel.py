import os
import sys
import unittest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.channel.CommandChannel import CommandChannel
from som_agentic_player.channel.PlayError import PromptTimeout, SessionDeclined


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


class TestCommandChannel(unittest.TestCase):
    def _channel(self, client: _QueueClient, replace_existing: str = "Y") -> CommandChannel:
        clock = _Clock()
        return CommandChannel(client, timeout_s=0.3, poll_interval_s=0.1, replace_existing=replace_existing, clock=clock, sleep=clock.sleep)

    def test_pager_is_acknowledged_and_omitted_from_the_page(self):
        client = _QueueClient()
        client.on_send["help look"] = ["LOOK", "First page.", "[Hit Enter to continue]"]
        client.on_send[""] = ["Second page.", "<10hp 10m 10mv>"]
        channel = self._channel(client)

        lines = channel.exchange("help look")

        self.assertEqual(client.sent, ["help look", ""])
        self.assertEqual(lines, ["LOOK", "First page.", "Second page."])
        self.assertTrue(channel.saw_prompt)

    def test_existing_session_is_replaced_with_y(self):
        client = _QueueClient()
        client.pending = ["That character is already playing.", "Do you wish to connect anyway (Y/N)?"]
        client.on_send["Y"] = ["Welcome to the server!", "<10hp 10m 10mv>"]
        channel = self._channel(client)

        lines = channel.read_until_prompt()

        self.assertEqual(client.sent, ["Y"])
        self.assertEqual(lines, ["That character is already playing.", "Welcome to the server!"])
        self.assertTrue(channel.saw_prompt)

    def test_declining_replacement_stops_the_session(self):
        client = _QueueClient()
        client.pending = ["Do you wish to connect anyway (Y/N)?"]
        channel = self._channel(client, replace_existing="N")

        with self.assertRaises(SessionDeclined):
            channel.read_until_prompt()
        self.assertEqual(client.sent, ["N"])

    def test_drain_returns_queued_lines_and_keeps_the_prompt(self):
        client = _QueueClient()
        client.pending = ["Marcus tells you 'Hello.'", "<20hp 100m 100mv>", "[Hit Enter to continue]"]
        client.on_send[""] = ["The rest of the page."]
        channel = self._channel(client)

        lines = channel.drain()

        self.assertEqual(lines, ["Marcus tells you 'Hello.'", "The rest of the page."])
        self.assertEqual(channel.last_prompt, "<20hp 100m 100mv>")
        self.assertEqual(client.sent, [""])

    def test_exchange_without_a_prompt_raises(self):
        client = _QueueClient()
        client.on_send["look"] = ["partial"]
        channel = self._channel(client)

        with self.assertRaises(PromptTimeout):
            channel.exchange("look")
        self.assertFalse(channel.saw_prompt)

    def test_reply_matching_waits_without_resending_the_command(self):
        client = _QueueClient()
        client.on_send["commands"] = ["The healer utters a spell.", "<10hp 10m 10mv>", "look          help", "<10hp 10m 10mv>"]
        channel = self._channel(client)
        frames = []
        lines = channel.exchange("commands", response_ready=lambda reply: reply == ["look          help"], on_unsolicited=frames.append)
        self.assertEqual(client.sent, ["commands"])
        self.assertEqual(lines, ["look          help"])
        self.assertEqual([frame.lines for frame in frames], [("The healer utters a spell.",)])

    def test_unsolicited_prompts_cannot_extend_the_matching_deadline(self):
        client = _QueueClient()
        clock = _Clock()
        channel = CommandChannel(client, timeout_s=0.5, clock=clock, sleep=clock.sleep)
        client.on_send["commands"] = ["The healer utters a spell.", "<10hp 10m 10mv>"] * 100
        original_poll = client.poll_line

        def poll_line():
            clock.now += 0.1
            return original_poll()

        client.poll_line = poll_line
        with self.assertRaises(PromptTimeout):
            channel.exchange("commands", response_ready=lambda reply: False, on_unsolicited=lambda frame: None)
        self.assertEqual(client.sent, ["commands"])
        self.assertLess(clock.now, 0.7)


if __name__ == "__main__":
    unittest.main()
