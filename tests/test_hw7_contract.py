"""PCOM HW7 local contract checks; run after generating the model.

    python -m unittest discover -s tests -p test_hw7_contract.py -v

Needs the HW7 model artifact, existing example CSV, and HTTP test dependencies.
"""
from __future__ import annotations

import csv
import io
import math
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from prediction.predict import TARGETS
from prediction.predict_hw6 import choose_row, rows_from_csv
from prediction.predict_hw7 import MODEL, predict_rows
import hw7_api.main as api

ROOT = Path(__file__).resolve().parents[1]


class HW7ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not MODEL.is_file():
            raise AssertionError('First run: python PCOM_HW7_train.py')
        example = ROOT / 'prediction' / 'example_input.csv'
        if not example.is_file():
            raise AssertionError('Missing original prediction/example_input.csv')
        cls.input_text = example.read_text(encoding='utf-8-sig')
        cls.rows = rows_from_csv(cls.input_text)

    def test_five_finite_nonnegative_floats(self):
        output = predict_rows(self.rows)
        self.assertEqual(tuple(output), TARGETS)
        self.assertTrue(all(type(v) is float and math.isfinite(v) and v >= 0 for v in output.values()))

    def test_purl_free_input(self):
        rows = [{k: v for k, v in r.items() if k != 'purl'} for r in self.rows]
        self.assertEqual(tuple(predict_rows(rows)), TARGETS)

    def test_do_not_require_future_targets(self):
        rows = [{k: v for k, v in r.items() if not k.startswith('target_')} for r in self.rows]
        self.assertEqual(tuple(predict_rows(rows)), TARGETS)

    def test_reject_future_release(self):
        rows = [dict(r) for r in self.rows]
        rows[0]['published_at'] = '2026-07-01T00:00:00.000Z'
        with self.assertRaisesRegex(ValueError, 'cutoff'):
            predict_rows(rows)

    def test_selection_prefers_highest_semver(self):
        if 'purl' not in self.rows[0]:
            self.skipTest('Example input is anonymous')
        row = self.rows[0]
        older_semver = dict(row, purl='pkg:npm/axios@1.1.0',
                            published_at='2026-06-30T12:00:00.000Z')
        newer_semver = dict(row, purl='pkg:npm/axios@2.1.0',
                            published_at='2026-06-20T12:00:00.000Z')
        selected, version, has_purl = choose_row([older_semver, newer_semver])
        self.assertTrue(has_purl)
        self.assertIs(selected, newer_semver)
        self.assertEqual(version, (2, 1, 0))

    def test_api_download_predict_upload(self):
        class Reply:
            def __init__(self, body):
                self.text = body
                self.status_code = 200
            def raise_for_status(self):
                pass

        uploaded = {}
        def fake_get(url, timeout):
            self.assertEqual(url, 'http://mock.invalid/download')
            return Reply(self.input_text)
        def fake_post(url, files, timeout):
            self.assertEqual(url, 'http://mock.invalid/upload')
            uploaded['csv'] = files['predictions'][1]
            return Reply('{}')
        with patch.object(api.requests, 'get', side_effect=fake_get), \
             patch.object(api.requests, 'post', side_effect=fake_post):
            with TestClient(api.app) as client:
                self.assertEqual(client.get('/health').json(), {'health': 'up'})
                self.assertEqual(client.get('/healthy').json(), {'health': 'up'})
                res = client.post('/predict', json={
                    'testdata_download_endpoint': 'http://mock.invalid/download',
                    'prediction_upload_endpoint': 'http://mock.invalid/upload'})
                self.assertEqual(res.status_code, 200)
                self.assertEqual(res.json(), {'status': 'prediction started'})
        rows = list(csv.DictReader(io.StringIO(uploaded['csv'])))
        self.assertEqual(len(rows), 1)
        self.assertEqual(tuple(rows[0]), TARGETS)
        for key in TARGETS:
            self.assertTrue(math.isfinite(float(rows[0][key])))
            self.assertGreaterEqual(float(rows[0][key]), 0)


if __name__ == '__main__':
    unittest.main()
