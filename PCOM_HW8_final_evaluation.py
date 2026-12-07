"""Compare fixed model candidates using common temporal validation folds."""

import argparse
import json

from pathlib import Path

import numpy as np

import PCOM_HW7_train as core
from PCOM_HW7_temporal_backtest import iso, errors
from PCOM_HW8_ml_benchmark import fit_hurdle
from PCOM_HW8_xgb_benchmark import fit_xgb
from PCOM_HW8_extended_validation import augment


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--history",
        type=Path,
        default=Path(
            "history/hw8_aligned_checkpoint/historical_examples.csv"
        )
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "prediction/evaluation_hw8_checkpoint.json"
        )
    )

    args = parser.parse_args()

    if args.output.exists():
        raise FileExistsError(args.output)

    baseline, baseline_audit = core.load_history(
        Path("history/expanded/historical_examples.csv"),
        core.CUTOFF
    )

    aligned, aligned_audit = core.load_history(
        Path("history/hw8_version_aware/historical_examples.csv"),
        core.CUTOFF
    )

    recovered, recovered_audit = core.load_history(
        args.history, core.CUTOFF
    )

    def index(rows):
        return {
            (r["package"], r["origin"]): r
            for r in rows
        }

    base_index = index(baseline)
    aligned_index = index(aligned)
    recovered_index = index(recovered)

    if not (
        set(base_index) == set(aligned_index)
        == set(recovered_index)
    ):
        raise ValueError("Dataset membership mismatch")

    for key, row in recovered_index.items():
        previous = aligned_index[key]

        if not np.array_equal(row["y"], previous["y"]):
            raise ValueError("Corrected target mismatch")

        if row["end"] != previous["end"]:
            raise ValueError("Outcome window mismatch")

    boundaries = [
        iso(d) for d in [
            "2023-10-01",
            "2024-04-01",
            "2024-10-01",
            "2025-04-01",
            "2025-10-01",
            "2026-01-01"
        ]
    ] + [core.CUTOFF]

    names = [
        "Zero",
        "HW7_Poisson",
        "Aligned_Hurdle_Partial",
        "Recovered_Poisson",
        "Recovered_Hurdle",
        "Recovered_Hurdle_RiskFeatures",
        "Recovered_XGBoost"
    ]

    pooled = {name: [] for name in names}
    truths = []
    evaluated = set()
    folds = []

    for start, stop in zip(boundaries, boundaries[1:]):
        for group in range(5):

            train = [
                r for r in recovered
                if core.stable_hash(r["package"]) % 5 != group
                and r["end"] <= start
            ]

            test = [
                r for r in recovered
                if core.stable_hash(r["package"]) % 5 == group
                and start <= r["origin"] < stop
                and r["end"] <= core.CUTOFF
            ]

            if len(train) < 25 or not test:
                continue

            keys = [
                (r["package"], r["origin"])
                for r in train
            ]

            base_train = [base_index[k] for k in keys]
            aligned_train = [aligned_index[k] for k in keys]

            test_keys = {
                (r["package"], r["origin"])
                for r in test
            }

            if evaluated.intersection(test_keys):
                raise ValueError("Repeated evaluation sample")

            evaluated.update(test_keys)

            y = np.asarray([r["y"] for r in test])
            truths.append(y)

            results = {
                "Zero": np.zeros_like(y),
                "HW7_Poisson": core.predict(
                    core.fit(base_train, 0.1, True), test
                ),
                "Aligned_Hurdle_Partial": fit_hurdle(
                    aligned_train, test, 0.1
                ),
                "Recovered_Poisson": core.predict(
                    core.fit(train, 0.1, True), test
                ),
                "Recovered_Hurdle": fit_hurdle(
                    train, test, 0.1
                ),
                "Recovered_Hurdle_RiskFeatures": fit_hurdle(
                    augment(train), augment(test), 0.1
                ),
                "Recovered_XGBoost": fit_xgb(
                    train, test, 4, 250
                )
            }

            for name, prediction in results.items():
                if prediction.shape != y.shape:
                    raise ValueError("Prediction shape mismatch")

                if not np.isfinite(prediction).all():
                    raise ValueError("Nonfinite prediction")

                if (prediction < 0).any():
                    raise ValueError("Negative prediction")

                pooled[name].append(prediction)

            folds.append({
                "start": start.isoformat(),
                "stop": stop.isoformat(),
                "group": group,
                "training_samples": len(train),
                "test_samples": len(test),
                "positive_samples": int(
                    np.any(y > 0, axis=1).sum()
                )
            })

            print(
                start.date(),
                "Fold:", group,
                "Train:", len(train),
                "Test:", len(test),
                flush=True
            )

    truth = np.concatenate(truths)
    positive = np.any(truth > 0, axis=1)

    report = {
        "evaluation_samples": len(truth),
        "unique_samples": len(evaluated),
        "positive_samples": int(positive.sum()),
        "folds": folds,
        "baseline_sha256": baseline_audit["source_sha256"],
        "aligned_sha256": aligned_audit["source_sha256"],
        "recovered_sha256": recovered_audit["source_sha256"],
        "evaluation_policy": (
            "Common corrected targets and recovered test features; "
            "package-disjoint temporal folds"
        ),
        "models": {}
    }

    for name in names:
        prediction = np.concatenate(pooled[name])

        metrics = {
            k: float(v)
            for k, v in errors(truth, prediction).items()
        }

        for label, mask in [
            ("positive", positive),
            ("negative", ~positive)
        ]:
            if mask.any():
                metrics[label + "_mean_euclidean"] = float(
                    np.linalg.norm(
                        prediction[mask] - truth[mask], axis=1
                    ).mean()
                )

        report["models"][name] = metrics

    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write("\n")

    print("\nFINAL CANDIDATE EVALUATION")
    print("Evaluation samples:", len(truth))
    print("Positive samples:", int(positive.sum()))
    print("Completed folds:", len(folds))

    for name, metrics in report["models"].items():
        print("\nModel:", name)

        for metric, value in metrics.items():
            print(metric, ":", round(value, 8))

    print("\nReport:", args.output)


if __name__ == "__main__":
    main()
