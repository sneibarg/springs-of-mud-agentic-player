import argparse
import json
import os
import subprocess
import sys
from urllib.parse import urlsplit

from ci.artifacts import MANIFEST, RECEIPT, digest, read_artifacts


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
    args = parser.parse_args()
    url = repository_url(args.repository_url)
    files = publication_files()
    if not os.environ.get("TWINE_USERNAME") or not os.environ.get("TWINE_PASSWORD"):
        raise ValueError("Jenkins must supply TWINE_USERNAME and TWINE_PASSWORD")
    subprocess.run([sys.executable, "-m", "twine", "upload", "--non-interactive", "--disable-progress-bar", "--repository-url", url, *map(str, files)], check=True)


if __name__ == "__main__":
    main()
