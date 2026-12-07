"""Package-disjoint temporal validation and historical risk features."""

from pathlib import Path

import numpy as np

import PCOM_HW7_train as core
from PCOM_HW7_temporal_backtest import iso, errors
from PCOM_HW8_ml_benchmark import fit_hurdle
from PCOM_HW8_xgb_benchmark import fit_xgb


FEATURE_INDEX = {
    name: i for i, name in enumerate(core.FEATURES)
}

SEVERITIES = (
    "low", "moderate", "high", "critical", "unknown"
)


def augment(rows):
    result = []

    for row in rows:
        x = np.asarray(row["features"], dtype=float)

        prior = np.expm1([
            x[FEATURE_INDEX[f"log_prior_{s}"]]
            for s in SEVERITIES
        ])

        total = np.sum(prior)

        age = np.expm1(
            x[FEATURE_INDEX["log_age_days"]]
        )

        recent = np.expm1(
            x[FEATURE_INDEX["log_recent_ghsa"]]
        )

        extra = [
            np.log1p(total),
            np.log1p(365 * total / max(age, 30)),
            recent / max(total, 1)
        ]

        updated = dict(row)
        updated["features"] = np.concatenate([x, extra])
        result.append(updated)

    return result


def main():
    original, _ = core.load_history(
        Path("history/hw7_partial_recovered/historical_examples.csv"),
        core.CUTOFF
    )

    corrected, _ = core.load_history(
        Path("history/hw8_version_aware/historical_examples.csv"),
        core.CUTOFF
    )

    original_index = {
        (r["package"], r["origin"]): r
        for r in original
    }

    corrected_index = {
        (r["package"], r["origin"]): r
        for r in corrected
    }

    if set(original_index) != set(corrected_index):
        raise ValueError("Dataset membership mismatch")

    for k, row in corrected_index.items():
        previous = original_index[k]

        if not np.allclose(
            row["features"],
            previous["features"],
            equal_nan=True,
            rtol=0,
            atol=0
        ):
            raise ValueError("Feature mismatch")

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

    pooled = {
        "Zero": [],
        "HW7_Poisson": [],
        "Aligned_Poisson": [],
        "Original_Hurdle": [],
        "Aligned_Hurdle": [],
        "Aligned_Hurdle_RiskFeatures": [],
        "Aligned_XGBoost": []
    }

    truths = []
    evaluated = set()

    for start, stop in zip(boundaries, boundaries[1:]):
        for fold in range(5):

            train = [
                r for r in corrected
                if core.stable_hash(r["package"]) % 5 != fold
                and r["end"] <= start
            ]

            test = [
                r for r in corrected
                if core.stable_hash(r["package"]) % 5 == fold
                and start <= r["origin"] < stop
                and r["end"] <= core.CUTOFF
            ]

            if len(train) < 25 or not test:
                continue

            old_train = [
                original_index[(r["package"], r["origin"])]
                for r in train
            ]

            keys = {
                (r["package"], r["origin"])
                for r in test
            }

            if evaluated.intersection(keys):
                raise ValueError("Repeated evaluation sample")

            evaluated.update(keys)

            y = np.asarray([r["y"] for r in test])
            truths.append(y)

            pooled["Zero"].append(np.zeros_like(y))

            pooled["HW7_Poisson"].append(
                core.predict(
                    core.fit(old_train, 0.1, True), test
                )
            )

            pooled["Aligned_Poisson"].append(
                core.predict(
                    core.fit(train, 0.1, True), test
                )
            )

            pooled["Original_Hurdle"].append(
                fit_hurdle(old_train, test, 0.1)
            )

            pooled["Aligned_Hurdle"].append(
                fit_hurdle(train, test, 0.1)
            )

            pooled["Aligned_Hurdle_RiskFeatures"].append(
                fit_hurdle(
                    augment(train),
                    augment(test),
                    0.1
                )
            )

            pooled["Aligned_XGBoost"].append(
                fit_xgb(train, test, 4, 250)
            )

            print(
                start.date(),
                "Fold:", fold,
                "Train:", len(train),
                "Test:", len(test),
                flush=True
            )

    truth = np.concatenate(truths)
    positive = np.any(truth > 0, axis=1)

    print("\nEXTENDED VALIDATION RESULTS")
    print("Evaluated samples:", len(truth))
    print("Unique evaluated samples:", len(evaluated))
    print("Positive samples:", positive.sum())

    for name, predictions in pooled.items():
        p = np.concatenate(predictions)

        if not np.isfinite(p).all() or (p < 0).any():
            raise ValueError("Invalid prediction")

        print("\nModel:", name)

        for metric, value in errors(truth, p).items():
            print(metric, ":", round(float(value), 8))

        for label, mask in [
            ("positive", positive),
            ("negative", ~positive)
        ]:
            if mask.any():
                distance = np.linalg.norm(
                    p[mask] - truth[mask], axis=1
                ).mean()

                print(
                    label + "_mean_euclidean:",
                    round(float(distance), 8)
                )


if __name__ == "__main__":
    main()
