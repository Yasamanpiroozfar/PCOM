"""PURL-free GHSA count inference with training-derived Poisson saturation.

Command-line interface (repository root):
    python prediction/predict_hw6_softcap.py input.csv output.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

try:
    from . import predict_hw6 as source
except ImportError:
    import predict_hw6 as source

DEFAULT_MODEL = source.ROOT / 'prediction/model_hw6_softcap_candidate.json'


def model_counts(feature_values, model):
    if model.get('feature_names') != list(source.old.FEATURES):
        raise ValueError('Original 15-feature Poisson model required')
    if model.get('severities') != list(source.old.SEVERITIES):
        raise ValueError('Unexpected target severity order')
    post = model.get('postprocess', {})
    if post.get('method') != 'soft_tanh_train_max':
        raise ValueError('Expected soft_tanh_train_max postprocessor')
    caps = post.get('caps')
    if not isinstance(caps, list) or len(caps) != 5 or not all(isinstance(c,(int,float)) and math.isfinite(c) and c>=0 for c in caps):
        raise ValueError('Invalid training-derived caps')
    means, medians, scales = model['means'], model['medians'], model['scales']
    if not all(len(a) == len(feature_values) for a in (means, medians, scales)):
        raise ValueError('Invalid preprocessing dimensions')
    z = [1.0]
    for v, med, mean, scale in zip(feature_values, medians, means, scales):
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError('Invalid feature scale')
        x = (float(med) if v is None else float(v))
        t = (x-float(mean))/float(scale)
        if not math.isfinite(t):
            raise ValueError('Invalid transformed feature')
        z.append(t)
    weights = model.get('weights', [])
    if len(weights) != 5:
        raise ValueError('Wrong number of Poisson components')
    counts = []
    for k, (w, cap) in enumerate(zip(weights, caps)):
        if w is None or cap == 0:
            counts.append(0.0)
            continue
        if len(w) != len(z):
            raise ValueError(f'Invalid coefficients at severity {k}')
        log_mu = sum(float(a)*float(b) for a,b in zip(w,z))
        if not math.isfinite(log_mu):
            raise ValueError('Non-finite Poisson linear predictor')
        # In saturation, tanh(exp(log_mu)/cap) == 1 to float precision.
        if log_mu > math.log(cap) + 22:
            result = cap
        elif log_mu < -745:
            result = 0.0
        else:
            result = cap * math.tanh(math.exp(log_mu)/cap)
        counts.append(float(result))
    return counts


def predict_rows(rows, model_path=DEFAULT_MODEL):
    model = json.loads(Path(model_path).read_text(encoding='utf-8'))
    row, _version, _ = source.choose_row(rows)
    # Hide PURL/major version *even when a diagnostic input happens to include it*.
    x = source.make_features(row, None, model)
    counts = model_counts(x, model)
    if len(counts) != 5 or not all(math.isfinite(v) and v>=0 for v in counts):
        raise ValueError('Invalid predictions')
    return dict(zip(source.old.TARGETS, counts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--model', type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    rows = source.rows_from_csv(args.input.read_text(encoding='utf-8-sig'))
    result = predict_rows(rows, args.model)
    with args.output.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(source.old.TARGETS))
        writer.writeheader()
        writer.writerow(result)
    print('SAVED:', args.output)
    print('OUTPUT:', result)


if __name__ == '__main__':
    main()
