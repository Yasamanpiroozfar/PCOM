"""Evaluate a GHSA-only Homework 7 candidate without touching the deployed model.

Reads the existing frozen historical CSV and manifest; performs no network calls.
Uses only pre-origin advisory-count features reconstructed from historical GHSA
snapshots. Historical npm metadata is still involved in choosing the original
package/release cohort; this experiment does not certify that selection.

Run from the PCOM repository root:
    python PCOM_HW7_compare_ghsa_only.py
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

import PCOM_HW7_train as core

ROOT = Path(__file__).resolve().parent
GHSA_FEATURES = (
    'log_prior_low',
    'log_prior_moderate',
    'log_prior_high',
    'log_prior_critical',
    'log_prior_unknown',
    'log_recent_ghsa',
)


def _relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve()).as_posix())
    except ValueError:
        return path.name


def _select_features(rows):
    indices = [core.FEATURES.index(name) for name in GHSA_FEATURES]
    return [{**row, 'features': [row['features'][i] for i in indices]} for row in rows]


def _fit(rows, alpha: float, cap: bool):
    model = core.fit(rows, alpha, cap)
    model['feature_names'] = list(GHSA_FEATURES)
    model['feature_policy'] = 'historical_ghsa_snapshot_only'
    model['provenance_note'] = (
        'Only GHSA input features retained; original npm registry and release '
        'metadata were used by the historical dataset builder to define the cohort. '
        'No independent proof of historical npm metadata immutability.'
    )
    return model


def _errors(actual, guess):
    delta = guess - actual
    return {
        'mean_euclidean_distance': float(np.linalg.norm(delta, axis=1).mean()),
        'rmse_five': float(np.sqrt(np.mean(delta ** 2))),
        'mae_five': float(np.abs(delta).mean()),
        'max_prediction': float(guess.max()),
    }


def run(history: Path, model_path: Path, report_path: Path):
    if model_path.resolve() == report_path.resolve():
        raise ValueError('Model and report paths must differ')
    if model_path.exists() or report_path.exists():
        raise FileExistsError('Candidate outputs exist: refusing to overwrite')
    rows, audit = core.load_history(history, core.CUTOFF)
    restricted = _select_features(rows)
    train, val, boundary = core.temporal_group_split(restricted)
    if len(train) < 25 or len(val) < 15:
        raise ValueError('Not enough observations to evaluate the candidate')
    if len({r['package'] for r in train}) < 10:
        raise ValueError('Not enough independent training packages')
    positives = sum(any(r['y']) for r in val)
    y = np.asarray([r['y'] for r in val], dtype=float)
    refs = {
        'zero': _errors(y, np.zeros_like(y)),
        'training_mean': _errors(y, np.tile(
            np.asarray([r['y'] for r in train], dtype=float).mean(axis=0),
            (len(val), 1),
        )),
    }
    scores = {}
    for alpha in (0.1, 1.0, 10.0):
        for cap in (False, True):
            label = f'poisson_alpha_{alpha:g}_{"softcap" if cap else "raw"}'
            scores[label] = core.metrics(val, _fit(train, alpha, cap))
    # The holdout has few positives; the comparison is exploratory and the
    # winning candidate is not evidence of unseen competition performance.
    best = min(scores, key=lambda label: (
        scores[label]['mean_euclidean_distance'], scores[label]['rmse_five']))
    tokens = best.split('_')
    alpha, cap = float(tokens[2]), tokens[3] == 'softcap'
    model = _fit(restricted, alpha, cap)
    model['training_dataset_sha256'] = audit['source_sha256']
    model['candidate_selection'] = best
    model['source'] = _relative(history)
    report = {
        'experiment': 'GHSA historical features only; no new source acquisition',
        'source': _relative(history),
        'cutoff_utc': core.CUTOFF.isoformat(),
        'feature_names': list(GHSA_FEATURES),
        'data_audit': audit,
        'validation_boundary': boundary.isoformat() if boundary else None,
        'training_rows': len(train),
        'validation_rows': len(val),
        'validation_positive_rows': positives,
        'reference_baselines': refs,
        'candidate_scores': scores,
        'selected_candidate': best,
        'selected_candidate_outruns_zero_on_euclidean': (
            scores[best]['mean_euclidean_distance'] < refs['zero']['mean_euclidean_distance']
        ),
        'limitations': [
            'Registry metadata captured after cutoff helped select historical release anchors and cohort.',
            'GHSA snapshot commit-date audit was executed separately; no new independent audit is performed here.',
            'Retrospective historical npm metadata immutability has not been established.',
            'The score uses few positive validation labels and is not a confirmed Compy scoring metric.',
            'Model selection and repeated evaluation on this holdout limit generalization claims.',
            'A non-winning candidate must not be deployed solely because it has a lower RMSE on this holdout.',
            'Comparison does not infer the outcome of the next competition round.',
        ],
    }
    model_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with model_path.open('x', encoding='utf-8') as f:
        json.dump(model, f, indent=2, allow_nan=False); f.write('\n')
    with report_path.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2, allow_nan=False); f.write('\n')
    print(json.dumps({
        'status': 'EVALUATION_ONLY_NOT_DEPLOYED',
        'training_rows': len(train),
        'validation_rows': len(val),
        'validation_positive_rows': positives,
        'zero_baseline': refs['zero'],
        'best_ghsa_candidate': best,
        'best_ghsa_score': scores[best],
        'beats_zero_mean_euclidean': report['selected_candidate_outruns_zero_on_euclidean'],
        'report': _relative(report_path),
        'model': _relative(model_path),
    }, indent=2, allow_nan=False))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, default=ROOT/'history/expanded/historical_examples.csv')
    parser.add_argument('--model', type=Path, default=ROOT/'prediction/model_hw7_ghsa_candidate.json')
    parser.add_argument('--report', type=Path, default=ROOT/'prediction/evaluation_hw7_ghsa_candidate.json')
    args = parser.parse_args()
    run(args.history, args.model, args.report)


if __name__ == '__main__':
    main()
