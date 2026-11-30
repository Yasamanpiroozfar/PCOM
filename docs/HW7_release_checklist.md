# Homework 7 release checklist

**Use explicit Git paths.** The working tree also contains HW6 experiments,
backup files, generated outputs, and cached historical sources. Do not use
`git add .` or `git add -A` to prepare the HW7 submission.

## Before the tag

1. Check `git status --short`, especially modifications to the already working
   `hw6_api/main_softcap.py`. Keep HW6 changes out of the HW7 release unless
   explicitly reviewed. Do not discard uncommitted work.
2. Review the model file `prediction/model_hw7_softcap.json`: the cutoff must
   be July 1 UTC, the most recent target end at/before that cutoff, five
   output estimators, `postprocess.method=soft_tanh_train_max`, and caps
   `[2,7,4,2,0]`. Check that the default inference path points to this file.
3. Run `python PCOM_HW7_release_preflight.py` (no staging) and the local
   contract and model-integrity tests, the example inference,
   and (when possible) the historical Git/provenance audits and backtest.
   Report incomplete or unresolved provenance, not a false PASS.
4. Review `README_HW7.md` and `docs/HW7_requirements_audit.md`, which describe
   historical npm and validation limitations explicitly. Do not include notes
   about development work that is not represented in the code.
5. After inspecting the release paths, use
   `python PCOM_HW7_release_preflight.py --stage` to stage only the
   allowlisted training code, predictor, API, Dockerfile,
   requirements, tests, report, model, and documentation. Prefer tracking the
   verified historical CSV and manifest if size and project license allow.
   Inspect `git diff --cached --stat` and `git diff --cached` before committing.
6. Commit, create `pcom-entry-3` only on that reviewed commit, and push the
   commit and tag. Confirm via `git rev-parse pcom-entry-3` and the remote.

## Service handoff

1. Keep the working HW6 port-8000 systemd service running during an isolated
   HW7 port-8001 test. Ensure the new model artifact is present on the VM.
2. Use the real local input or a mock download/upload receiver to verify an
   actual HTTP `POST /predict` and resulting multipart CSV upload. A mere
   `/health` 200 or `/predict` 200 does not prove the upload succeeded.
3. Preserve an HW6 rollback copy or Git revision and the existing systemd
   unit configuration before switching the live service. Check the port-8000
   health, service logs, and an upload test after switching.
4. Verify the Compy configuration still targets the correct VM address and
   inspect the official round result when available. No local metric can
   substitute for the leaderboard score.
