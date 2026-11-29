"""Compatibility launcher for python -m main and python src/main.py."""

from som_agentic_player.main import cli_main


if __name__ == "__main__":
    raise SystemExit(cli_main())
