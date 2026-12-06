#!/bin/sh
# Jenkins Execute Shell entry point. Credentials use Twine bindings or Maven settings.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
PYTHON_COMMAND="${PYTHON_COMMAND:-python3}"

# Freestyle Git jobs do not normally set TAG_NAME or BRANCH_NAME.
TAG_NAME="${TAG_NAME:-$(git describe --tags --exact-match HEAD 2>/dev/null || true)}"
BRANCH_NAME="${BRANCH_NAME:-${GIT_BRANCH:-$(git symbolic-ref --short -q HEAD || true)}}"
export TAG_NAME
TWINE_REPOSITORY_URL="${TWINE_REPOSITORY_URL:-http://dragon:8089/repository/pypi-hosted/}"
export TWINE_REPOSITORY_URL

SHOULD_PUBLISH=false
case "${PUBLISH:-true}" in
    false) ;;
    true)
        if [ -z "${CHANGE_ID:-}" ]; then
            if [ -n "$TAG_NAME" ]; then
                SHOULD_PUBLISH=true
            else
                case "$BRANCH_NAME" in
                    main|origin/main|refs/heads/main|refs/remotes/origin/main) SHOULD_PUBLISH=true ;;
                esac
            fi
        fi
        ;;
    *) echo 'PUBLISH must be true or false.' >&2; exit 1 ;;
esac
if [ "$SHOULD_PUBLISH" = true ]; then
    "$PYTHON_COMMAND" -m ci.publish_package --check-credentials
fi

"$PYTHON_COMMAND" -m venv .venv-ci
if [ -x .venv-ci/bin/python ]; then
    CI_PYTHON=.venv-ci/bin/python
else
    CI_PYTHON=.venv-ci/Scripts/python.exe
fi

"$CI_PYTHON" -m pip install -r ci/requirements.txt .
"$CI_PYTHON" -m ci.run_tests
"$CI_PYTHON" -m ci.build_package
"$CI_PYTHON" -m ci.verify_package

if [ "$SHOULD_PUBLISH" = true ]; then
    "$CI_PYTHON" -m ci.publish_package
else
    echo 'Validated without publication; verified artifacts are in build/ci/artifacts.'
fi
