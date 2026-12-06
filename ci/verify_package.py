import json
import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

from ci.artifacts import MANIFEST, RECEIPT, ROOT, digest, read_artifacts


def main() -> None:
    manifest, files = read_artifacts()
    RECEIPT.unlink(missing_ok=True)
    wheel = next(path for path in files if path.suffix == ".whl")
    with tempfile.TemporaryDirectory(prefix="installed-", dir=ROOT / "build" / "ci") as directory:
        host = Path(directory)
        environment = host / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        scripts = environment / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        subprocess.run([str(python), "-m", "pip", "install", str(wheel)], cwd=host, env=env, check=True)
        code = "import importlib, importlib.metadata, pkgutil, som_agentic_player as p; from som_agentic_player import AgentRuntime, HostSession; [importlib.import_module(m.name) for m in pkgutil.walk_packages(p.__path__, p.__name__ + '.')]; assert importlib.metadata.version('som-agentic-player') == " + repr(manifest["version"])
        subprocess.run([str(python), "-I", "-c", code], cwd=host, env=env, check=True)
        for module in ("som_agentic_player", "som_agentic_player.cli"):
            subprocess.run([str(python), "-I", "-m", module, "--help"], cwd=host, env=env, check=True)
        for command in ("som-agentic-player", "som-agentic-control"):
            executable = scripts / (command + (".exe" if os.name == "nt" else ""))
            subprocess.run([str(executable), "--help"], cwd=host, env=env, check=True)
    RECEIPT.write_text(json.dumps({"manifest_sha256": digest(MANIFEST)}, indent=2) + "\n", encoding="utf-8")
    print("Installed wheel imports and launchers verified outside the source tree")


if __name__ == "__main__":
    main()
