"""Exploratory, leakage-aware rolling evaluation of PCOM Homework 7 candidates.

Uses only records with fully observed labels by 2026-07-01. In each fold,
training examples end before the test window starts; held-out packages are
excluded from training. This tests temporal stability, not official Compy score.

Run from repository root:
    python PCOM_HW7_temporal_backtest.py

Requires PCOM_HW7_train.py and history/expanded/{historical_examples.csv,manifest.json}.
Produces prediction/evaluation_hw7_temporal_backtest.json (create-only).
"""
from __future__ import annotations
import argparse
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import PCOM_HW7_train as core

ROOT = Path(__file__).resolve().parent
UTC = timezone.utc
FEATURES_GHSA = (
    'log_prior_low', 'log_prior_moderate', 'log_prior_high',
    'log_prior_critical', 'log_prior_unknown', 'log_recent_ghsa'
)
GHSA_IDX = tuple(core.FEATURES.index(x) for x in FEATURES_GHSA)


def iso(date):
    return datetime.fromisoformat(date).replace(tzinfo=UTC)


def select_features(rows, indices):
    return [{**row, 'features': [row['features'][i] for i in indices]} for row in rows]


def errors(truth, guess):
    d = guess - truth
    return {
        'mean_euclidean_distance': float(np.linalg.norm(d, axis=1).mean()),
        'rmse_five': float(np.sqrt(np.mean(d * d))),
        'mae_five': float(np.abs(d).mean()),
        'maximum_prediction': float(guess.max())
    }


def score_fold(allrows, start, length):
    stop = min(start + timedelta(days=length), core.CUTOFF)
    # Hash partition is fixed before evaluation; all test packages are absent
    # from the training partition for every fold. 90-day label embargo:
    train = [r for r in allrows
             if core.stable_hash(r['package']) % 5 != 0 and r['end'] <= start]
    test = [r for r in allrows
            if core.stable_hash(r['package']) % 5 == 0
            and start <= r['origin'] < stop and r['end'] <= core.CUTOFF]
    out = {'test_start': start.isoformat(), 'test_stop_exclusive': stop.isoformat(),
           'train_rows': len(train), 'train_packages': len({r['package'] for r in train}),
           'test_rows': len(test), 'test_packages': len({r['package'] for r in test}),
           'train_positive_rows': sum(any(r['y']) for r in train),
           'test_positive_rows': sum(any(r['y']) for r in test)}
    if len(train) < 25 or len({r['package'] for r in train}) < 10 or len(test) < 10:
        out['status'] = 'INSUFFICIENT_EXAMPLES'; return out, None
    truth = np.asarray([r['y'] for r in test], dtype=float)
    results = {'zero': errors(truth, np.zeros_like(truth))}
    specs = (
        ('poisson_a0.1_raw', 0.1, False, False),
        ('poisson_a0.1_softcap', 0.1, True, False),
        ('poisson_a1_softcap', 1.0, True, False),
        ('ghsa_a0.1_softcap', 0.1, True, True),
    )
    preds = {'zero': np.zeros_like(truth)}
    for name, alpha, cap, ghsa in specs:
        tr = select_features(train, GHSA_IDX) if ghsa else train
        te = select_features(test, GHSA_IDX) if ghsa else test
        m = core.fit(tr, alpha=alpha, cap=cap)
        p = core.predict(m, te)
        if not np.isfinite(p).all() or (p < 0).any():
            raise ValueError('Nonfinite or negative forecast: ' + name)
        preds[name] = p
        results[name] = errors(truth, p)
    out['status'] = 'EVALUATED'; out['scores'] = results
    return out, (truth, preds)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--history', type=Path,
                    default=ROOT/'history/expanded/historical_examples.csv')
    ap.add_argument('--report', type=Path,
                    default=ROOT/'prediction/evaluation_hw7_temporal_backtest.json')
    ap.add_argument('--window-days', type=int, default=180)
    ns = ap.parse_args()
    if ns.report.exists():
        ap.error('Refusing to overwrite existing report: ' + str(ns.report))
    if not 30 <= ns.window_days <= 180:
        ap.error('--window-days must be between 30 and 180')
    allrows, audit = core.load_history(ns.history, core.CUTOFF)
    starts = [iso(x) for x in ('2023-10-01', '2024-04-01', '2024-10-01',
                                '2025-04-01', '2025-10-01', '2026-01-01')]
    folds, targets, preds = [], [], {}
    for start in starts:
        fold, raw = score_fold(allrows, start, ns.window_days)
        folds.append(fold)
        print(f"{start.date()}: {fold['status']}; train={fold['train_rows']}, "
              f"test={fold['test_rows']}, positive_test={fold['test_positive_rows']}",
              flush=True)
        if raw is None: continue
        y, ps = raw
        targets.append(y)
        for name, p in ps.items(): preds.setdefault(name, []).append(p)
    aggregated = {}
    if targets:
        truth = np.concatenate(targets)
        for name, outputs in preds.items():
            aggregated[name] = errors(truth, np.concatenate(outputs))
    report = {
        'purpose': 'Exploratory rolling time-forward package-disjoint comparison, not official Compy scoring',
        'cutoff': core.CUTOFF.isoformat(),
        'dataset_sha256': audit['source_sha256'],
        'folds': folds,
        'pooled_evaluated_rows': sum(f['test_rows'] for f in folds if f['status']=='EVALUATED'),
        'pooled_evaluated_positive_rows': sum(f['test_positive_rows'] for f in folds if f['status']=='EVALUATED'),
        'pooled_metrics': aggregated,
        'limitations': [
          'Fold results reuse some packages in different periods and should not be treated as independent.',
          'Model selection or modification informed by these folds can overfit them.',
          'Registry and download features were acquired retrospectively, so this does not certify input availability at historical origins.',
          'Historical anchor release dates differ from the fixed competition prediction origin.',
          'This is not evidence of performance in an unseen competition round.',
        ],
    }
    ns.report.parent.mkdir(parents=True, exist_ok=True)
    with ns.report.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2, allow_nan=False); f.write('\n')
    print(json.dumps({'status':'EVALUATED_NOT_DEPLOYED',
                      'pooled_evaluated_rows': report['pooled_evaluated_rows'],
                      'pooled_positive_rows': report['pooled_evaluated_positive_rows'],
                      'pooled_metrics': aggregated,
                      'report': str(ns.report)}, indent=2))

if __name__ == '__main__':
    main()
