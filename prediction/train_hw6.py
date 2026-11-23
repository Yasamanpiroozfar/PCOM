"""Train new PURL-free candidate models on verified historical examples.

Uses the same package-disjoint validation/test split and strict historical
outcome cutoff as the existing train_historical.py, but excludes the version-
major feature unavailable in competition inputs. The winning candidate is
selected using mean five-target Euclidean distance on validation only.

Previously examined holdout results should not be treated as independent evaluations.
"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.linear_model import PoissonRegressor

try:
    from . import predict as base
    from .predict_hw6 import MODEL_FEATURES, expected_counts_model
except ImportError:  # CLI launched from prediction/ directory
    import predict as base
    from predict_hw6 import MODEL_FEATURES, expected_counts_model

# train_historical.py is an existing standalone script. It imports "predict"
# as a top-level module, so make its source directory importable in both CLI
# and package/test contexts.
import sys
if str(base.HERE) not in sys.path:
    sys.path.insert(0, str(base.HERE))
try:
    from . import train_historical as historical
except ImportError:
    import train_historical as historical


def compact_features(x):
    return [value for name, value in zip(base.FEATURES, x)
            if name != 'log_version_major']


def preprocess(training_vectors):
    X = np.asarray(training_vectors, dtype=float)
    med = np.asarray([np.median(v[np.isfinite(v)]) if np.isfinite(v).any() else 0.0
                      for v in X.T])
    X = np.where(np.isfinite(X), X, med)
    means, scales = X.mean(axis=0), X.std(axis=0)
    scales[scales == 0] = 1.0
    return (X-means)/scales, med, means, scales


def fit_models(rows):
    X, med, means, scales = preprocess([compact_features(r[3]) for r in rows])
    Y = np.asarray([r[4] for r in rows], dtype=float)
    base_model = {'feature_names': list(MODEL_FEATURES),
                  'severities': list(base.SEVERITIES),
                  'medians': med.tolist(), 'means': means.tolist(),
                  'scales': scales.tolist(),
                  'training_source': 'historical',
                  'version_feature': 'omitted_to_match_prediction_schema'}
    yield 'historical_mean', {**base_model, 'alpha': None,
          'weights': [([float(np.log(m)), *([0.0] * len(MODEL_FEATURES))]
                       if m > 0 else None) for m in Y.mean(axis=0)]}
    for alpha in (0.01, 0.1, 1.0, 10.0):
        weights = []
        for k in range(len(base.TARGETS)):
            if not Y[:, k].any():
                weights.append(None)
            else:
                fitted = PoissonRegressor(alpha=alpha, max_iter=5000, tol=1e-9)
                fitted.fit(X, Y[:, k])
                weights.append([float(fitted.intercept_),
                                *[float(w) for w in fitted.coef_]])
        yield f'poisson_alpha_{alpha:g}', {**base_model, 'alpha': alpha, 'weights': weights}


def metrics(ground_truth, predicted):
    y = np.asarray(ground_truth, dtype=float)
    pred = np.asarray(predicted, dtype=float)
    if y.shape != pred.shape or y.ndim != 2 or y.shape[1] != 5:
        raise ValueError('Expected two N x 5 matrices')
    delta = pred - y
    return {'mean_euclidean_distance': float(np.mean(np.linalg.norm(delta, axis=1))),
            'rmse_all_five': float(np.sqrt(np.mean(delta ** 2))),
            'mae_all_five': float(np.mean(np.abs(delta))),
            'per_severity_mae': dict(zip(base.SEVERITIES,
                                         np.mean(np.abs(delta), axis=0).tolist()))}


def predictions(part, model):
    X = [compact_features(r[1]) for r in part]
    preds = np.asarray([expected_counts_model(x, model) for x in X])
    if not np.isfinite(preds).all():
        raise ValueError('Candidate produced nonfinite predictions')
    return preds


def run(history_path, original_path, output_model, output_report):
    inputs = [history_path.resolve(), original_path.resolve()]
    outputs = [output_model.resolve(), output_report.resolve()]
    if any(o in inputs or o == (base.HERE / 'model.json').resolve() or
           o == (base.HERE / 'evaluation.json').resolve() for o in outputs):
        raise ValueError('Do not overwrite original data, model or evaluation')
    if outputs[0] == outputs[1] or output_model.exists() or output_report.exists():
        raise FileExistsError('Use fresh output paths; never overwrite a trained model')

    history_rows, manifest = historical.load_history(history_path)
    (train, validation, test), origins = historical.original_splits(original_path)
    train_names = {r[0] for r in train}
    val_names = {r[0] for r in validation}
    test_names = {r[0] for r in test}
    assert not (train_names & val_names or train_names & test_names or val_names & test_names)
    cutoff = min(origins[name] for name in val_names | test_names)
    eligible = [r for r in history_rows if r[0] in train_names and r[2] <= cutoff]
    if not eligible:
        raise ValueError('No historical examples are eligible before cutoff')
    target_val = np.asarray([r[2] for r in validation], dtype=float)
    target_test = np.asarray([r[2] for r in test], dtype=float)
    cand = list(fit_models(eligible))
    val_results = {name: metrics(target_val, predictions(validation, model))
                   for name, model in cand}
    zero_val = metrics(target_val, np.zeros_like(target_val))
    # Zero is a reference baseline, NOT a candidate: professor expects a
    # genuine trained predictor, not a hardcoded always-zero strategy.
    chosen_name, chosen_model = min(cand, key=lambda pair:
        (val_results[pair[0]]['mean_euclidean_distance'],
         val_results[pair[0]]['rmse_all_five']))
    chosen_model['selection'] = chosen_name
    chosen_model['historical_dataset_sha256'] = hashlib.sha256(history_path.read_bytes()).hexdigest()
    test_result = metrics(target_test, predictions(test, chosen_model))
    zero_test = metrics(target_test, np.zeros_like(target_test))
    report = {'source_historical_examples': len(history_rows),
              'train_eligible_examples': len(eligible),
              'train_eligible_packages': len(set(r[0] for r in eligible)),
              'original_train_packages': len(train_names),
              'validation_packages': len(val_names),
              'test_packages': len(test_names),
              'training_target_totals': dict(zip(base.TARGETS,
                  np.asarray([r[4] for r in eligible]).sum(axis=0).tolist())),
              'manifest_historical_source_failures': manifest.get('source_failures_or_unavailable_windows'),
              'last_allowed_outcome_end': cutoff.isoformat(),
              'model_features': list(MODEL_FEATURES),
              'validation': val_results,
              'validation_zero_baseline': zero_val,
              'selection_criterion': 'minimum mean Euclidean distance, five severity targets',
              'selected': chosen_name,
              'selected_test': test_result,
              'zero_test_baseline': zero_test,
              'limitations': [
                  'Original validation and test have already been inspected; not fresh independent data.',
                  'Historical labels are restricted to outcome end before earliest holdout origin.',
                  'Training uses PURL for grouping only; model excludes version-derived features.',
                  'Without input PURL / SemVer the latest published record proxies highest SemVer.',
                  'Historical cohort and source metadata remain retrospective and potentially biased.',
                  'Candidate winner is selected by validation, never by test or competition Round 1.']}
    for path, obj in ((output_model, chosen_model), (output_report, report)):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf-8') as f:
            json.dump(obj, f, indent=2, allow_nan=False)
            f.write('\n')
    summary = {k: report[k] for k in
               ('source_historical_examples', 'train_eligible_examples',
                'train_eligible_packages', 'selected', 'selected_test')}
    print(json.dumps(summary, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('history', type=Path,
                        help='history/expanded/historical_examples.csv')
    parser.add_argument('--original', type=Path,
                        default=base.HERE.parent/'datasets/training/data/corrected/training-records.csv')
    parser.add_argument('--model', type=Path, default=base.HERE/'model_hw6.json')
    parser.add_argument('--report', type=Path, default=base.HERE/'evaluation_hw6.json')
    args = parser.parse_args()
    run(args.history, args.original, args.model, args.report)


if __name__ == '__main__':
    main()
