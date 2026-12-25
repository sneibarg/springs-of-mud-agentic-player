import argparse
import sys

from som_agentic_player.cli.ControlClient import ControlClient, UnknownCommand
from som_agentic_player.cli.ControlProtocol import BOOTSTRAP_USAGE, DEFAULT_HOST, DEFAULT_PORT, PROVISIONS_USAGE, TRAINING_USAGE, WK_USAGE


USAGE = "Usage: som-agentic-control [--port PORT] <command>\n" f"Commands: idle, play, explore [on|off|cautious|steady|bold], {PROVISIONS_USAGE}, {TRAINING_USAGE}, {BOOTSTRAP_USAGE}, list, connect <name>, logon <name>, " f"memory, {WK_USAGE}, evidence review [id|offset], evidence discard <id|all>, output [on|off|file [off|path]]"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cli", description="Send one command to the local agent control.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Must be localhost")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    line = " ".join(args.command).strip()
    if not line:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        client = ControlClient(args.host, args.port)
        reply = client.invoke(line)
    except UnknownCommand as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError:
        print(f"Control is not listening on 127.0.0.1:{args.port}.", file=sys.stderr)
        return 1
    print(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
