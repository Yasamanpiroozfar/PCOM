"""Train historical PCOM candidates without replacing the existing predictor.
Evaluate on the original package-disjoint validation/test sets. Only historical
labels completed before the earliest evaluation origin may enter training.
"""
import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from datetime import timedelta
from pathlib import Path

import numpy as np
from sklearn.linear_model import PoissonRegressor

from predict import (HERE, FEATURES, SEVERITIES, TARGETS, expected_counts,
                     features, number, package_version, read_packages, timestamp)
from train import split_packages


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def moment(value):
    dt = timestamp(value)
    if dt.tzinfo is None:
        raise ValueError('Timestamp must include timezone')
    return dt


def load_history(path):
    manifest = json.loads((path.parent / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('dataset_sha256') != sha(path):
        raise ValueError('Historical CSV does not match manifest SHA-256')
    rows, seen = [], set()
    with path.open(newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        required = {'package', 'purl', 'forecast_origin', 'window_start',
                    'window_end', 'outcome_end', *FEATURES, *TARGETS}
        if not required <= set(reader.fieldnames or []):
            raise ValueError('Historical CSV lacks required columns')
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError('Malformed historical CSV row')
            name, _ = package_version(row['purl'])
            t, end = moment(row['forecast_origin']), moment(row['outcome_end'])
            start, cutoff = moment(row['window_start']), moment(row['window_end'])
            if name != row['package'] or not start <= t < cutoff or end != t + timedelta(days=90):
                raise ValueError('Inconsistent package or window: ' + row['purl'])
            key = (name, t)
            if key in seen:
                raise ValueError('Duplicate package/forecast origin: ' + str(key))
            seen.add(key)
            x = []
            for feature in FEATURES:
                s = row[feature].strip()
                v = None if s.lower() in ('', 'null') else float(s)
                if v is not None and (not math.isfinite(v) or v < 0):
                    raise ValueError('Invalid feature: ' + feature)
                x.append(v)
            y = [number(row, target, True) for target in TARGETS]
            rows.append((name, t, end, x, y))
    if not rows or len(rows) != manifest.get('examples'):
        raise ValueError('Historical row count is empty or differs from manifest')
    for target, total in zip(TARGETS, np.sum([r[4] for r in rows], axis=0)):
        if manifest.get('severity_totals', {}).get(target) != total:
            raise ValueError('Historical target totals do not match manifest: ' + target)
    by_package = {}
    for name, t, end, _, _ in sorted(rows, key=lambda r: (r[0], r[1])):
        if name in by_package and t < by_package[name]:
            raise ValueError('Overlapping historical outcome windows: ' + name)
        by_package[name] = end
    return rows, manifest


def original_splits(path):
    original = read_packages(path)
    rows = [(name, features(row, version), [number(row, t, True) for t in TARGETS])
            for name, (version, row) in original.items()]
    parts = split_packages(rows)
    if not all(parts):
        raise ValueError('Not enough original packages for three splits')
    origins = {name: moment(row['published_at']) for name, (_, row) in original.items()}
    return parts, origins


def metrics(y, pred):
    err = pred - y
    def score(a):
        return {'mae': float(np.abs(a).mean()), 'rmse': float(np.sqrt((a*a).mean()))}
    return {'four': score(err[:, :4]), 'five': score(err),
            'per_severity': {s: score(err[:, i]) for i, s in enumerate(SEVERITIES)}}


def predict_rows(rows, model):
    p = np.array([expected_counts(x, model) for x in rows], dtype=float)
    if not np.isfinite(p).all():
        raise ValueError('Nonfinite prediction')
    return p


def evaluate(part, model):
    y = np.asarray([r[2] for r in part], dtype=float)
    p = predict_rows([r[1] for r in part], model)
    return {'raw': metrics(y, p), 'integer': metrics(y, np.floor(p + .5))}


def fit_candidates(rows):
    x = np.asarray([r[3] for r in rows], dtype=float)
    y = np.asarray([r[4] for r in rows], dtype=float)
    med = np.array([np.median(c[np.isfinite(c)]) if np.isfinite(c).any() else 0. for c in x.T])
    x = np.where(np.isnan(x), med, x)
    means, scales = x.mean(0), x.std(0)
    scales[scales == 0] = 1.
    z = (x - means) / scales
    base = {'feature_names': list(FEATURES), 'severities': list(SEVERITIES),
            'medians': med.tolist(), 'means': means.tolist(), 'scales': scales.tolist()}
    yield 'zero', {**base, 'alpha': None, 'weights': [None] * 5}
    yield 'historical_mean', {**base, 'alpha': None, 'weights': [
        [math.log(float(v)), *([0.] * len(FEATURES))] if v > 0 else None for v in y.mean(0)]}
    for alpha in (.01, .1, 1., 10.):
        weights = []
        for col in y.T:
            if not col.any():
                weights.append(None)
            else:
                m = PoissonRegressor(alpha=alpha, max_iter=5000, tol=1e-9).fit(z, col)
                weights.append([float(m.intercept_), *m.coef_.tolist()])
        yield f'historical_poisson_{alpha:g}', {**base, 'alpha': alpha, 'weights': weights}


def select_candidate(candidates, validation):
    """Rank candidates on unrounded five-severity validation predictions."""
    return min(candidates, key=lambda item: (
        validation[item[0]]['raw']['five']['rmse'],
        validation[item[0]]['raw']['five']['mae']))


def run(history, original, original_model, output_model, output_report):
    paths = [p.resolve() for p in (history, original, original_model, output_model, output_report)]
    if len(set(paths)) != len(paths) or any(p in (HERE/'model.json', HERE/'evaluation.json')
                                          for p in paths[3:]):
        raise ValueError('Output must not replace original data/model/report')
    if output_model.exists() or output_report.exists():
        raise FileExistsError('Historical output already exists; use new output names')
    old_sha = sha(original_model)
    rows, manifest = load_history(history)
    (train, val, test), origins = original_splits(original)
    train_names = {r[0] for r in train}
    val_names, test_names = {r[0] for r in val}, {r[0] for r in test}
    assert not (train_names & val_names or train_names & test_names or val_names & test_names)
    cutoff = min(origins[n] for n in val_names | test_names)
    eligible = [r for r in rows if r[0] in train_names and r[2] <= cutoff]
    if not eligible:
        raise ValueError('No historical training examples pass package/time cutoff')
    # Existing model is a retrospective reference, not a temporally clean candidate.
    old = json.loads(original_model.read_text(encoding='utf-8'))
    candidates = list(fit_candidates(eligible))
    validation = {name: evaluate(val, model) for name, model in candidates}
    # The submission form requests five float values. RMSE is a provisional
    # loss, not a verified competition scoring rule. Select on validation only.
    selected, model = select_candidate(candidates, validation)
    counts = Counter(r[0] for r in eligible)
    report = {'history_sha256': sha(history), 'original_sha256': sha(original),
              'original_model_sha256': old_sha, 'historical_examples_total': len(rows),
              'training_examples': len(eligible), 'training_packages': len(counts),
              'excluded_nontraining_packages': sum(r[0] not in train_names for r in rows),
              'excluded_unfinished_at_cutoff': sum(r[0] in train_names and r[2] > cutoff for r in rows),
              'training_target_totals': dict(zip(TARGETS, np.sum([r[4] for r in eligible], axis=0).astype(int).tolist())),
              'history_missing_download_features': manifest.get('examples_with_missing_download_features'),
              'history_failures': manifest.get('source_failures_or_unavailable_windows'),
              'label_cutoff': cutoff.isoformat(),
              'split_packages': {'original_train': len(train), 'validation': len(val), 'test': len(test)},
              'validation_positive_packages': sum(any(r[2]) for r in val),
              'test_positive_packages': sum(any(r[2]) for r in test),
              'validation': validation, 'selected': selected,
              'selection_criterion': 'validation raw five-severity RMSE, then raw five-severity MAE',
              'selected_test': evaluate(test, model),
              'zero_test': evaluate(test, candidates[0][1]),
              'original_reference': {'validation': evaluate(val, old), 'test': evaluate(test, old)},
              'limitations': ['Original validation and test have already been inspected; neither is a fresh holdout.',
                 'Original model is a retrospective reference, not necessarily trained before the evaluation cutoff.',
                 'Historical features use rolling quarterly cutoffs; official evaluation uses a fixed calendar window.',
                 'Historical cohort and npm metadata are retrospective. Missing features are imputed from training only.',
                 'Selection uses unrounded five-severity RMSE with MAE tie-break; official competition metric not verified.',
                 'No new independent package cohort is used. Unknown is zero if absent from historical training.']}
    # Exclusive creation, with no writes to the original artifacts or data.
    for path, obj in ((output_model, model), (output_report, report)):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf-8') as f:
            json.dump(obj, f, indent=2, allow_nan=False)
            f.write('\n')
    print(json.dumps(report, indent=2, allow_nan=False))
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('history', type=Path)
    p.add_argument('--original', type=Path, default=HERE.parent/'datasets/training/data/corrected/training-records.csv')
    p.add_argument('--original-model', type=Path, default=HERE/'model.json')
    p.add_argument('--model', type=Path, default=HERE/'model_historical.json')
    p.add_argument('--report', type=Path, default=HERE/'evaluation_historical.json')
    a = p.parse_args()
    run(a.history, a.original, a.original_model, a.model, a.report)


if __name__ == '__main__':
    main()
