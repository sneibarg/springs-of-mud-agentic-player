import argparse
import os
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_suite(*, no_sockets: bool = False) -> unittest.TestSuite:
    sys.path.insert(0, str(ROOT))
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for path in sorted((ROOT / "tests").glob("*.py")):
        if not path.stem.startswith(("test_", "Test")) or path.stem.startswith("test_live_") or path.stem == "test_km_request_integration":
            continue
        if no_sockets and path.stem == "TestControlServer":
            continue
        tests = loader.loadTestsFromName("tests." + path.stem)
        if no_sockets:
            tests = unittest.TestSuite(test for test in flatten(tests) if not test.id().endswith("test_client_reports_a_missing_listener"))
        suite.addTests(tests)
    if suite.countTestCases() == 0:
        raise ValueError("CI did not discover any unit tests")
    return suite


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def main() -> None:
    import xmlrunner

    parser = argparse.ArgumentParser(description="Run both test naming conventions without live services.")
    parser.add_argument("--no-sockets", action="store_true", help="Omit loopback IPC tests in restricted local sandboxes")
    args = parser.parse_args()
    os.environ.pop("SOM_KM_SOURCE", None)
    reports = ROOT / "build" / "ci" / "test-results"
    reports.mkdir(parents=True, exist_ok=True)
    for report in reports.glob("*.xml"):
        report.unlink()
    result = xmlrunner.XMLTestRunner(output=str(reports), verbosity=1).run(load_suite(no_sockets=args.no_sockets))
    raise SystemExit(not result.wasSuccessful())


if __name__ == "__main__":
    main()
