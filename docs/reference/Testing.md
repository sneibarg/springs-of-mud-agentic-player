# Testing

## Routine checks

Run from the repository root with the project environment active. Use `unittest` for targeted checks and the CI runner for both test naming conventions.

```powershell
python -m unittest tests.TestOutputMatching tests.test_prompt_frames
python -m ci.run_tests
```

On Windows, use `.venv/Scripts/python.exe` if the environment is inactive. The CI runner uses `unittest-xml-reporting` from `ci/requirements.txt`. It selects top-level `Test*.py` and `test_*.py` modules, excluding `test_live_*.py` and `test_km_request_integration.py`. It replaces the JUnit XML reports in `build/ci/test-results` on each run.

The default suite includes loopback socket checks. Where local sockets are restricted, run `python -m ci.run_tests --no-sockets`. That option skips `TestControlServer` and the missing-listener case from `TestControlProtocol`, while retaining socket-free protocol tests. Jenkins uses the default suite through `deploy.sh` and then builds and verifies the installed package. See [Publishing](Publishing.md).

## Focused modules

Pass the module names below with the `tests.` prefix to `python -m unittest`. Use fixtures, fake channels, or injected clients to exercise parsing and failure paths without shared services.

| Area | Modules |
| --- | --- |
| Configuration, auth, and logon | `TestAgentConfig`, `TestRuntimeConfiguration`, `TestSavedProfileAuthentication`, `TestAuthenticatedContext`, `test_account_session`, `test_player_session`, `TestLogonKnowledge` |
| Worker, operator control, and host lease | `TestAgentRuntime`, `TestRuntimeOperations`, `TestRuntimeSessionCleanup`, `TestRuntimeCli`, `TestControlProtocol`, `TestControlServer`, `TestHostSession`, `TestHostRuntime` |
| Prompt and server text | `test_prompt_tokenizer`, `test_prompt_client`, `test_ollama_client`, `TestOutputMatching`, `TestServerOutputContract`, `test_prompt_frames`, `TestWorldReader`, `TestHelpReader` |
| Bootstrap and command publication | `TestBootstrapSelection`, `TestBootstrapServerReplies`, `TestBootstrapExchange`, `TestBootstrapAcceptanceScope`, `TestBootstrapOutcomes`, `TestNpcBootstrap`, `TestSafeRoomBootstrap`, `TestCommandPublication`, `test_command_availability` |
| Play and inventory | `test_gameplay_engine`, `test_knowledge_gameplay`, `test_observation_identity`, `test_item_targeting`, `test_gear_completion`, `TestProvisionControl`, `TestProvisions`, `TestTraining`, `TestWealth` |
| KM mapping, handoff, and recovery | `test_km_evidence_adapter`, `TestEvidenceProjection`, `test_evidence_handoff`, `TestEvidenceReview`, `TestSessionKeepalive`, `TestReadableWorldFrames`, `TestReadableCommandFrames`, `TestReadableAreaFrames`, `test_runtime_persistence` |
| Typed knowledge and inference | `TestSituationKnowledge`, `TestWorldKnowledgeControl`, `test_knowledge_view`, `test_inference_freshness`, `test_level_question` |
| Packaging and imports | `TestCiPackaging`, `test_package_imports` |

The server output contract suite uses a retained local fixture. Installed package checks exercise console and module launchers outside the checkout. See [Output Patterns](OutputPatterns.md) and [Publishing](Publishing.md).

## Opt-in integration tests

**Isolated KM.** Set `SOM_KM_SOURCE` to the companion source checkout and run `python -m unittest tests.test_km_request_integration` explicitly. It needs a working JDK and cached Clojure dependencies. `SOM_KM_JAVA` can select the Java executable. The test uses a local JVM to evaluate retained situations, including freshness, mapping, typed queries, and recovery resets. See [Inference Requests](InferenceRequests.md).

**Live game and services.** Run these modules explicitly when the target deployment is available. They log on the lowest-level character in the `SpringsOfMUD` saved profile, send real game commands, and attempt to quit on cleanup. They skip when their endpoint probes fail.

| Module | Coverage |
| --- | --- |
| `tests.test_live_logon` | Auth and telnet logon through a playing prompt. |
| `tests.test_live_working_memory` | Live mobile, player, and room observations. The player case also needs the Agents service. |
| `tests.test_live_command_bootstrap` | Full command enrichment and the separate `TestLiveCommandBootstrap.test_live_help_categories` case. Requires the Prompts and model services. Writes prompt and response review JSON under `tests/output`. |

Unfiltered `unittest discover` can select live tests. Use the CI runner for routine checks.
