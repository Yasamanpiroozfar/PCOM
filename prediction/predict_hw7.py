"""HW7 PCOM revised-schema inference with a strict historical model cutoff.

Use from the repository root:
    python prediction/predict_hw7.py input.csv output.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

try:
    from . import predict_hw6 as parsing
except ImportError:
    import predict_hw6 as parsing

MODEL = parsing.ROOT / 'prediction/model_hw7_softcap.json'
CUTOFF = datetime(2026, 7, 1, tzinfo=timezone.utc)


def predict_rows(rows, model_path=MODEL):
    model = json.loads(Path(model_path).read_text(encoding='utf-8'))
    if model.get('as_of_cutoff_utc') != '2026-07-01T00:00:00Z':
        raise ValueError('Model does not certify the HW7 pre-cutoff training policy')
    if datetime.fromisoformat(model['latest_training_outcome_end']) > CUTOFF:
        raise ValueError('Model training used future target labels')
    if model.get('feature_names') != list(parsing.MODEL_FEATURES):
        raise ValueError('Expected the 14 observable, non-version-major features')
    if model.get('severities') != list(parsing.old.SEVERITIES):
        raise ValueError('Severity order differs from PCOM schema')
    # Reject any out-of-period rows; do not silently use post-cutoff releases.
    for r in rows:
        dt = parsing.old.timestamp(r['published_at'])
        if dt.tzinfo is None or dt >= CUTOFF:
            raise ValueError('Input release is at or beyond course cutoff')
    row, version, _ = parsing.choose_row(rows)
    # PURL is used only to select the highest stable SemVer. It is not a key
    # for retrieving outcomes and is not part of our numeric feature vector.
    x = parsing.make_features(row, version, model)
    if len(x) != len(model['feature_names']):
        raise ValueError('Feature length mismatch')
    z = [1.0]
    for v, med, mean, scale in zip(x, model['medians'], model['means'], model['scales']):
        if not (math.isfinite(scale) and scale > 0):
            raise ValueError('Invalid model scaling')
        a = float(med) if v is None else float(v)
        if not math.isfinite(a):
            raise ValueError('Nonfinite input feature')
        z.append((a-mean)/scale)
    caps = model['postprocess']['caps']
    soft = model['postprocess']['method'] == 'soft_tanh_train_max'
    if len(caps) != 5 or len(model['weights']) != 5:
        raise ValueError('Invalid five-severity model')
    out = []
    for i, weights in enumerate(model['weights']):
        if weights is None:
            out.append(0.0); continue
        if len(weights) != len(z):
            raise ValueError('Coefficient dimension mismatch')
        log_mu = sum(float(a)*float(b) for a,b in zip(weights,z))
        if not math.isfinite(log_mu):
            raise ValueError('Nonfinite linear predictor')
        if soft:
            cap = float(caps[i])
            if cap <= 0:
                out.append(0.0); continue
            value = cap if log_mu > math.log(cap)+22 else cap*math.tanh(math.exp(max(log_mu,-745.))/cap)
        else:
            value = math.exp(min(max(log_mu,-745.), 40.))
        if not math.isfinite(value) or value < 0:
            raise ValueError('Invalid predicted count')
        out.append(float(value))
    return dict(zip(parsing.old.TARGETS, out))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--model', type=Path, default=MODEL)
    args = p.parse_args()
    rows = parsing.rows_from_csv(args.input.read_text(encoding='utf-8-sig'))
    predictions = predict_rows(rows, args.model)
    with args.output.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=parsing.old.TARGETS)
        writer.writeheader(); writer.writerow(predictions)
    print('Saved:', args.output)
    print('Prediction:', predictions)


if __name__ == '__main__':
    main()
