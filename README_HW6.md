# PCOM-01 — Homework 6: Automated Vulnerability Prediction

## Overview

This project forecasts the number of newly published GitHub Security Advisories (GHSAs) affecting an npm package over the following 90 days. The Homework 6 inference implementation uses an L2-regularized Poisson regression with a severity-specific, training-derived output transformation. The prediction service implements the course's automated evaluation API.

## Prediction contract

**Input:** a CSV containing release-level observations for one npm package. The automated evaluation input does not expose a Package URL (PURL), semantic version identifier, or future target counts.

**Output:** a one-row CSV containing five finite, nonnegative numeric predictions in this order:

```text
target_ghsa_low_count_90d
target_ghsa_moderate_count_90d
target_ghsa_high_count_90d
target_ghsa_critical_count_90d
target_ghsa_unknown_count_90d
```

The input may contain multiple release observations. In the absence of a version identifier, inference selects the observation with the latest `published_at` timestamp. This is a deterministic proxy for the highest stable semantic version, **not** an equivalent ordering. Version-major is treated as missing and imputed using the original model's training median.

## Method

The base estimator is the Homework 5 Poisson regression model (`prediction/model.json`), trained using L2 regularization (`alpha=0.1`). Homework 6 retains its learned coefficients and adds a severity-specific soft saturation transform:

\[
\widehat{y}_s = c_s\,\tanh\!\left(\frac{\mu_s}{c_s}\right), \qquad c_s>0,
\]

where \(\mu_s\) is the nonnegative Poisson prediction and \(c_s\) is the maximum observed target count for severity \(s\) in the original **480-package training split**. For \(c_s=0\), the corresponding prediction is zero. The resulting caps in severity order are `[2, 9, 7, 1, 0]`.

The transform reduces the influence of extreme extrapolations without changing the original fitted regression coefficients. The caps are empirical regularizers, not guaranteed upper bounds on future advisory counts. The final model artifact is `prediction/model_hw6_softcap_candidate.json`.

## Implementation

| File | Purpose |
|---|---|
| `prediction/predict_hw6_softcap.py` | Selected inference implementation and CSV command-line interface |
| `prediction/predict_hw6.py` | CSV parsing, release selection, and model feature construction |
| `prediction/predict.py` | Original feature definitions and baseline inference helpers |
| `prediction/model_hw6_softcap_candidate.json` | Regression parameters and training-derived output caps |
| `PCOM_HW6_make_softcap_candidate.py` | Model artifact construction from the original training split and baseline model |
| `hw6_api/main_softcap.py` | Automated prediction service |
| `requirements_hw6.txt` | Python runtime dependencies |
| `Dockerfile.hw6` | Container configuration |

The model artifact can be reconstructed using `PCOM_HW6_make_softcap_candidate.py` when the output file is absent. That script verifies package-disjoint training data and does not overwrite an existing model. Its inputs are the original corrected training CSV and the fitted baseline `prediction/model.json`.

## Evaluation

| Experiment | Model | Mean Euclidean distance | RMSE across five targets |
|---|---|---:|---:|
| Original 102-package validation split | Baseline Poisson | 0.113549 | 0.182350 |
| Original 102-package validation split | Poisson + soft cap | 0.121092 | 0.209378 |
| Train-only repeated 4-fold CV (3 repeats) | Baseline Poisson, alpha=0.1, no cap | 0.662103 | 5.950278 |
| Train-only repeated 4-fold CV (3 repeats) | Poisson, alpha=0.1, soft cap | 0.141315 | 0.306916 |

The cross-validation partitions are grouped by package. Each fold uses training-derived preprocessing and severity caps; the repeated folds are not independent datasets. The soft cap substantially reduces extreme prediction errors in these training-only evaluations, but it **does not improve** the previously inspected original validation metrics. Repeated model comparisons and inspection of validation results limit the strength of out-of-sample conclusions. No competition score is inferred from these offline results.

## Running the service

Install the runtime dependencies from the repository root:

```bash
python -m pip install -r requirements_hw6.txt
```

Start the API:

```bash
python -m uvicorn hw6_api.main_softcap:app --host 0.0.0.0 --port 8000
```

Alternatively, build and run the container:

```bash
docker build -f Dockerfile.hw6 -t pcom-hw6 .
docker run --rm -p 8000:8000 pcom-hw6
```

A health check is available at `GET /health` and returns HTTP 200 with `{"health":"up"}`. `POST /predict` accepts JSON containing `testdata_download_endpoint` and `prediction_upload_endpoint`, then starts a background operation that downloads the input CSV, generates one prediction row, and uploads the result as the multipart field `predictions`. The initial HTTP 200 response acknowledges task scheduling; an upload success must be confirmed separately from the service logs or evaluation endpoint.

For direct CSV inference:

```bash
python prediction/predict_hw6_softcap.py input.csv output.csv
```

## Testing and artifact reproducibility

Runtime dependencies are listed in `requirements_hw6.txt`. The local API
contract test additionally requires `httpx`, provided through the separate
test dependency file:

```bash
python -m pip install -r requirements_hw6_test.txt
python PCOM_HW6_softcap_api_smoke.py
```

The test uses mocked HTTP download and upload endpoints. It checks the
response schema, the five finite target values, and inference latency;
it does not verify external competition connectivity.

To rebuild the model artifact, install the training dependencies and run
the artifact generator in a separate working copy where the output artifact
is not already present:

```bash
python -m pip install -r prediction/requirements.txt
python PCOM_HW6_make_softcap_candidate.py
```

The generator retains the Homework 5 regression parameters and computes
severity caps from the original training split only. It refuses to overwrite
an existing model file. No validation or test targets are used to derive the
caps.

## Verification and limitations

Local tests verified PURL-free inference, five finite output values, and the HTTP contract. The reported local prediction times were approximately 0.043–0.056 seconds on the tested sample. The service was also exercised on the Debian VM using a simulated download/prediction/multipart-upload workflow on TCP port 8000. These checks do not establish external competition-platform reachability or a competition score.

The training dataset is highly imbalanced, with few packages showing positive 90-day advisory counts. Inference cannot recover a semantic version that is absent from the supplied CSV. The unknown-severity prediction is zero because there were no positive unknown-severity labels in the relevant training split. These limitations should be considered when interpreting predictions.

### API reference

The service follows the course API example: [riehlegroup/pcom-course-setup](https://github.com/riehlegroup/pcom-course-setup).
