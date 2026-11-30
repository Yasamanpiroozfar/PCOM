"""Fit a pre-cutoff PCOM-01 historical Poisson predictor.

This script deliberately excludes any label whose 90-day outcome window extends
past 2026-07-01T00:00:00Z. It never uses Homework 6's potentially post-cutoff
trained model, original later-outcome holdout, or competition feedback as labels.

Run at repository root:
    python PCOM_HW7_train.py

The historical CSV and its manifest must already be present under
history/expanded/. No source retrieval or updates are performed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from sklearn.linear_model import PoissonRegressor

CUTOFF = datetime(2026, 7, 1, tzinfo=timezone.utc)
HORIZON = timedelta(days=90)
TARGETS = tuple(f'target_ghsa_{s}_count_90d' for s in ('low', 'moderate', 'high', 'critical', 'unknown'))
FEATURES_15 = (
    'log_age_days', 'log_version_major', 'log_dependency_count',
    'log_dev_dependency_count', 'log_file_count', 'log_unpacked_size',
    'log_stable_releases', 'log_downloads_per_day', 'download_coverage',
    'log_prior_low', 'log_prior_moderate', 'log_prior_high',
    'log_prior_critical', 'log_prior_unknown', 'log_recent_ghsa',
)
FEATURES = tuple(x for x in FEATURES_15 if x != 'log_version_major')
ROOT = Path(__file__).resolve().parent


def utc(s: str) -> datetime:
    value = datetime.fromisoformat(s.strip().replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError(f'Timestamp lacks timezone: {s}')
    return value.astimezone(timezone.utc)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def load_history(path: Path, cutoff: datetime):
    manifest_path = path.with_name('manifest.json')
    if not path.is_file() or not manifest_path.is_file():
        raise FileNotFoundError('Expected history/expanded/historical_examples.csv and its manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    data_hash = sha256(path)
    if manifest.get('dataset_sha256') != data_hash:
        raise ValueError('Historical data hash does not match its manifest')

    rows, skipped, invalid, seen = [], 0, 0, set()
    all_origins = []
    with path.open('r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        required = {'package', 'purl', 'forecast_origin', 'outcome_end',
                    'window_start', 'window_end', *FEATURES, *TARGETS}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError('Historical CSV lacks fields: ' + ', '.join(sorted(required-set(reader.fieldnames or []))))
        for number, row in enumerate(reader, 2):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f'Malformed CSV at line {number}')
            t, end = utc(row['forecast_origin']), utc(row['outcome_end'])
            window_start, window_end = utc(row['window_start']), utc(row['window_end'])
            if not window_start <= t < window_end or end != t + HORIZON:
                raise ValueError(f'Invalid historical time window at line {number}')
            if not row['package'] or not row['purl'].startswith('pkg:npm/'):
                raise ValueError(f'Invalid package/PURL at line {number}')
            key = (row['package'], t)
            if key in seen:
                raise ValueError(f'Duplicate package/origin: {key}')
            seen.add(key)
            all_origins.append(t)
            # Critical: never even parse future labels into y.
            if not (t < cutoff and end <= cutoff):
                skipped += 1
                continue
            vector = []
            for name in FEATURES:
                v = row[name].strip()
                x = np.nan if v.lower() in ('', 'null') else float(v)
                if not (np.isnan(x) or np.isfinite(x)) or (not np.isnan(x) and x < 0):
                    raise ValueError(f'Invalid {name} at line {number}')
                vector.append(x)
            y = []
            for name in TARGETS:
                v = float(row[name]);
                if not math.isfinite(v) or v < 0 or not v.is_integer():
                    raise ValueError(f'Invalid training target {name} at line {number}')
                y.append(int(v))
            rows.append({'package': row['package'], 'origin': t, 'end': end,
                         'features': vector, 'y': y})
    if len(all_origins) != manifest.get('examples'):
        raise ValueError('Original history row count disagrees with manifest')
    if not rows:
        raise ValueError('No labeled examples completed by course cutoff')
    if not np.asarray([r['y'] for r in rows]).sum():
        raise ValueError('All eligible labels are zero; cannot fit an informative count model')
    # Disallow overlapping outcome windows per package: otherwise validation
    # could implicitly reuse the same future advisory event multiple times.
    last_end = {}
    for r in sorted(rows, key=lambda v: (v['package'], v['origin'])):
        if r['package'] in last_end and r['origin'] < last_end[r['package']]:
            raise ValueError('Overlapping target windows for package: ' + r['package'])
        last_end[r['package']] = r['end']
    return rows, {
        'source_sha256': data_hash, 'total_rows': len(all_origins),
        'eligible_pre_cutoff_rows': len(rows), 'excluded_future_outcomes': skipped,
        'eligible_packages': len(set(r['package'] for r in rows)),
        'positive_rows': sum(any(r['y']) for r in rows),
        'eligible_target_totals': dict(zip(TARGETS, np.sum([r['y'] for r in rows], axis=0).astype(int).tolist())),
        'earliest_eligible_origin': min(r['origin'] for r in rows).isoformat(),
        'latest_eligible_outcome_end': max(r['end'] for r in rows).isoformat(),
        'source_snapshot_timestamps_audited': False,
    }


def stable_hash(s: str) -> int:
    return int.from_bytes(hashlib.sha256(s.encode('utf-8')).digest()[:8], 'big')


def temporal_group_split(rows):
    """Hold out packages and later timestamps, with a 90-day label embargo."""
    unique_origins = sorted(set(r['origin'] for r in rows))
    if len(unique_origins) < 4:
        return [], [], None
    boundary = unique_origins[int((len(unique_origins)-1) * .70)]
    # Validation packages are disjoint; training labels must finish before the
    # validation time boundary. No future data is used for selecting boundary.
    train = [r for r in rows if stable_hash(r['package']) % 5 != 0 and r['end'] <= boundary]
    val = [r for r in rows if stable_hash(r['package']) % 5 == 0 and r['origin'] >= boundary]
    return train, val, boundary


def preprocess(rows):
    X = np.asarray([r['features'] for r in rows], dtype=float)
    med = np.asarray([np.median(c[np.isfinite(c)]) if np.isfinite(c).any() else 0.
                      for c in X.T], dtype=float)
    X = np.where(np.isfinite(X), X, med)
    means = X.mean(axis=0)
    scales = X.std(axis=0)
    scales[scales == 0.] = 1.
    return (X-means)/scales, med, means, scales


def fit(rows, alpha: float, cap: bool):
    X, med, mean, std = preprocess(rows)
    Y = np.asarray([r['y'] for r in rows], dtype=float)
    counts = Counter(r['package'] for r in rows)
    sample_weights = np.asarray([1.0 / counts[r['package']] for r in rows])
    weights = []
    for i in range(len(TARGETS)):
        if not np.any(Y[:, i]):
            weights.append(None)
        else:
            m = PoissonRegressor(alpha=alpha, max_iter=5000, tol=1e-8)
            m.fit(X, Y[:, i], sample_weight=sample_weights)
            weights.append([float(m.intercept_), *[float(v) for v in m.coef_]])
    max_targets = Y.max(axis=0).tolist()
    model = {'schema_version': 'PCOM-01 revised 2026-11-23',
             'as_of_cutoff_utc': '2026-07-01T00:00:00Z',
             'feature_names': list(FEATURES),
             'severities': ['low','moderate','high','critical','unknown'],
             'means': mean.tolist(), 'medians': med.tolist(),
             'scales': std.tolist(), 'weights': weights,
             'alpha': alpha, 'postprocess': {'method': 'soft_tanh_train_max' if cap else 'none',
                                          'caps': [float(x) for x in max_targets]},
             'training_examples': len(rows),
             'training_packages': len(counts),
             'latest_training_outcome_end': max(r['end'] for r in rows).isoformat()}
    return model


def predict(model, rows):
    X = np.asarray([r['features'] for r in rows], dtype=float)
    med = np.asarray(model['medians'])
    x = np.where(np.isfinite(X), X, med)
    z = (x - np.asarray(model['means'])) / np.asarray(model['scales'])
    out = np.zeros((len(rows), len(TARGETS)), dtype=float)
    for i, w in enumerate(model['weights']):
        if w is None:
            continue
        log_mu = np.asarray(w[0] + z @ np.asarray(w[1:]), dtype=float)
        post = model['postprocess']
        if post['method'] == 'soft_tanh_train_max':
            cap = post['caps'][i]
            if cap == 0:
                continue
            out[:, i] = cap * np.tanh(np.exp(np.clip(log_mu, -745., math.log(cap) + 22.)) / cap)
        else:
            out[:, i] = np.exp(np.clip(log_mu, -745., 40.))
    if not np.isfinite(out).all():
        raise ValueError('Non-finite predictions')
    return out


def metrics(rows, model):
    y = np.asarray([r['y'] for r in rows], dtype=float)
    p = predict(model, rows)
    delta = p-y
    return {'mean_euclidean_distance': float(np.linalg.norm(delta, axis=1).mean()),
            'rmse_five': float(np.sqrt(np.mean(delta**2))),
            'mae_five': float(np.abs(delta).mean()),
            'max_prediction': float(p.max())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, default=ROOT/'history/expanded/historical_examples.csv')
    parser.add_argument('--model', type=Path, default=ROOT/'prediction/model_hw7_cutoff.json')
    parser.add_argument('--report', type=Path, default=ROOT/'prediction/evaluation_hw7_cutoff.json')
    args = parser.parse_args()
    if args.model.resolve() == args.report.resolve() or args.model.exists() or args.report.exists():
        raise FileExistsError('Use fresh output paths; model and evaluation report are never overwritten')
    rows, evidence = load_history(args.history, CUTOFF)
    train, val, boundary = temporal_group_split(rows)
    candidate_scores = {}
    all_candidates = [(alpha, cap) for alpha in (.1, 1., 10.) for cap in (False, True)]
    viable = len(train) >= 25 and len(val) >= 15 and len(set(r['package'] for r in train)) >= 10
    val_positive = sum(any(r['y']) for r in val)
    # Report simple references; do not select a deliberately hard-coded zero
    # predictor as the final submission model.
    references = {}
    if val:
        truth = np.asarray([r['y'] for r in val], dtype=float)
        for name, guess in (('zero', np.zeros_like(truth)),
                            ('training_mean', np.tile(np.asarray([r['y'] for r in train], dtype=float).mean(axis=0), (len(val), 1)) if train else np.zeros_like(truth))):
            diff = guess - truth
            references[name] = {
                'mean_euclidean_distance': float(np.linalg.norm(diff, axis=1).mean()),
                'rmse_five': float(np.sqrt(np.mean(diff**2))),
                'mae_five': float(np.abs(diff).mean()),
            }
    if viable:
        for alpha, cap in all_candidates:
            name = f'poisson_alpha_{alpha:g}_{"softcap" if cap else "raw"}'
            candidate_scores[name] = metrics(val, fit(train, alpha, cap))
    # When validation is sparse, do not tune on essentially all-zero outcomes.
    # A regularized Poisson+train-only cap is the preregistered conservative fallback.
    selected = 'poisson_alpha_1_softcap'
    if viable and val_positive >= 2:
        selected = min(candidate_scores, key=lambda k:
                       (candidate_scores[k]['mean_euclidean_distance'],
                        candidate_scores[k]['rmse_five']))
    parts = selected.split('_')
    alpha = float(parts[2]); use_cap = parts[3] == 'softcap'
    final_model = fit(rows, alpha, use_cap)
    final_model['training_dataset_sha256'] = evidence['source_sha256']
    final_model['candidate_selection'] = selected
    final_model['model_provenance'] = 'Only historical examples with fully observed 90-day outcomes before 2026-07-01; do not use future labels'
    final_model['training_target_totals'] = evidence['eligible_target_totals']
    report = {'cutoff_utc': '2026-07-01T00:00:00Z',
              'outcome_window_days': 90,
              'source': str(args.history), 'cutoff_audit': evidence,
              'validation_strategy': 'time-forward holdout with 90-day label embargo and package-disjoint holdout',
              'validation_start': boundary.isoformat() if boundary else None,
              'validation_training_rows': len(train), 'validation_rows': len(val),
              'validation_positive_rows': val_positive,
              'validation_informative_for_selection': bool(viable and val_positive >= 2),
              'candidate_scores': candidate_scores,
              'reference_baselines': references,
              'selected': selected,
              'limitations': [
                  'Historical source acquisition is retrospective; this script validates outcome windows and hashes but not independent commit timestamps.',
                  'Time-forward holdout can be small due to rare positives. Selected validation metric is not confirmed as the Compy scoring function.',
                  'Only release-derived historical features are used, without optional additional live lookups.',
                  'Precomputed historical features must themselves be checked for lookahead or retrospective mutation before official use.',
                  'The previous HW6 model and its leaderboard score were not used for fitting or selection.'
              ]}
    args.model.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.model.open('x', encoding='utf-8') as f:
        json.dump(final_model, f, indent=2, allow_nan=False); f.write('\n')
    with args.report.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2, allow_nan=False); f.write('\n')
    print(json.dumps({'cutoff_audit': evidence, 'selection': selected,
                      'validation_rows': len(val), 'validation_positive_rows': val_positive,
                      'validation_informative_for_selection': report['validation_informative_for_selection'],
                      'selected_validation': candidate_scores.get(selected),
                      'model': str(args.model), 'report': str(args.report)}, indent=2))


if __name__ == '__main__':
    main()
