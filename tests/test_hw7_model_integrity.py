"""Basic consistency tests for the deployed HW7 model artifact and its history."""
import csv
import hashlib
import json
import math
import unittest
from datetime import datetime, timezone
from pathlib import Path
from prediction.predict_hw6 import rows_from_csv
from prediction.predict_hw7 import MODEL, predict_rows

ROOT = Path(__file__).resolve().parents[1]
CUTOFF = datetime(2026,7,1,tzinfo=timezone.utc)

class ModelIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = json.loads(MODEL.read_text(encoding='utf-8'))

    def test_training_metadata_and_softcap(self):
        m = self.model
        self.assertEqual(m['as_of_cutoff_utc'], '2026-07-01T00:00:00Z')
        end = datetime.fromisoformat(m['latest_training_outcome_end'])
        self.assertLessEqual(end, CUTOFF)
        self.assertEqual(m['postprocess']['method'], 'soft_tanh_train_max')
        self.assertEqual(m['postprocess']['caps'], [2.,7.,4.,2.,0.])
        self.assertEqual(m['deployment_variant'], 'poisson_alpha_0.1_softcap')
        self.assertEqual(len(m['weights']), 5)
        self.assertEqual(len(m['feature_names']), 14)

    def test_training_history_sha256(self):
        p = ROOT/'history/expanded/historical_examples.csv'
        if not p.exists():
            self.skipTest('Historical training CSV not available in checkout')
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),
                         self.model['training_dataset_sha256'])

    def test_outputs_respect_caps(self):
        rows = rows_from_csv((ROOT/'prediction/example_input.csv').read_text(encoding='utf-8-sig'))
        result = predict_rows(rows)
        self.assertEqual(len(result), 5)
        for actual, cap in zip(result.values(), self.model['postprocess']['caps']):
            self.assertTrue(type(actual) is float and math.isfinite(actual))
            self.assertGreaterEqual(actual, 0.0)
            self.assertLessEqual(actual, cap + 1e-12)

if __name__ == '__main__':
    unittest.main()
