"""Fail on any test membership drift, including skips."""

import unittest
from collections import Counter
from pathlib import Path

EXPECTED = {
    "test_rules.Rules": "disagreement full_domain authority",
    "test_proof.Proof": "search premises weak_examples",
    "test_surfaces.Formats": "persisted guards",
    "test_repair.Delivery": "entry_points kept_and_unknown intervening_edit judge",
    "test_limits.Limits": "partial replacement",
    "test_recovery.Recovery": "interrupted maintenance expiry archive receipt exclusions historical",
}


def run() -> None:
    """Check discovery against the explicit roster and then execute once."""
    tests = unittest.defaultTestLoader.discover(str(Path(__file__).parent))

    def ids(group):
        for item in group:
            if isinstance(item, unittest.TestSuite):
                yield from ids(item)
            else:
                yield item.id()

    expected = Counter(f"{group}.test_{case}" for group, cases in EXPECTED.items()
                       for case in cases.split())
    found = Counter(ids(tests))
    if not found or expected != found:
        print("expected", expected, "discovered", found)
        unittest.TextTestRunner(verbosity=2).run(
            unittest.TestSuite(t for t in tests if "_FailedTest" in str(t))
        )
        raise RuntimeError("case membership")
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    if (not result.wasSuccessful() or result.skipped or result.expectedFailures
            or result.testsRun != len(expected)):
        raise SystemExit("incomplete execution")
    print("MEMBERS", *sorted(found))


if __name__ == "__main__":
    run()
