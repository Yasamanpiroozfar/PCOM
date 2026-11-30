# PCOM-01 — Homework 7

## Overview

This submission implements a five-output count predictor for newly published
GitHub-reviewed npm security advisories. It supports the revised PCOM record
schema introduced for Homework 7 (2026-11-23). The automated competition uses
`GET /health` and `POST /predict`; predictions are returned through the upload
endpoint specified in each request.

The simulated information cutoff is **2026-07-01 00:00:00 UTC** (exclusive).
Historical training labels must have completed their 90-day observation windows
by this cutoff. Predictions are nonnegative floating-point counts in the schema
order: low, moderate, high, critical, unknown.

## Prediction method

The deployed candidate is a five-target L2-regularized Poisson regression
(`alpha = 0.1`), fitted to 3,604 eligible historical package/release examples.
The input vector contains 14 transformed fields: package age, dependencies,
package size, stable-release activity, observed download rate and coverage,
prior GHSA severity counts, and recent GHSA activity. The version-major
predictor is omitted, but the PURL is used to select the highest stable SemVer
when supplied. Missing numerical observations are imputed using training
medians, followed by training-set standardization.

A severity-specific soft-tanh postprocessor bounds extrapolated expected counts
using caps derived exclusively from historical training targets. The caps are
`[2, 7, 4, 2, 0]` for low, moderate, high, critical and unknown, respectively.
The training procedure originally selected `poisson_alpha_0.1_raw` from its
candidate grid. The deployment artifact `model_hw7_softcap.json` retains those
coefficients and enables soft-tanh explicitly for numerical stability. This
postprocessing change is **not** represented as a statistically established
accuracy improvement.

The inference function reads the input CSV, checks that all version publication
timestamps precede the cutoff, selects one version, computes the feature vector
without consulting outcome columns, and emits one row with the five required
floating-point values. When PURL is unavailable, it falls back to the most
recent `published_at` timestamp rather than claiming to identify the highest
SemVer.

## Reproducibility

From the repository root (Python 3.12):

```sh
python -m pip install -r requirements_hw7_train.txt
python PCOM_HW7_train.py --model prediction/model_hw7_reproduced.json --report prediction/evaluation_hw7_reproduced.json
python PCOM_HW7_verify_snapshots.py --advisory-repo ../advisory-database
python PCOM_HW7_provenance_audit.py
python PCOM_HW7_temporal_backtest.py
python prediction/predict_hw7.py prediction/example_input.csv prediction/hw7_example_output.csv
python -m unittest discover -s tests -p "test_hw7*.py" -v
python PCOM_HW7_release_preflight.py
```

`PCOM_HW7_train.py` is create-only; output filenames must not already exist.
The model used by default for local inference and the API is
`prediction/model_hw7_softcap.json`, derived from
`prediction/model_hw7_cutoff.json` with the documented soft-tanh setting.
The release preflight checks the source checksum, deployed model configuration,
and explicit Git allowlist. It does not create commits or tags.

The generated diagnostics and comparative model artifacts are not automatically
adopted for deployment. Historical training inputs are
`history/expanded/historical_examples.csv` and its matching `manifest.json`.

## Observed local evaluation

The selection holdout is time-forward, has a 90-day label embargo, and contains
packages disjoint from the fitting subset. At the recorded boundary
`2025-03-21T08:52:52.698Z`, 1,771 rows were used for candidate fitting and
268 rows (5 positive) for validation. The final fitted artifact uses all 3,604
eligible rows; the 1,771-row count applies only to candidate selection.

| Candidate | Mean Euclidean error (lower is better) | Five-target RMSE (lower is better) |
|---|---:|---:|
| Predict zero | **0.023293** | 0.077267 |
| Poisson `alpha=0.1`, raw | 0.034662 | **0.073366** |
| Poisson `alpha=0.1`, soft-tanh | 0.034667 | 0.073385 |
| Six-feature historical GHSA candidate, raw | 0.035217 | 0.073568 |

