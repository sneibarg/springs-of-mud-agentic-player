import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

from ci.artifacts import MANIFEST, RECEIPT, digest, read_artifacts


def credential_value(value: str) -> str:
    def environment_value(match):
        name = match.group(1)
        if not os.environ.get(name):
            raise ValueError("A Maven credential environment variable is missing")
        return os.environ[name]

    value = re.sub(r"\$\{env\.([^}]+)\}", environment_value, value)
    if not value or "${" in value:
        raise ValueError("Maven credentials must contain values or resolved ${env.NAME} references")
    if value.startswith("{") and value.endswith("}"):
        raise ValueError("Encrypted Maven credentials require explicit TWINE_USERNAME and TWINE_PASSWORD bindings")
    return value


def maven_credentials(settings_path: Path, server_id: str) -> tuple[str, str]:
    try:
        root = ET.parse(settings_path.expanduser()).getroot()
    except (OSError, RuntimeError):
        raise ValueError("Cannot read Maven settings; set MAVEN_SETTINGS_PATH or bind TWINE_USERNAME and TWINE_PASSWORD") from None
    except ET.ParseError:
        raise ValueError("Maven settings must contain valid XML") from None
    # Maven settings may use a default XML namespace or no namespace.
    namespace = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
    for server in root.findall(f"{namespace}servers/{namespace}server"):
        if (server.findtext(f"{namespace}id") or "").strip() == server_id:
            username = server.findtext(f"{namespace}username") or ""
            password = server.findtext(f"{namespace}password") or ""
            return credential_value(username), credential_value(password)
    raise ValueError("Maven server entry not found; set MAVEN_SERVER_ID to the Nexus server ID in settings.xml")


def publication_credentials(settings_path: Path, server_id: str) -> tuple[str, str]:
    try:
        return maven_credentials(settings_path, server_id)
    except ValueError:
        username = os.environ.get("TWINE_USERNAME", "")
        password = os.environ.get("TWINE_PASSWORD", "")
        if username and password:
            return username, password
        if username or password:
            raise ValueError("Maven credentials are unavailable; fallback requires both TWINE_USERNAME and TWINE_PASSWORD") from None
        raise


def publication_files():
    _, files = read_artifacts()
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    if receipt.get("manifest_sha256") != digest(MANIFEST):
        raise ValueError("The current artifacts have not passed installed-wheel verification")
    return files


def repository_url(value: str) -> str:
    url = urlsplit(value)
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None or url.password is not None or url.query or url.fragment:
        raise ValueError("Use a plain HTTP(S) repository URL; supply credentials through Jenkins")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload the verified wheel and source archive to a hosted PyPI repository.")
    parser.add_argument("--repository-url", default=os.environ.get("TWINE_REPOSITORY_URL", ""))
    parser.add_argument("--settings", type=Path, default=Path(os.environ.get("MAVEN_SETTINGS_PATH", "~/.m2/settings.xml")))
    parser.add_argument("--server-id", default=os.environ.get("MAVEN_SERVER_ID", "nexus-releases"))
    parser.add_argument("--check-credentials", action="store_true", help="Validate credential availability without reading artifacts or uploading")
    args = parser.parse_args()
    try:
        url = repository_url(args.repository_url)
        username, password = publication_credentials(args.settings, args.server_id)
    except ValueError as error:
        parser.error(str(error))
    if args.check_credentials:
        print("Nexus publication credentials are available")
        return
    files = publication_files()
    environment = dict(os.environ, TWINE_USERNAME=username, TWINE_PASSWORD=password)
    subprocess.run([sys.executable, "-m", "twine", "upload", "--non-interactive", "--disable-progress-bar", "--repository-url", url, *map(str, files)], env=environment, check=True)


if __name__ == "__main__":
    main()
