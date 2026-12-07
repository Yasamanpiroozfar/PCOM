"""Unit tests for historical advisory version matching."""

import unittest

from PCOM_HW8_target_audit import match_range, match_advisory


class VersionMatchingTests(unittest.TestCase):

    def test_introduced_boundary_included(self):
        entry = {
            "type": "SEMVER",
            "events": [
                {"introduced": "2.0.0"},
                {"fixed": "3.0.0"}
            ]
        }

        self.assertTrue(match_range(entry, ["2.0.0"]))

    def test_fixed_boundary_excluded(self):
        entry = {
            "type": "SEMVER",
            "events": [
                {"introduced": "2.0.0"},
                {"fixed": "3.0.0"}
            ]
        }

        self.assertFalse(match_range(entry, ["3.0.0"]))

    def test_last_affected_boundary_included(self):
        entry = {
            "type": "ECOSYSTEM",
            "events": [
                {"introduced": "0"},
                {"last_affected": "3.21.4"}
            ]
        }

        self.assertTrue(match_range(entry, ["3.21.4"]))
        self.assertFalse(match_range(entry, ["3.21.5"]))

    def test_numeric_version_order(self):
        entry = {
            "type": "SEMVER",
            "events": [
                {"introduced": "2.9.0"},
                {"fixed": "2.10.0"}
            ]
        }

        self.assertTrue(match_range(entry, ["2.9.9"]))
        self.assertFalse(match_range(entry, ["2.10.0"]))

    def test_open_ended_range(self):
        entry = {
            "type": "SEMVER",
            "events": [
                {"introduced": "2.0.0"}
            ]
        }

        self.assertTrue(match_range(entry, ["3.0.0"]))
        self.assertFalse(match_range(entry, ["1.9.0"]))

    def test_unsupported_range_remains_unknown(self):
        entry = {
            "type": "GIT",
            "events": [{"introduced": "0"}]
        }

        self.assertIsNone(match_range(entry, ["2.0.0"]))

    def test_multiple_intervals_remain_unknown(self):
        entry = {
            "type": "SEMVER",
            "events": [
                {"introduced": "1.0.0"},
                {"fixed": "1.1.0"},
                {"introduced": "2.0.0"},
                {"fixed": "2.1.0"}
            ]
        }

        self.assertIsNone(match_range(entry, ["2.0.0"]))

    def test_explicit_affected_versions(self):
        document = {
            "affected": [{
                "package": {
                    "ecosystem": "npm",
                    "name": "example"
                },
                "versions": ["2.0.0", "2.1.0"]
            }]
        }

        self.assertEqual(
            match_advisory(document, "example", ["2.1.0"]),
            "MATCH"
        )

        self.assertEqual(
            match_advisory(document, "example", ["3.0.0"]),
            "NO_MATCH"
        )

    def test_any_eligible_version_matches(self):
        document = {
            "affected": [{
                "package": {
                    "ecosystem": "npm",
                    "name": "example"
                },
                "ranges": [{
                    "type": "SEMVER",
                    "events": [
                        {"introduced": "1.0.0"},
                        {"fixed": "2.0.0"}
                    ]
                }]
            }]
        }

        self.assertEqual(
            match_advisory(
                document,
                "example",
                ["1.5.0", "2.0.0", "3.0.0"]
            ),
            "MATCH"
        )

    def test_different_package_remains_unknown(self):
        document = {
            "affected": [{
                "package": {
                    "ecosystem": "npm",
                    "name": "other"
                },
                "versions": ["2.0.0"]
            }]
        }

        self.assertEqual(
            match_advisory(document, "example", ["2.0.0"]),
            "UNKNOWN"
        )


if __name__ == "__main__":
    unittest.main()