These are local exploratory metrics, **not** official Compy round scores.
The zero baseline is better under mean Euclidean error; the raw Poisson model is
better under RMSE on this holdout. The holdout's five positive examples make
all estimated differences uncertain. On the included `axios` example, the
`moderate` estimate changed from 19.097861 (raw) to 6.940497 (soft-tanh).
That change demonstrates bounded extrapolation, not better forecast accuracy.
The rolling evaluation script provides a further check across multiple
historical periods; its findings should be evaluated before claiming a new
model is better.

## Historical-information controls and limitations

The history loader checks the historical CSV SHA-256 against its manifest,
rejects training windows whose forecast origin or 90-day outcome end crosses
the cutoff, and checks for overlapping target windows within a package.
The historical Git snapshot review checked **3,870 unique GHSA commits** across
3,604 eligible examples and found **zero commit-date violations**. These tests
check necessary conditions for temporal validity.

The npm registry data were collected retrospectively. One documented registry
response was captured on **2026-11-09**, after the course cutoff. Values
obtained retrospectively are not guaranteed to have been available or immutable
at earlier forecast origins. Download observations are incomplete for 2,626
historical rows. The Git commit-date checks do not independently prove
historical npm availability or the historical service's precise state.
Therefore this submission **does not claim that all retrospective features are
proven leakage-free**. Further limitations include using release timestamps
as historical forecast origins when the course prediction origin is fixed, and
possible distribution shift between historical packages and competition input.
See `docs/HW7_requirements_audit.md` for evidence and qualifications.

## Automated service

```sh
python -m pip install -r requirements_hw6.txt
python -m uvicorn hw7_api.main:app --host 127.0.0.1 --port 8001
```

`GET /health` returns `{"health":"up"}`. `POST /predict` accepts
`testdata_download_endpoint` and `prediction_upload_endpoint`; it schedules a
background download, one-row inference and multipart upload under the
`predictions` field. HTTP 200 from the scheduling endpoint does **not** prove
that the later upload completed; inspect the service logs and test upload
receipt. Run in a separate port/process first and retain the last working HW6
service for rollback.

## Submission

The required Homework 7 Git tag is `pcom-entry-3`. The tag and the deployment
must be checked independently; a successful local test does not establish a
successful automated competition round. The course's publication rule for
post-cutoff information and its official scoring behavior take precedence over
local experiments.

## Homework 7 - Refinements and Improvements

Compared to Homework 6, this iteration focuses on improving
the temporal validity, prediction methodology, data quality,
and reproducibility of the prediction pipeline.

### Key improvements

- **Temporal validity:** Enforced a strict training cutoff
  of July 1, 2026, to exclude future outcome information
  from training.
- **Model refinement:** Retrained and evaluated Poisson
  regression models with different regularization and
  prediction configurations.
- **Feature evaluation:** Investigated alternative feature
  sets, including a GHSA-only prediction approach.
- **Temporal backtesting:** Introduced rolling evaluation
  across six temporal windows, covering 587 evaluation
  samples while maintaining package separation between
  training and evaluation sets.
- **Data quality:** Implemented a missing download-feature
  recovery pipeline while preserving the original dataset
  and target labels.
- **Reproducibility:** Improved dataset integrity verification,
  source provenance auditing, and model traceability.
- **Prediction reliability:** Verified API compatibility,
  input handling, output constraints, and model integrity
  through nine successful automated tests.

### Ongoing work and future improvements

The download-feature recovery pipeline was successfully
validated on an initial batch of 10 packages, recovering
missing information for 98 historical samples. Preliminary
comparisons showed limited changes in predictive performance.

Further data recovery, feature evaluation, model comparison,
and prediction optimization will continue in subsequent
homework iterations.

The existing HW7 softcap model is retained as the deployment
candidate. The partial-recovery dataset and experimental model
are maintained separately from the deployed training artifacts.
