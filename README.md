# PCOM-01 — npm Vulnerability Prediction
This repository includes the corrected Homework 3 dataset, the Homework 5 prediction baseline, and the Homework 6 automated prediction service. The dataset preserves the official record schema and corrected release-based prediction windows.

**14,840 version records from 685 verified packages**, in the
**224-column official record schema**, plus 20 separately defined numeric features.
Each package's forecast origin is the release of its highest stable semantic
version in the July 2025-June 2026 input window; targets cover the following 90 days.

| File | Contents |
|---|---|
| [Training JSONL](datasets/training/data/corrected/training-records.jsonl) | Typed version records |
| [Training CSV](datasets/training/data/corrected/training-records.csv) | Same records in official column order |
| [Manifest](datasets/training/data/corrected/manifest.json) | Counts, hashes and source bindings |
| [Additional features](datasets/training/data/features/features.csv) | 20 numeric features; join on `purl` |
| [Feature definitions](datasets/training/data/features/feature-spec.json) | Units, windows and missing-value rules |
| [Method](docs/correction-contract.md) | Course requirements, selection and measurement definitions |
| [Validation](reports/correction-audit.md) | Source audit, tests and reproduction evidence |

## Method

- Select the highest stable SemVer within the supplied records. Its publication
  timestamp is origin `T`; records published after `T` are excluded.
- Keep **M0 = June 2026 through M11 = July 2025**. Measurements use observations
  available by `T` within those fixed months, with explicit download-day coverage.
- Count package-wide GHSA IDs using reviewed historical Git snapshots. Inputs
  use severity at `T`; targets count new IDs published in **[T, T + 90 days)**
  with severity at the outcome boundary.
- Retain all five schema targets, including unknown severity. The prediction
  task specifies four outputs: low, moderate, high and critical.
- Keep the 20 additional release, download and advisory features separate from
  the official schema. No outcome information is used to derive them.

The frozen candidate pool contains 1,214 packages from 20 public npm searches
and the retained reference sample. Admission uses release and source completeness,
without selecting on vulnerability outcomes. Original responses, Git object
proofs and source hashes are retained for offline verification.

## Reproduction

Python 3.11+ and its standard library are sufficient. From the repository root:

```text
python -B run.py test
python -B run.py validate-expanded
python -B run.py reproduce-expanded
```

`build-expanded` regenerates the export from retained sources. Reproduction
validates the committed dataset, independently rebuilds it, and compares all
14 core and feature files byte for byte. No package code is installed or executed.

## Source limits

The cohort and npm metadata/download captures are retrospective. Historical GHSA
trees establish reviewed Git mirror state, subject to synchronization delay.
The new-ID guard covers earlier reviewed IDs, not every unreviewed or deleted
entry. Optional unacquired issue/PR fields remain NULL. Multiple version rows
share package-level outcomes; evaluation should split by package.

[GitHub Actions](https://github.com/Yasamanpiroozfar/PCOM/actions) runs the checks.
The annotated [`initial-training-data`](https://github.com/Yasamanpiroozfar/PCOM/tree/initial-training-data)
tag retains the initial submission files.

## Homework 5 – Implement Prediction Function

The prediction function forecasts the number of new GitHub-reviewed npm vulnerability advisories within the next 90 days, using L2-regularized Poisson regression.

- Implementation: [`prediction/`](prediction/)
- Documentation and usage instructions: [`prediction/README.md`](prediction/README.md)
- Trained model: [`prediction/model.json`](prediction/model.json)
- Evaluation results: [`prediction/evaluation.json`](prediction/evaluation.json)

**Submission tag:** `pcom-entry-1`

Run the prediction function:

```bash
python prediction/predict.py input.csv result.csv --fractional
```

The output contains five nonnegative floating-point predictions for low, moderate, high, critical, and unknown severity vulnerabilities.

## Homework 6 — Automated Prediction Service

The Homework 6 prediction function applies training-derived soft saturation to
an L2-regularized Poisson baseline. The service implements `GET /health` and
`POST /predict`, accepts anonymous CSV input without PURL, and uploads a
one-row prediction containing the five GHSA severity targets.

- [Method, evaluation, API contract, and execution](README_HW6.md)
- [Inference implementation](prediction/predict_hw6_softcap.py)
- [Model artifact](prediction/model_hw6_softcap_candidate.json)
- [Automated prediction API](hw6_api/main_softcap.py)
- [Docker configuration](Dockerfile.hw6)
- [Runtime dependencies](requirements_hw6.txt)
- [Test dependencies](requirements_hw6_test.txt)

Local API verification from the repository root:

```bash
python -m pip install -r requirements_hw6_test.txt
python PCOM_HW6_softcap_api_smoke.py
```
