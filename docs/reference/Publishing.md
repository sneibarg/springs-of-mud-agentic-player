# Jenkins and Nexus publication

The existing artifact server used by som-knowledge-machine is Sonatype Nexus at `http://dragon:8089`, rather than JFrog Artifactory. Nexus [supports PyPI repositories](https://help.sonatype.com/en/pypi-repositories.html), so this Python library can use the same server. Python packages need a PyPI repository; the existing Maven repositories cannot serve pip imports.

## One-time server setup

An administrator must create or confirm these repositories on the existing server:

| Repository | Format/type | Purpose |
| --- | --- | --- |
| `pypi-hosted` | PyPI hosted | Upload this library's wheels and source archives; disable redeployment |
| `pypi-proxy` | PyPI proxy | Proxy `https://pypi.org/` for public dependencies |
| `pypi-all` | PyPI group | Put `pypi-hosted` first, then `pypi-proxy`; consumers use this single index |

These are proposed names, not confirmation that the repositories already exist. Anonymous Nexus repository discovery returned no visible repositories. The upload URL is configurable if the administrator chooses a different hosted name.

Create a Jenkins **Username with password** credential (suggested ID: `nexus-pypi`). Use a Nexus service account with read, browse, add and edit privileges for `pypi-hosted` and no administrative permissions. An existing suitable Jenkins credential can also be selected. Maven credentials from the knowledge-machine build are not automatically available to Twine.

Consumers need read access to the group and member repositories, either through Nexus anonymous access or their own read-only credentials. Keep credentials in Jenkins or the consumer's credential manager, outside source control.

## Jenkins job

Keep the existing Jenkins job's **Git SCM checkout** and add one **Execute shell** build step:

```sh
sh ./deploy.sh
```

Under **Build Environment → Use secret text(s) or file(s)**, add a **Username and password (separated)** binding, select the Nexus credential, and set username variable **`TWINE_USERNAME`** and password variable **`TWINE_PASSWORD`**. This requires the Jenkins Credentials Binding plugin. Credentials are environment variables, never command-line arguments. Use a trusted repository job; do not bind publishing credentials in jobs that execute untrusted pull-request code.

Configure these optional non-secret environment variables through your Jenkins job configuration:

| Variable | Default | Meaning |
| --- | --- | --- |
| `PYTHON_COMMAND` | `python3` | Python executable name or absolute path, without arguments |
| `TWINE_REPOSITORY_URL` | `http://dragon:8089/repository/pypi-hosted/` | Hosted PyPI upload endpoint |
| `PUBLISH` | `true` | Set to `false` to validate without uploading |

Jenkins supplies `BUILD_NUMBER` and `GIT_BRANCH`. The script also accepts `BRANCH_NAME`, `TAG_NAME` and `CHANGE_ID` for compatible job types. It detects an exact Git tag at HEAD when `TAG_NAME` is absent, so a freestyle job can build a release by checking out the release tag. Ensure the Git checkout fetches tags. Untagged main builds publish development versions; other branches and pull requests validate without publication.

The agent needs a POSIX shell, Git, Python **3.11 or newer** with venv/pip, and network access to the package index and Nexus. The installed library still supports Python 3.10+. Windows agents need a shell such as Git Bash and may need `PYTHON_COMMAND=python`.

The pipeline installs CI tools in `.venv-ci`, runs both `Test*.py` and `test_*.py` unit suites, builds a wheel and source archive, checks metadata with Twine, then installs the wheel into a clean environment outside the source tree. That check imports every library module and exercises both console and module launchers. Live game/service tests and the opt-in KM integration test are excluded; localhost control-socket tests remain included.

Add Jenkins post-build actions **Publish JUnit test result report** with `build/ci/test-results/*.xml`, and **Archive the artifacts** with `build/ci/artifacts/*` (enable fingerprinting). The artifacts include both distributions, a source-commit/version/SHA-256 manifest, and an installed-wheel verification receipt. The script uploads exactly the verified distributions. A failed test, package check, installation or upload fails the shell step. Duplicate versions are errors, rather than silently skipped uploads. Disable concurrent builds in this job because the script uses workspace-local build directories.

## Versions

`pyproject.toml` owns the release version. A main build with Jenkins build number 42 and project version `0.1.0` publishes **`0.1.0.dev42`**. A tag named exactly **`v0.1.0`** publishes **`0.1.0`**. Mismatched release tags fail. Packaging stages a temporary source copy; it does not edit or commit the checkout's version.

After releasing, advance the committed base version before further development builds (for example to `0.1.1`). Keep the main job's build-number sequence when migrating Jenkins jobs to avoid reused development versions. Other branches build development artifacts but do not upload them. An exact tag takes precedence over the branch name, so rebuilding a tagged commit attempts to publish that release again and fails if it already exists.

## UI repository consumption

Install a pinned release into the UI application's Python environment, then import the existing namespace:

```text
python -m pip install --index-url http://dragon:8089/repository/pypi-all/simple/ --trusted-host dragon som-agentic-player==0.1.0
```

```python
from som_agentic_player import AgentRuntime, HostSession
```

The index is the group's **`/simple/`** endpoint. Uploads use the hosted repository root, **without `/simple/`**. Once Nexus uses HTTPS, use its HTTPS URL and omit `--trusted-host`. Prefer the single group index over an additional public index. Pin a development version explicitly, such as `==0.1.0.dev42`, when testing an unreleased integration. Wheels contain library code; host configuration, collection fixtures, checkpoints and credentials remain external.

## Local validation

With a virtual environment active and this checkout as the working directory:

```text
python -m pip install -r ci/requirements.txt .
python -m ci.run_tests
python -m ci.build_package --build-number 1
python -m ci.verify_package
```

`ci.run_tests --no-sockets` is available only for restricted local environments that prohibit loopback sockets. Jenkins runs the full unit suite. To validate release packaging without publishing, use `python -m ci.build_package --tag v0.1.0` instead of the development build command. Outputs go to `build/ci/artifacts`. Uploads require `TWINE_USERNAME`, `TWINE_PASSWORD` and `TWINE_REPOSITORY_URL`, then `python -m ci.publish_package`; keep these values out of shell history and source control. The Jenkins job supplies credentials through its environment binding.

See Sonatype's [Twine and pip configuration](https://help.sonatype.com/en/configure-pypi-with-nexus.html) for server-specific setup.
