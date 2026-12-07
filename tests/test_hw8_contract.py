"""Contract tests for the HW8 prediction service."""

import csv
import io
import math
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient

from prediction.predict_hw8 import predict_rows, MODEL
from prediction.predict_hw6 import rows_from_csv
from prediction.predict import TARGETS
from hw8_api.main import app


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "prediction/example_input.csv"


class HW8ContractTests(unittest.TestCase):

    def setUp(self):
        self.text = INPUT.read_text(encoding="utf-8-sig")
        self.rows = rows_from_csv(self.text)

    def validate_prediction(self, result):
        self.assertEqual(list(result), list(TARGETS))

        for value in result.values():
            self.assertIsInstance(value, float)
            self.assertTrue(math.isfinite(value))
            self.assertGreaterEqual(value, 0.0)

    def test_model_exists(self):
        self.assertTrue(MODEL.is_file())

    def test_prediction_contract(self):
        result = predict_rows(self.rows)
        self.validate_prediction(result)

    def test_anonymous_input(self):
        rows = [
            {
                k: v for k, v in row.items()
                if k != "purl" and k not in TARGETS
            }
            for row in self.rows
        ]

        self.validate_prediction(predict_rows(rows))

    def test_target_columns_ignored(self):
        baseline = predict_rows(self.rows)

        modified = [
            {
                **row,
                **{target: "999999" for target in TARGETS}
            }
            for row in self.rows
        ]

        self.assertEqual(
            baseline,
            predict_rows(modified)
        )

    def test_deterministic_prediction(self):
        self.assertEqual(
            predict_rows(self.rows),
            predict_rows(self.rows)
        )

    def test_post_cutoff_release_rejected(self):
        rows = [dict(row) for row in self.rows]

        rows[0]["published_at"] = "2026-07-01T00:00:00Z"

        with self.assertRaises(ValueError):
            predict_rows(rows)

    def test_empty_input_rejected(self):
        with self.assertRaises(ValueError):
            predict_rows([])

    def test_health_endpoints(self):
        with TestClient(app) as client:
            for endpoint in ("/health", "/healthy"):
                response = client.get(endpoint)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json(),
                    {"health": "up"}
                )

    @patch("hw8_api.main.requests.post")
    @patch("hw8_api.main.requests.get")
    def test_prediction_protocol(self, get, post):
        get.return_value = Mock(
            text=self.text,
            status_code=200
        )

        post.return_value = Mock(status_code=200)

        with TestClient(app) as client:
            response = client.post(
                "/predict",
                json={
                    "testdata_download_endpoint":
                        "https://example.com/input.csv",
                    "prediction_upload_endpoint":
                        "https://example.com/upload"
                }
            )

        self.assertEqual(response.status_code, 200)

        get.assert_called_once()
        post.assert_called_once()

        upload_url = post.call_args.args[0]

        self.assertEqual(
            upload_url,
            "https://example.com/upload"
        )

        files = post.call_args.kwargs["files"]
        filename, payload, content_type = files["predictions"]

        self.assertEqual(filename, "prediction.csv")
        self.assertEqual(content_type, "text/csv")

        records = list(csv.DictReader(io.StringIO(payload)))

        self.assertEqual(len(records), 1)

        result = {
            k: float(v) for k, v in records[0].items()
        }

        self.validate_prediction(result)

        expected = predict_rows(self.rows)

        for key in TARGETS:
            self.assertAlmostEqual(
                result[key], expected[key], places=12
            )


if __name__ == "__main__":
    unittest.main()
