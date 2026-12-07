"""Verify the selected HW8 deployment model and its training provenance."""

import hashlib
import json
import unittest

from pathlib import Path

import pandas as pd

from prediction.predict_hw8 import MODEL, predict_rows
from prediction.predict_hw6 import rows_from_csv
from hw8_api.main import run_model


ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "history/hw8_version_aware"
SELECTED = ROOT / "prediction/model_hw8_hurdle_candidate.json"


class HW8DeploymentModelTests(unittest.TestCase):

    def test_selected_model_identity(self):
        self.assertEqual(MODEL.resolve(), SELECTED.resolve())

        self.assertEqual(
            hashlib.sha256(SELECTED.read_bytes()).hexdigest(),
            "fd61d732dfd4110175b0581fc841fd553b580ab4e5b93d0bf1c0362942db5c22"
        )

    def test_selected_training_dataset(self):
        model = json.loads(SELECTED.read_text(encoding="utf-8"))

        manifest = json.loads(
            (HISTORY / "manifest.json").read_text(
                encoding="utf-8-sig"
            )
        )

        digest = hashlib.sha256(
            (HISTORY / "historical_examples.csv").read_bytes()
        ).hexdigest()

        evaluation = json.loads(
            (ROOT / "prediction/evaluation_hw8_final.json")
            .read_text(encoding="utf-8")
        )

        self.assertEqual(digest, manifest["dataset_sha256"])
        self.assertEqual(digest, model["training_dataset_sha256"])
        self.assertEqual(digest, evaluation["aligned_sha256"])

        self.assertEqual(model["regularization_C"], 0.1)
        self.assertEqual(model["training_examples"], 3604)
        self.assertEqual(model["positive_examples"], 68)

    def test_api_uses_selected_model(self):
        text = (
            ROOT / "prediction/example_input.csv"
        ).read_text(encoding="utf-8-sig")

        rows = rows_from_csv(text)

        expected = predict_rows(rows, SELECTED)

        actual = run_model(
            pd.DataFrame(rows)
        ).iloc[0].to_dict()

        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
