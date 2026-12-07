"""Integrity checks for the final HW8 training artifacts."""

import hashlib
import json
import unittest

from datetime import datetime, timezone
from pathlib import Path

from prediction.predict_hw8 import expected_counts
from prediction.predict_hw6 import MODEL_FEATURES


ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "history/hw8_final"
RECOVERY = ROOT / "history/hw8_final_recovered"
PREDICTION = ROOT / "prediction"

CUTOFF = datetime(2026, 7, 1, tzinfo=timezone.utc)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


class HW8ModelIntegrityTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.manifest = read_json(HISTORY / "manifest.json")
        cls.recovery = read_json(RECOVERY / "manifest.json")
        cls.model = read_json(PREDICTION / "model_hw8_final.json")
        cls.evaluation = read_json(
            PREDICTION / "evaluation_hw8_final.json"
        )

    def test_final_dataset_checksum(self):
        self.assertEqual(
            sha256(HISTORY / "historical_examples.csv"),
            self.manifest["dataset_sha256"]
        )

    def test_recovery_source_chain(self):
        self.assertEqual(
            sha256(RECOVERY / "historical_examples.csv"),
            self.recovery["dataset_sha256"]
        )

        self.assertEqual(
            self.recovery["dataset_sha256"],
            self.manifest["input_dataset_sha256"]
        )

        self.assertEqual(
            sha256(
                ROOT / "history/hw7_partial_recovered/"
                "historical_examples.csv"
            ),
            self.recovery["input_dataset_sha256"]
        )

    def test_recovery_integrity(self):
        self.assertEqual(self.recovery["examples"], 3604)

        self.assertEqual(
            self.recovery["recovered_examples"]
            + self.recovery["remaining_missing"],
            2528
        )

        self.assertTrue(
            self.recovery["target_labels_unchanged"]
        )

        self.assertTrue(
            self.recovery["non_download_fields_unchanged"]
        )

    def test_advisory_evidence_checksums(self):
        self.assertEqual(
            sha256(ROOT / "history/expanded/evidence.json"),
            self.manifest["original_evidence_sha256"]
        )

        self.assertEqual(
            sha256(HISTORY / "evidence.json"),
            self.manifest["corrected_evidence_sha256"]
        )

        self.assertEqual(
            sha256(PREDICTION / "hw8_target_audit.json"),
            self.manifest["audit_sha256"]
        )

    def test_target_alignment(self):
        self.assertEqual(self.manifest["examples"], 3604)
        self.assertEqual(self.manifest["removed_advisories"], 8)
        self.assertEqual(self.manifest["changed_rows"], 7)
        self.assertEqual(self.manifest["positive_examples_after"], 68)

        self.assertEqual(
            sum(self.manifest["severity_totals_after"].values()),
            129
        )

        self.assertTrue(self.manifest["features_unchanged"])
        self.assertTrue(self.manifest["input_dataset_unchanged"])

    def test_model_dataset_binding(self):
        self.assertEqual(
            self.model["training_dataset_sha256"],
            self.manifest["dataset_sha256"]
        )

        self.assertEqual(self.model["training_examples"], 3604)
        self.assertEqual(self.model["training_packages"], 630)
        self.assertEqual(self.model["positive_examples"], 68)

    def test_model_schema_and_cutoff(self):
        self.assertEqual(
            self.model["feature_names"],
            list(MODEL_FEATURES)
        )

        self.assertEqual(
            self.model["severities"],
            ["low", "moderate", "high", "critical", "unknown"]
        )

        self.assertEqual(len(self.model["estimators"]), 5)

        self.assertLessEqual(
            datetime.fromisoformat(
                self.model["latest_training_outcome_end"]
            ),
            CUTOFF
        )

    def test_evaluation_dataset_binding(self):
        self.assertEqual(
            self.evaluation["recovered_sha256"],
            self.manifest["dataset_sha256"]
        )

        self.assertEqual(
            self.evaluation["evaluation_samples"], 2504
        )

        self.assertEqual(
            self.evaluation["unique_samples"], 2504
        )

        self.assertEqual(
            self.evaluation["positive_samples"], 56
        )

        self.assertEqual(len(self.evaluation["folds"]), 30)

    def test_missing_features_remain_predictable(self):
        result = expected_counts(
            [None] * len(MODEL_FEATURES),
            self.model
        )

        self.assertEqual(len(result), 5)
        self.assertTrue(all(v >= 0 for v in result))

    def test_unobserved_unknown_severity(self):
        self.assertEqual(
            self.model["estimators"][4]["mode"],
            "zero"
        )


if __name__ == "__main__":
    unittest.main()
