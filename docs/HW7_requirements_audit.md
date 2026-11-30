# Homework 7 — Technical evidence and limitations

## Course requirements

Homework 7 requires a refined prediction function, the revised record schema
from 2026-11-23, and the `pcom-entry-3` repository tag. The automated round
uses the VM prediction service introduced with Homework 6. The revised schema
requires one result row of five nonnegative floating-point fields:
`target_ghsa_{low,moderate,high,critical,unknown}_count_90d`.
The inference code supports a PURL to select the highest stable SemVer.

The simulated dataset cutoff used in this implementation is
`2026-07-01T00:00:00Z`. For historical training, a 90-day target window must
finish no later than that instant. Release date and cutoff are distinct:
historical examples are anchored at historical release dates, whereas the
competition scores a common forward window after the cutoff. These are not
identical sampling regimes.

## Recorded experiments

- Historical source: `history/expanded/historical_examples.csv`, SHA-256
  `96ad94d5bd39c376839abb6acd1feb27709b359ef31ca4afbea591e67d65dca6`.
- 3,604 rows, 630 packages, 72 positive rows. Total positive labels by
  severity: low 24, moderate 65, high 39, critical 9, unknown 0.
- Maximum observed eligible outcome end:
  `2026-06-29T23:54:35.354000+00:00`; 0 labels excluded after the cutoff.
- Historical Git snapshot audit: 3,870 distinct GHSA commit identifiers,
  0 commit timestamp violations across eligible history rows.
- Holdout: time-forward with a 90-day outcome embargo and package-disjoint
  groups; boundary `2025-03-21T08:52:52.698000+00:00`, fitting 1,771 rows,
  validation 268 rows with 5 positives.
- `poisson_alpha_0.1_raw`: validation mean Euclidean distance 0.0346617,
  RMSE 0.0733659. The zero predictor obtains 0.0232934 and 0.0772667.
- Raw model validation maximum prediction: 0.323153. The `axios` example
  generated `moderate` = 19.097861 under raw inference. Applying historical
  target-derived soft-tanh reduced it to 6.940497; this is an extrapolation
  control, not a validation improvement.
- Six contract tests completed successfully after switching the local default
  to the soft-tanh artifact. The tests use a mocked upload; they do not
  establish successful VM/Compy delivery.

`prediction/model_hw7_cutoff.json` is the trained alpha=0.1 raw model.
`prediction/model_hw7_softcap.json` has the same learned coefficients, uses
`postprocess.method=soft_tanh_train_max`, and has severity caps `[2,7,4,2,0]`.
The latter is the configured default for inference; the training report's
`selected` field refers to the **raw** candidate, not the later manual
postprocessing choice.

## Reproducibility and provenance checks

The training script checks the manifest hash and time windows, excludes
unobserved future labels before parsing the targets, and fits preprocessing
only on its training partition during validation. The Git audit checks whether
`history_commit` precedes the forecast origin and whether `outcome_commit`
precedes the outcome boundary. These are reproducible checks of Git commit
timestamps, not independent proof of historical source availability.

The acquisition record for one npm Registry object reports
`http.fetched_at=2026-11-09T00:12:13.733Z`. The builder uses registry version
metadata and reconstructed daily downloads. Consequently, parts of the input
history may differ from information genuinely available as of each historical
origin. Missing downloads are represented as missing, not zero. The history
manifest reports 2,626 rows with missing download features and 1,972
uncached spans not requested. This is a material limitation and **prevents a
claim of fully verified absence of feature leakage**.

The `history/build_history.py` general builder permits a 90-day post-cutoff
outcome end for extra packages; the independent training loader rejects these
examples. The separate expansion builder is also subject to retrospective npm
feature provenance. Neither builder should be considered a historical-source
certification solely because its final targets are filtered.

## Next verification steps

1. Run `PCOM_HW7_provenance_audit.py` to aggregate known npm capture times and
   unresolved source hashes. A successful run does not certify historical
   immutability.
2. Run `PCOM_HW7_temporal_backtest.py` to inspect temporal stability against a
   zero predictor and GHSA-only alternative. Avoid optimizing repeatedly to
   the same sparse historical windows.
3. Confirm the model, tests, and actual upload on the VM without replacing the
   currently working service until the trial succeeds.
4. Confirm the commit contains the deployed model and the `pcom-entry-3` tag
   points to that exact commit. Independently verify the official Compy result
   after the scheduled round.

No official HW7 round score or improvement over HW6 is established by the
available local experiments.
