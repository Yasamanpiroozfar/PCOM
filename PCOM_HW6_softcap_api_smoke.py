"""Offline HTTP contract and 10s inference smoke test for the HW6 softcap API.

Run from repository root: python PCOM_HW6_softcap_api_smoke.py
Makes no external network calls and changes no pre-existing files.
"""
from __future__ import annotations

import csv
import io
import math
import time
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from hw6_api import main_softcap as api
from prediction.predict import TARGETS

ROOT = Path(__file__).resolve().parent
SOURCE_CSV = ROOT / "prediction/example_input.csv"

class StubResponse:
    status_code = 200
    def __init__(self, text=''):
        self.text = text
    def raise_for_status(self):
        return None


def main():
    with SOURCE_CSV.open('r', encoding='utf-8-sig', newline='') as f:
        original = list(csv.DictReader(f))
    assert original, "Empty example input"
    rows = [{k: v for k, v in row.items() if k != 'purl' and not k.startswith('target_')} for row in original]
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    anonymous_csv = buffer.getvalue()
    assert 'purl' not in rows[0] and not any(k.startswith('target_') for k in rows[0])

    t0 = time.perf_counter()
    result = api.run_model(pd.DataFrame(rows))
    elapsed = time.perf_counter() - t0
    assert result.shape == (1, 5), f"Unexpected model output shape: {result.shape}"
    assert list(result.columns) == list(TARGETS), list(result.columns)
    assert all(math.isfinite(float(v)) and float(v) >= 0 for v in result.iloc[0]), "Invalid prediction values"
    print(f"INFERENCE: {elapsed:.4f}s (10s limit), outputs={result.iloc[0].to_dict()}")
    assert elapsed < 10, "Inference exceeds the stated 10-second limit"

    with patch.object(api.requests, 'get', return_value=StubResponse(anonymous_csv)) as get_mock, \
         patch.object(api.requests, 'post', return_value=StubResponse()) as post_mock:
        with TestClient(api.app) as client:
            response = client.get('/health')
            assert response.status_code == 200 and response.json() == {'health':'up'}, response.text
            response = client.post('/predict', json={
                'testdata_download_endpoint': 'https://unit-test.invalid/anonymous.csv',
                'prediction_upload_endpoint': 'https://unit-test.invalid/prediction',
            })
            assert response.status_code == 200, response.text
            assert response.json()['status'] == 'prediction started', response.text

        assert get_mock.call_count == 1, f"Expected one download: {get_mock.call_count}"
        assert post_mock.call_count == 1, f"Expected one upload: {post_mock.call_count}"
        files = post_mock.call_args.kwargs['files']
        assert list(files) == ['predictions'], list(files)
        uploaded = files['predictions'][1]
        rec = list(csv.DictReader(io.StringIO(uploaded)))
        assert len(rec) == 1 and list(rec[0]) == list(TARGETS)
        assert all(math.isfinite(float(x)) and float(x) >= 0 for x in rec[0].values())
        print('PASS: GET /health = 200')
        print('PASS: POST /predict = 200 -> anonymous CSV download -> five-column model output -> multipart predictions upload')
        print('PASS: no external network traffic; HW5 model and running VM untouched')


if __name__ == '__main__':
    main()
