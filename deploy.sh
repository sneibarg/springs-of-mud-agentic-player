#!/bin/sh
# Jenkins Execute Shell entry point. Credentials come from Jenkins bindings.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
PYTHON_COMMAND="${PYTHON_COMMAND:-python3}"
"$PYTHON_COMMAND" -m venv .venv-ci
if [ -x .venv-ci/bin/python ]; then
    CI_PYTHON=.venv-ci/bin/python
else
    CI_PYTHON=.venv-ci/Scripts/python.exe
fi

# Freestyle Git jobs do not normally set TAG_NAME or BRANCH_NAME.
TAG_NAME="${TAG_NAME:-$(git describe --tags --exact-match HEAD 2>/dev/null || true)}"
BRANCH_NAME="${BRANCH_NAME:-${GIT_BRANCH:-$(git symbolic-ref --short -q HEAD || true)}}"
export TAG_NAME
TWINE_REPOSITORY_URL="${TWINE_REPOSITORY_URL:-http://dragon:8089/repository/pypi-hosted/}"
export TWINE_REPOSITORY_URL

"$CI_PYTHON" -m pip install -r ci/requirements.txt .
"$CI_PYTHON" -m ci.run_tests
"$CI_PYTHON" -m ci.build_package
"$CI_PYTHON" -m ci.verify_package

case "${PUBLISH:-true}" in
    false) echo 'Publication disabled; verified artifacts are in build/ci/artifacts.'; exit 0 ;;
    true) ;;
    *) echo 'PUBLISH must be true or false.' >&2; exit 1 ;;
esac
if [ -n "${CHANGE_ID:-}" ]; then
    echo 'Pull request validated without publication.'
elif [ -n "$TAG_NAME" ]; then
    "$CI_PYTHON" -m ci.publish_package
else
    case "$BRANCH_NAME" in
        main|origin/main|refs/heads/main|refs/remotes/origin/main) "$CI_PYTHON" -m ci.publish_package ;;
        *) echo 'Branch validated without publication.' ;;
    esac
fi
