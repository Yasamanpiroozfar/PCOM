"""Competition-compatible prediction for one npm package.

The official competition input deliberately omits PURL and future targets.
As its rows contain no stable version identifier, the most recently published
row is the only reproducible observable proxy for the highest SemVer. This
limitation is documented rather than silently inventing a version.

Usage from the repository root:
    python prediction/predict_hw6.py input.csv output.csv
    python prediction/predict_hw6.py input.csv output.csv --model prediction/model_hw6.json
"""
import argparse
import csv
import json
import math
import os
from pathlib import Path

try:
    from . import predict as old
except ImportError:  # Running as: python prediction/predict_hw6.py
    import predict as old

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = ROOT / 'prediction' / 'model.json'
MODEL_FEATURES = tuple(f for f in old.FEATURES if f != 'log_version_major')


def rows_from_csv(text):
    """Parse an input CSV as strings to avoid float/NaN type coercion."""
    import io
    reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    if not reader.fieldnames:
        raise ValueError('Input CSV is missing its header')
    if len(reader.fieldnames) != len(set(reader.fieldnames)):
        raise ValueError('Duplicate input CSV headers')
    records = list(reader)
    if not records:
        raise ValueError('Input CSV contains no package versions')
    if any(None in row or any(v is None for v in row.values()) for row in records):
        raise ValueError('Malformed CSV record or inconsistent column count')
    return records


def choose_row(rows):
    """Select forecast row using only observable input fields.

    For legacy PURL-containing inputs, preserve highest SemVer selection.
    For official anonymous inputs, select maximal published_at timestamp.
    """
    if not rows:
        raise ValueError('No version records')
    if 'purl' in rows[0]:
        versions = {}
        seen = set()
        for row in rows:
            purl = row['purl']
            if purl in seen:
                raise ValueError('Duplicate PURL: ' + purl)
            seen.add(purl)
            package, version = old.package_version(purl)
            if package not in versions or version > versions[package][0]:
                versions[package] = (version, row)
        if len(versions) != 1:
            raise ValueError('Prediction input must contain exactly one package')
        version, row = next(iter(versions.values()))
        return row, version, True

    # PURL / semantic version is intentionally absent in competition inputs.
    # Equal publication times are resolved by input order, deterministically.
    if any('published_at' not in row or not row['published_at'] for row in rows):
        raise ValueError('published_at is required in every anonymous record')
    row = max(rows, key=lambda r: old.timestamp(r['published_at']))
    return row, None, False


def make_features(row, version, model):
    observed = old.features(row, version if version is not None else (0, 0, 0))
    if version is None:
        observed[old.FEATURES.index('log_version_major')] = None
    names = model.get('feature_names')
    if names == list(MODEL_FEATURES):
        return [v for name, v in zip(old.FEATURES, observed)
                if name != 'log_version_major']
    if names == list(old.FEATURES):
        return observed
    raise ValueError('Model feature schema is neither original nor PURL-free')


def expected_counts_model(x, model):
    names = model['feature_names']
    if len(x) != len(names) or model.get('severities') != list(old.SEVERITIES):
        raise ValueError('Model and input schema do not match')
    if not (len(model['weights']) == len(old.SEVERITIES) == 5):
        raise ValueError('Model does not have exactly five target estimators')
    z = [1.0] + [((median if value is None else value) - mu) / sd
                 for value, median, mu, sd in zip(x, model['medians'],
                                                  model['means'], model['scales'])]
    if len(z) != len(x) + 1 or not all(math.isfinite(float(v)) for v in z):
        raise ValueError('Nonfinite model features')
    predictions = []
    for w in model['weights']:
        if w is None:
            predictions.append(0.0)
            continue
        if len(w) != len(z):
            raise ValueError('Model coefficient shape mismatch')
        value = math.exp(sum(a * b for a, b in zip(w, z)))
        if not math.isfinite(value) or value < 0:
            raise ValueError('Prediction is nonfinite or negative')
        predictions.append(float(value))
    return predictions


def model_file(path=None):
    # Set PCOM_MODEL_PATH explicitly when deploying a newly validated model.
    return Path(path or os.environ.get('PCOM_MODEL_PATH') or DEFAULT_MODEL)


def predict_rows(rows, model_path=None):
    row, version, _ = choose_row(rows)
    model = json.loads(model_file(model_path).read_text(encoding='utf-8'))
    vector = make_features(row, version, model)
    counts = expected_counts_model(vector, model)
    if len(counts) != len(old.TARGETS):
        raise ValueError('Predictions do not match the five target columns')
    return dict(zip(old.TARGETS, counts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--model', type=Path, default=None)
    args = parser.parse_args()
    rows = rows_from_csv(args.input.read_text(encoding='utf-8-sig'))
    result = predict_rows(rows, args.model)
    with args.output.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(old.TARGETS))
        writer.writeheader()
        writer.writerow(result)
    print('Prediction written:', args.output)
    print('Targets:', ', '.join(f'{k}={v:.8g}' for k, v in result.items()))


if __name__ == '__main__':
    main()
