# Homework 8 - Vulnerability Prediction Refinement

## Objectives

- Improve historical training data completeness.
- Refine vulnerability targets using affected version information.
- Evaluate alternative count prediction models.
- Strengthen temporal and package-disjoint validation.
- Preserve reproducibility and competition API compatibility.

## Historical Data Recovery

The historical dataset contains 3,604 examples from 630 npm packages.

| Dataset | Available download features | Missing |
|---|---:|---:|
| Original historical dataset | 978 | 2626 |
| HW7 partial recovery | 1076 | 2528 |
| HW8 full recovery | 3604 | 0 |

All 521 packages requiring further recovery were processed.

The recovery procedure recorded 1,720 HTTP requests,
1,705 newly cached download spans, 15 rate-limited responses,
and no final acquisition failures.

Recovery preserved the original target labels and all
non-download fields. Complete feature availability does
not imply complete daily observation coverage.

## Version-aware Target Refinement

Historical target advisories were checked against eligible
stable npm releases and affected version ranges.

Of 137 audited advisory occurrences:

- 129 matched at least one eligible release.
- 8 did not match any eligible release.
- No unresolved matches were recorded.

The corrections affected seven historical examples.

| Severity | Original | Corrected |
|---|---:|---:|
| Low | 24 | 22 |
| Moderate | 65 | 61 |
| High | 39 | 37 |
| Critical | 9 | 9 |
| Unknown | 0 | 0 |

The number of positive training examples decreased from
72 to 68. Original datasets were preserved.

## Model Development

The evaluated approaches include:

- Poisson regression
- Soft-capped Poisson regression
- Zero-inflated Poisson
- Negative binomial regression
- Hurdle models
- Random forest regression
- XGBoost with a Poisson objective
- Zero-count baseline

Additional historical risk features were evaluated,
including total prior advisory count, annualized
historical advisory rate, and recent advisory ratio.

## Validation

Extended temporal validation uses six non-overlapping
evaluation periods and five deterministic package groups.

Training outcome windows must end before or at the
corresponding validation boundary. Training and validation
packages are disjoint within each fold.

The final comparison contains 30 folds, 2,504 unique
evaluation examples, and 56 positive examples.

All candidates are compared against common corrected
targets and recovered test features.

| Model | Mean Euclidean | RMSE | Positive error |
|---|---:|---:|---:|
| Zero baseline | 0.03718405 | 0.13931599 | 1.66265828 |
| HW7-style Poisson | 0.04567034 | 0.12687774 | 1.55051172 |
| Hurdle, partial recovery | 0.04434932 | 0.12948182 | 1.54049572 |
| Poisson, full recovery | 0.04459348 | 0.12710556 | 1.55507786 |
| Hurdle, full recovery | 0.04544140 | 0.12973521 | 1.54618610 |
| Hurdle with risk features | 0.04489639 | 0.13164022 | 1.55896240 |
| XGBoost, full recovery | 0.04333497 | 0.13715854 | 1.63126116 |

The HW7-style baseline is a historical refit rather than
a direct evaluation of the previously deployed model.

Full results are recorded in
prediction/evaluation_hw8_final.json.

## Selected Prediction Model

The selected deployment model is the regularized hurdle
model trained on the version-aware partial-recovery dataset.

For each severity, the expected count is computed as:

    E[Y | X] = P(Y > 0 | X) * E[Y | Y > 0]

The first component uses logistic regression with C=0.1.
The second component uses the weighted mean of positive
historical counts.

Training uses 14 observable features, median imputation,
standardization, and inverse package-frequency weighting.

The selected model provides a balance between overall
prediction error and performance on positive examples.
It does not outperform every alternative on every metric.

The fully recovered model is retained as a separate
candidate. Full recovery improved data completeness
but did not consistently improve predictive performance.

## Model Artifacts

Selected deployment model:

    prediction/model_hw8_hurdle_candidate.json

Selected training dataset:

    history/hw8_version_aware/historical_examples.csv

Full-recovery model:

    prediction/model_hw8_final.json

Full-recovery training dataset:

    history/hw8_final/historical_examples.csv

Dataset manifests record SHA-256 checksums and
transformation provenance.

## Reproduction

Install training dependencies:

    python -m pip install -r requirements_hw8_train.txt

Retrain the selected model:

    python PCOM_HW8_train.py --history history/hw8_version_aware/historical_examples.csv --output prediction/model_hw8_reproduced.json

Repeat the final candidate evaluation:

    python PCOM_HW8_final_evaluation.py --history history/hw8_final/historical_examples.csv --output prediction/evaluation_hw8_reproduced.json

Run inference:

    python -m prediction.predict_hw8 prediction/example_input.csv prediction/hw8_reproduced_output.csv

Raw acquisition replay additionally requires the retained
source caches and historical advisory snapshots.
The frozen datasets support model retraining independently
of renewed network acquisition.

## Automated Prediction API

The HW8 API implements:

- GET /health
- GET /healthy
- POST /predict

The prediction endpoint accepts the competition download
and upload endpoints and produces a single CSV record
containing five nonnegative expected vulnerability counts.

Start the service:

    python -m uvicorn hw8_api.main:app --host 0.0.0.0 --port 8000

Container configuration is provided in Dockerfile.hw8.

## Testing

Install test dependencies:

    python -m pip install -r requirements_hw8_test.txt

Run the repository test suite:

    python -B run.py test

Tests cover API compatibility, temporal cutoffs,
target-column independence, version matching, artifact
integrity, and deployment model identity.

## Limitations

- Vulnerability outcomes are sparse and strongly imbalanced.
- The zero baseline achieves the lowest mean Euclidean
  distance in the historical validation cohort.
- No model dominates all evaluation metrics.
- Historical validation folds are reused for model selection
  and do not constitute an independent final test set.
- Historical prediction origins remain release-based.
- Anonymous competition inputs use the latest publication
  timestamp as a proxy for semantic version selection.
- The exact competition aggregation and scoring semantics
  have not been independently confirmed.
- Complex unsupported advisory ranges are treated as unknown.
- Retrospectively acquired npm metadata may differ from
  information available at historical prediction origins.

## Submission

Release tag: pcom-entry-4
