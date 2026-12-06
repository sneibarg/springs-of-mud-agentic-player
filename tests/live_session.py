"""One live SpringsOfMUD session for integration tests.

Auth comes from resources/agent.yml. Telnet uses the saved profile host when
that profile names one, and agent.yml otherwise.
"""

import os
import socket
import sys
import time
import unittest
from pathlib import Path
from urllib.parse import urlparse


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from som_agentic_player.agent.AgentConfig import AgentConfig
from som_agentic_player.net.AccountSession import AccountSession
from som_agentic_player.net.rest.ConnectionCatalog import ConnectionCatalog
from som_agentic_player.channel.CommandChannel import CommandChannel


ROOT = Path(__file__).resolve().parents[1]
PROFILE = "SpringsOfMUD"
SKIP_REASON = f"{PROFILE} auth or telnet is not accepting connections."
QUIT_PHRASE = "Alas, all good things must come to an end."
PROMPT_TIMEOUT_S = 20.0


def _tcp_open(host: str, port: int, timeout_s: float = 0.8) -> bool:
    if not host or port < 1:
        return False
    probe = socket.socket()
    probe.settimeout(timeout_s)
    try:
        probe.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _endpoint(url: str, default_port: int) -> tuple[str, int]:
    parsed = urlparse(url if "://" in url else f"http://{url}")
    return parsed.hostname or "", parsed.port or default_port


class LivePlay:
    """A logged-on character. `close` quits before it drops the socket."""

    def __init__(self, account: AccountSession, channel: CommandChannel):
        self.account = account
        self.channel = channel
        self.character = account.character
        self._quit = False

    def exchange(self, command: str) -> list[str]:
        return self.channel.exchange(command, timeout_s=PROMPT_TIMEOUT_S)

    def quit(self) -> list[str]:
        if self._quit:
            return []
        client = self.account.session.client
        client.send_line("quit")
        self._quit = True
        lines = []
        deadline = time.monotonic() + PROMPT_TIMEOUT_S
        while time.monotonic() < deadline:
            line = client.poll_line()
            if line is None:
                time.sleep(0.05)
                continue
            lines.append(line)
            if "all good things must come to an end" in line:
                return lines
        return lines

    def close(self) -> None:
        try:
            client = None
            if self.account.session is not None:
                client = self.account.session.client
            if not self._quit and client is not None and client.connected:
                try:
                    self.quit()
                except OSError:
                    try:
                        client.send_line("quit")
                        time.sleep(1)
                    except OSError:
                        pass
        finally:
            self.account.close()


def open_live_play() -> LivePlay | None:
    """Log on the lowest-level character. None means auth or telnet is closed."""
    config = AgentConfig.load(ROOT / "resources" / "agent.yml")
    catalog = ConnectionCatalog.load(config.connections_path)
    saved = catalog.named(PROFILE)
    auth_host, auth_port = _endpoint(config.auth_base_url, 8169)
    telnet_host = saved.telnet_host or config.telnet_host
    telnet_port = saved.telnet_port if saved.telnet_port is not None else config.telnet_port
    if not _tcp_open(auth_host, auth_port) or not _tcp_open(telnet_host, telnet_port):
        return None

    account = AccountSession(catalog, auth_base_url=config.auth_base_url, login_path=config.login_path, telnet_host=config.telnet_host, telnet_port=config.telnet_port)
    try:
        connected = account.connect(PROFILE)
        if not connected.startswith("Connected as ") or "failed" in connected.lower():
            raise RuntimeError(connected)
        character = account.auth.lowest_level_character()
        logged = account.logon(character.name)
        if logged != f"Logged on as {character.name}.":
            raise RuntimeError(logged)
        channel = CommandChannel(account.session.client, timeout_s=PROMPT_TIMEOUT_S, replace_existing="Y")
        channel.read_until_prompt(PROMPT_TIMEOUT_S)
        if not channel.saw_prompt:
            raise RuntimeError("No playing prompt after logon.")
        return LivePlay(account, channel)
    except Exception:
        _abandon(account)
        raise


def require_live_play(test: unittest.TestCase) -> LivePlay:
    play = open_live_play()
    if play is None:
        test.skipTest(SKIP_REASON)
    return play


def _abandon(account: AccountSession) -> None:
    try:
        if account.session is not None and account.session.client.connected:
            try:
                account.session.client.send_line("quit")
                time.sleep(1)
            except OSError:
                pass
    finally:
        account.close()
